"""Read-only helper sizing and deterministic tile selection for scoped Looker migrations.

The caller supplies independently captured observations and checks their source,
security scope and freshness. A proposal is never evidence for its revised query.
"""
from copy import deepcopy
import hashlib
import json
import re


HELPER_MINIMUM = 100_000


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class _Hold(ValueError):
    pass


def _need(test, reason):
    if not test:
        raise _Hold(reason)


def _text(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _number(value, minimum=0):
    return type(value) is int and value >= minimum


def _fields(value):
    return type(value) is list and value and all(map(_text, value)) and len(set(value)) == len(value)


def _bind(sample, evidence, query_sha256):
    _need(type(sample) is dict and _text(sample.get('id')), 'observation_id_required')
    _need(sample.get('query_sha256') == query_sha256, 'query_binding_changed')
    _need(all(sample.get(key) == evidence[key] for key in ('scope_sha256', 'watermark', 'grain')),
          'population_or_grain_changed')
    _need(sample.get('security_retained', True) is True and sample.get('optional_filters_cleared', True) is True,
          'secure_unfiltered_population_required')
    _need(sample.get('complete', True) is True and sample.get('truncated', False) is False
          and not sample.get('error'), 'incomplete_observation')


def _population(query, evidence):
    _need(type(evidence) is dict, 'independent_count_required')
    _need(evidence.get('query_sha256') == digest(query), 'query_binding_changed')
    _need(_text(evidence.get('scope_sha256')) and re.fullmatch('[0-9a-f]{64}', evidence['scope_sha256'])
          and _text(evidence.get('watermark')), 'secure_snapshot_required')
    _need(_fields(evidence.get('grain')), 'review_result_grain')
    grain, fields = set(evidence['grain']), query['fields']
    if type(fields) is dict:
        # A modeled query view can report source IDs or output aliases. Do not
        # let a shadowing alias make a different grain appear to match.
        aliases = set(fields.values())
        _need(grain <= fields.keys() or grain <= aliases, 'review_result_grain')
        _need(all(fields[key] == key for key in grain & aliases & fields.keys()), 'ambiguous_grain_alias')
    else:
        _need(grain <= set(fields), 'review_result_grain')
    count = evidence.get('count')
    _need(type(count) is dict, 'independent_count_required')
    # Only the outer row limit changes. Keep filters, joins, model, grouping and calculations.
    _bind(count, evidence, digest({k: v for k, v in query.items() if k != 'limit'}))
    _need(count.get('security_retained') is True and count.get('optional_filters_cleared') is True,
          'secure_unfiltered_population_required')
    _need(count.get('uncapped') is True and count.get('effective_limit') is None and count.get('limit') is None
          and _number(count.get('total')), 'independent_uncapped_count_required')
    if 'distinct_grain' in count:
        _need(_number(count['distinct_grain']) and count['distinct_grain'] == count['total'],
              'review_stable_grain_key')
    return count


def _preview(query, evidence, count):
    preview = evidence.get('preview')
    _need(type(preview) is dict and _number(preview.get('limit'), 1) and preview['limit'] == query.get('limit')
          and _text(preview.get('approval')), 'approved_preview_limit_required')
    _need(preview.get('tie_policy') == 'exact_n' and not query.get('with_ties') and not query.get('withTies'),
          'review_ranking_semantics')
    _need('distinct_grain' in count, 'review_stable_grain_key')
    sorts = query.get('sorts')
    _need(type(sorts) is list and sorts, 'review_primary_ranking')
    columns = set()
    for order in sorts:
        _need(type(order) is dict and order.get('column_name') in query['fields']
              and type(order.get('sort_descending')) is bool and order['column_name'] not in columns,
              'review_primary_ranking')
        columns.add(order['column_name'])
    return [dict(column_name=key, sort_descending=False) for key in evidence['grain'] if key not in columns]


def _selection(rows, fields, grain, expected):
    _need(type(rows) is list and len(rows) == expected, 'complete_tile_rows_required')
    selected = {}
    for row in rows:
        _need(type(row) is dict and row.keys() == fields and
              all(type(x) in (str, int, float, bool, type(None)) for x in row.values()), 'tile_row_shape_changed')
        # JSON hashes distinguish null, false, 0 and the text "0". Never return row data.
        key = digest([row[field] for field in grain])
        _need(key not in selected, 'review_stable_grain_key')
        selected[key] = digest(row)
    return selected


def _verify(result, evidence, count, target, helper):
    runs = evidence.get('runs')
    _need(type(runs) is list and len(runs) >= (1 if helper else 2), 'fresh_runs_required')
    ids, baseline = {count['id']}, None
    query = result['query']
    for run in runs:
        _bind(run, evidence, evidence['query_sha256'])
        _need(run['id'] not in ids, 'independent_runs_required')
        ids.add(run['id'])
        _need(run.get('complete') is True and _number(run.get('returned')), 'incomplete_observation')
        limit = run.get('effective_limit')
        _need('effective_limit' in run and (limit is None or _number(limit, 1)), 'effective_limit_required')
        if limit is not None and limit < target:
            result['capped'] = True
            if query.get('limit') is None:
                query['limit'] = target
                return 'proposed', 'set_explicit_limit_and_recheck'
            raise _Hold('effective_limit_too_low_redesign_required')
        expected = count['total'] if helper else min(count['total'], target)
        _need(run['returned'] == expected, 'returned_cardinality_changed')
        if not helper:
            selected = _selection(run.get('rows'), set(query['fields']), evidence['grain'], expected)
            if baseline is not None:
                _need(baseline == selected, 'selected_keys_or_values_changed')
                if evidence['mode'] == 'preview':
                    _need(list(baseline) == list(selected), 'preview_order_changed')
            baseline = selected
    result['runs_checked'] = len(runs)
    result['capped'] = not helper and count['total'] > target
    return 'verified', 'helper_population_complete' if helper else 'tile_selection_stable'


def _evaluate(result, evidence, helper):
    query = result['query']
    fields = query.get('fields')
    if helper and type(fields) is dict:
        _need(_fields(list(fields)) and _fields(list(fields.values())), 'invalid_helper_aliases')
    else:
        _need(_fields(fields), 'query_fields_required')
    limit = query.get('limit')
    _need(limit is None or _number(limit, 1), 'invalid_query_limit')
    if helper and limit is not None and limit < HELPER_MINIMUM:
        result['capped'] = True
    _need(not any(query.get(key) for key in ('offset', 'row_offset', 'rowOffset', 'page', 'pageToken')),
          'whole_population_required')
    count = _population(query, evidence)
    total = result['population'] = count['total']
    extras = []
    if helper:
        # Ten percent, rounded up using integers. Never shrink a larger requested limit.
        target = max(HELPER_MINIMUM, total + (total + 9) // 10)
    elif evidence.get('mode') == 'preview':
        extras = _preview(query, evidence, count)
        target = limit
        result['capped'] = total > limit
    else:
        _need(evidence.get('mode') == 'all' and 'preview' not in evidence, 'tile_selection_intent_required')
        target = max(1, total)
    result['minimum_limit'] = target
    if limit is not None and limit < target:
        result['capped'] = True
    maximum = evidence.get('engine_max')
    if maximum is not None:
        _need(_number(maximum, 1), 'invalid_engine_maximum')
        if maximum < target:
            result['capped'] = True
            raise _Hold('engine_limit_too_low_redesign_required')
    if limit is not None and limit < target:
        query['limit'] = target
        return 'proposed', 'increase_limit_and_recheck'
    if extras:
        query['sorts'].extend(extras)
        return 'proposed', 'append_grain_tiebreakers_and_recheck'
    return _verify(result, evidence, count, target, helper)


def _plan(query, evidence, helper):
    result = dict(status='blocked', reason='invalid_query_or_evidence', query={}, capped=None)
    try:
        if type(query) is dict:
            result['query'] = deepcopy(query)
        result['status'], result['reason'] = _evaluate(result, evidence, helper)
    except _Hold as exc:
        result['reason'] = str(exc)
    except (ValueError, TypeError, RecursionError, OverflowError):
        pass  # Malformed observations must not expose values through exception text.
    return result


def plan_helper(query, evidence=None):
    """Size a merge or prior-period helper independently of bounded validation probes."""
    return _plan(query, evidence, True)


def plan_tile(query, evidence=None):
    """Keep full results or the exact approved preview. Require stable repeated selections."""
    return _plan(query, evidence, False)
