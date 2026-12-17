"""Read-only first-report review. Compare retained observations without executing queries."""
from collections import Counter
import json
import re


def _same(a, b):
    # In particular, True, 1 and 1.0 are distinct source observations.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def _controls(source):
    controls = source.get('controls')
    if type(controls) is list:
        return {c['id']: c for c in controls if type(c) is dict and type(c.get('id')) is str}
    return {}


def _actions(source):
    yield 'default', None
    for key in _controls(source):
        yield 'changed-' + key, key
        yield 'reset-' + key, key
    combinations = source.get('combination_cases')
    if type(combinations) is list:
        for index in range(len(combinations)):
            yield 'combination-' + str(index), None


def capture_plan(source):
    """Give the host the full checklist before it pins the source assessment."""
    return dict(tabs=source.get('tabs', 1), placements=source.get('placements'),
                actions=[name for name, _ in _actions(source)],
                capture='Record every placement, including unaffected ones. Keep row counts, row digests '
                        'and displayed totals for each state. Record an empty totals object only when '
                        'the original shows no totals.',
                authorizes_read=False, authorizes_write=False)


def plan(source, gates, review=None):
    """No data or filter values belong in the host's review checklist."""
    result = dict(capture_plan(source), status='unverified',
                  next_step='Compare every tab and displayed total. Change and reset each filter, '
                            'checking the tabs that should stay the same as well.')
    if gates.get('migration_parity') == 'stale':
        result['next_step'] = 'The evidence changed. Check the current version again.'
    elif review:
        for key in ('status', 'summary', 'counts', 'next_step'):
            result[key] = review[key]
        if review['status'] != 'passed':
            result['first_issue'] = next(c for c in review['checks'] if c['status'] == review['status'])
        elif gates.get('release_ready'):
            result['next_step'] = 'Share the review and follow the saved tracker choice.'
    return result


def _output(value):
    return (type(value) is dict and type(value.get('count')) is int and value['count'] >= 0
            and type(value.get('rows_sha256')) is str and re.fullmatch('[0-9a-f]{64}', value['rows_sha256'])
            and type(value.get('totals')) is dict
            and all(k.strip() and not isinstance(v, (dict, list)) for k, v in value['totals'].items()))


def _expected_state(source, controls, action, key):
    state = {k: c.get('default') for k, c in controls.items()}
    if action.startswith('changed-'):
        state[key] = controls[key].get('changed')
    elif action.startswith('combination-'):
        state = source['combination_cases'][int(action.split('-')[1])]
    return state


def _source_gaps(source, base, controls, components):
    if (type(source.get('tabs', 1)) is not int or len(base['views']) != source.get('tabs', 1)
            or type(source.get('placements')) is not int or source['placements'] != len(components)
            or sum(len(v['components']) for v in base['views']) != len(components)
            or not any(v['id'] == source.get('page') and source.get('tile') in v['components']
                       for v in base['views'])):
        yield 'source_tab_inventory'
    if (type(source.get('controls')) is not list or len(controls) != len(source['controls'])
            or set(controls) != set(base['control_ids']) or base['deviations']
            or not controls and not source.get('no_controls_evidence')):
        yield 'source_filter_inventory'
    combinations = source.get('combination_cases', [])
    if type(combinations) is not list or any(
            type(state) is not dict or state.keys() != controls.keys()
            or sum(not _same(state[k], controls[k].get('default')) for k in controls) < 2
            for state in combinations):
        yield 'source_filter_combination'
    for control in base['controls']:
        original = controls.get(control['id'], {})
        targets = original.get('targets', [original.get('target')])
        if (type(targets) is not list or not all(isinstance(k, str) for k in targets)
                or set(targets) != set(control['affected'])
                or set(control['exempt']) != components - set(control['affected'])
                or not _same(original.get('default'), control['default'])
                or not {'default', 'changed', 'reset'} <= original.keys()
                or not _same(original['reset'], original['default'])
                or _same(original['changed'], original['default'])):
            yield 'source_filter_scope'


def compare(source, base, tabs, controls, cases, findings):
    """Account for every tab in every state. Only IDs and reasons leave this check."""
    original = _controls(source)
    expected = {case['id']: case for case in base['cases']}
    defaults = expected.get('default', {})
    components = {key for tab in base['views'] for key in tab['components']}
    gaps = set(_source_gaps(source, base, original, components))
    required = dict(_actions(source))
    actions = required.copy()
    # Do not drop additional approved cases. General parity also checks each one.
    for name in expected:
        actions.setdefault(name, None)
    if len(actions) * len(base['views']) > 100000:
        raise ValueError('sigma.scope_a_smaller_review')
    misplaced = set()
    absent = set()
    expected_tabs = {tab['id'] for tab in base['views']}
    if set(tabs) - expected_tabs:
        misplaced.update(expected_tabs)
    for tab in base['views']:
        key = tab['id']
        if key not in tabs:
            absent.add(key)
        elif set(tabs[key]['components']) != set(tab['components']):
            misplaced.add(key)
    for control in base['controls']:
        key = control['id']
        seen = controls.get(key, {})
        if 'source_views' not in seen or 'affected' not in seen:
            gaps.add('filter_scope_unverified')
            continue
        pages = {tab['id'] for tab in base['views'] if key in tab['controls']}
        if pages != set(seen['source_views']):
            misplaced.update(pages | set(seen['source_views']))
        changed = set(seen['affected']) ^ set(control['affected'])
        if changed:
            misplaced.update(pages)
            misplaced.update(tab['id'] for tab in base['views'] if changed.intersection(tab['components']))
    checks = []
    for action, selected in actions.items():
        prior = expected.get(action)
        actual = cases.get(action)
        unknown, different = set(), set()
        if not prior or not actual:
            unknown.add('missing_source_case' if not prior else 'missing_target_case')
        else:
            context = prior.get('context')
            if (not context or not all(context.get(k) for k in ('timezone', 'population', 'data_watermark'))
                    or not _same(context, defaults.get('context')) or not _same(context, actual.get('context'))
                    or prior['persona'] != defaults.get('persona') or prior['persona'] != actual['persona']):
                unknown.add('comparison_context')
            if action in required and not _same(prior['state'], _expected_state(source, original, action, selected)):
                unknown.add('source_filter_state')
            if not _same(prior['state'], actual['state']):
                different.add('filter_state')
        affected = set(components)
        if selected and action.startswith('reset-'):
            affected.clear()
        elif selected:
            affected = next((set(c['affected']) for c in base['controls'] if c['id'] == selected), set())
        elif action in required and action.startswith('combination-') and prior:
            affected = {tile for c in base['controls'] for tile in c['affected']
                        if not _same(prior['state'].get(c['id']), c['default'])}
        for tab in base['views']:
            key = tab['id']
            missing, errors = unknown.copy(), different.copy()
            if key in absent:
                missing.add('missing_tab')
            if key in misplaced:
                errors.add('tab_or_filter_scope')
            if prior and actual and not unknown:
                for tile in tab['components']:
                    before, after = prior['outputs'].get(tile), actual['outputs'].get(tile)
                    if not _output(before) or not _output(after):
                        missing.add('incomplete_rows_or_totals')
                        continue
                    if tile not in affected and not _same(before, defaults.get('outputs', {}).get(tile)):
                        missing.add('inconsistent_source_reset_or_exemption')
                        continue
                    if not _same(before['totals'], after['totals']):
                        errors.add('totals')
                    if not _same(before, after):
                        if tile not in affected:
                            errors.add('reset' if action.startswith('reset-') else 'unaffected_result')
                        if any(before[k] != after[k] for k in ('count', 'rows_sha256')):
                            errors.add('rows')
            status = 'different' if errors else 'unverified' if missing else 'passed'
            checks.append(dict(tab=key, case=action, status=status, reasons=sorted(missing | errors)))
    counts = Counter(c['status'] for c in checks)
    if findings and not (counts['different'] or counts['unverified']):
        gaps.add('outstanding_parity_findings')
    if gaps:
        counts['unverified'] += 1
        checks.append(dict(tab=None, case='inventory', status='unverified', reasons=sorted(gaps)))
    verdict = 'different' if counts['different'] else 'unverified' if counts['unverified'] else 'passed'
    return dict(status=verdict, checks=checks, counts={k: counts[k] for k in ('passed', 'different', 'unverified')},
                summary=f"{counts['passed']} passed, {counts['different']} different, {counts['unverified']} unverified.",
                next_step={'passed': 'Finish the independent reviews before offering a larger batch.',
                           'different': 'Fix the first difference and recheck the updated result.',
                           'unverified': 'Collect the missing checks before expanding this migration.'}[verdict],
                authorizes_write=False, native_verified=False)
