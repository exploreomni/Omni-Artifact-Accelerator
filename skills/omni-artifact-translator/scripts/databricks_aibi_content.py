"""Offline dispositions for a confirmed AI/BI draft and a pinned DMA review.

The coordinator verifies the report independently and authenticates owner
decisions. Source text and executable content remain in private evidence.
A direct match describes a definition only. Every placement still needs QA.
"""
from collections import defaultdict
import importlib.util
from pathlib import Path
from urllib.parse import quote, unquote


_SOURCE = Path(__file__).resolve().parents[2] / 'omni-artifact-accelerator/scripts/databricks_aibi_source.py'
_spec = importlib.util.spec_from_file_location('databricks_aibi_source', _SOURCE)
source = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(source)
flow = source.flow
digest, _need, _pin, _text = flow.digest, flow._need, flow._pin, flow._text


def _index(rows, *keys):
    result = {}
    _need(type(rows) is list, 'invalid_evidence')
    for row in rows:
        _need(type(row) is dict and all(_text(row.get(k)) for k in keys), 'invalid_evidence')
        identity = tuple(row[k] for k in keys)
        _need(identity not in result, 'duplicate_evidence')
        result[identity] = row
    return result


def _scope(wave, inventory, report):
    source.validate_inventory(inventory)
    _need(type(wave) is dict and wave.get('schema') == 'databricks-aibi-wave.v1'
          and wave.get('mode') == 'migration' and wave.get('method') == 'accelerator'
          and wave.get('treatment') == 'preserve' and wave.get('source_platform') == 'databricks_aibi'
          and wave.get('instance') == inventory['instance'] and wave.get('source_version') == 'draft'
          and wave.get('destination') in ('dashboard', 'app', 'multiple') and wave.get('coordinator') in ('oaa', 'dma')
          and wave.get('selection') in ('selected', 'batch') and _text(wave.get('engagement_id'))
          and wave.get('source_revision') == inventory['revision'] and wave.get('coverage') == inventory['coverage']
          and wave.get('scope_sha256') == wave.get('inventory_sha256') == digest(inventory)
          and wave.get('source_sha256') == inventory['source_sha256'] and 'model_revision' in wave
          and all(_pin(wave.get(k)) for k in ('semantic_sha256', 'target_sha256', 'receipt_sha256'))
          and all(wave.get(k) is False for k in flow.OFFLINE), 'invalid_wave')
    header = flow._header(wave)
    sections = {'placements', 'dependencies', 'tests', 'mappings', 'proposals', 'blockers'}
    _need(type(report) is dict and report.keys() == header.keys() | sections
          and digest({k: report[k] for k in header}) == digest(header)
          and all(type(report[k]) is list for k in sections), 'invalid_model_review')
    assets = {a['asset_id']: a for a in inventory['assets']}
    selected = _index(wave.get('selected'), 'asset_id')
    _need(selected and (wave['selection'] == 'batch' or len(selected) == len(assets) == 1)
          and all(aid in assets and row.get('asset_type') == 'dashboard'
          and type(row.get('priority')) is int and row['priority'] > 0
          and set(row) == {'asset_id', 'asset_type', 'priority'} for (aid,), row in selected.items()),
          'invalid_selection')
    return [assets[aid] for (aid,) in selected]


class _Items:
    def __init__(self, wave, report, exclusions):
        self.wave, self.report = digest(wave), digest(report)
        self.rows = {}
        _need(exclusions is None or type(exclusions) is dict, 'invalid_exclusion')
        self.remaining = {} if exclusions is None else exclusions.copy()
        flow._bytes(self.remaining)

    def add(self, aid, feature, path, status, reason, evidence, *, optional=False, owner='OAA', **details):
        pin = digest(evidence)
        ident = digest([self.wave, self.report, aid, feature, path, pin])
        _need(ident not in self.rows, 'duplicate_content_item')
        row = dict(id=ident, asset_id=aid, feature=feature, path=path, status=status, reason=reason,
                   evidence_sha256=pin, owner=owner, excludable=optional, **details)
        if ident in self.remaining:
            decision = self.remaining.pop(ident)
            _need(optional and type(decision) is dict and set(decision) == {'owner', 'reason'}
                  and all(map(_text, decision.values())), 'invalid_exclusion')
            row.update(original_status=status, original_reason=reason, status='excluded', **decision)
        self.rows[ident] = row


def _parameter_matches(dataset, definition, placement, scope_pin):
    """Recheck DMA's verified parameter binding against the exact OAA capture."""
    if (dataset['kind'] != 'table' or dataset['sql'] is not None or not placement
            or definition.get('scope_sha256') != scope_pin or not _pin(definition.get('target_revision_sha256'))
            or definition.get('placement_sha256') != digest(placement)
            or len(placement['queries']) != 1 or not placement['control']):
        return False
    types = {'filter-date-picker': 'DATE', 'filter-text-entry': 'STRING', 'filter-single-select': 'STRING'}
    keyword = definition.get('keyword')
    expected = types.get(placement['kind'])
    query_id, query = placement['queries'][0]['name'], placement['queries'][0]['query']
    params = [dict(name=keyword, keyword=keyword)]
    spec = placement['definition']['widget']['spec']
    return (_text(keyword) and expected and definition.get('data_type') == expected
            and dict(keyword=keyword, dataType=expected) in dataset['parameters']
            and definition.get('query_id') == query_id and definition.get('query_sha256') == digest(query)
            and query.get('datasetName') == dataset['id'] and query.get('parameters') == params
            and query.get('fields', []) == [] and query.get('disaggregated', False) is False
            and query.keys() <= {'datasetName', 'parameters', 'fields', 'disaggregated'}
            and spec.get('encodings') == dict(fields=[dict(queryName=query_id, parameterName=keyword)])
            and placement['control']['bindings'] == [dict(query_id=query_id, dataset_id=dataset['id'],
                                                           type='parameters', values=params)])


def _dataset(items, aid, dataset, consumers, dependency, mappings, plan, placed, scope_pin):
    name = dataset['id']
    path = 'dashboard/' + quote(aid, safe='') + '/dataset/' + quote(name, safe='')
    context = dependency.get('context')
    gaps = dependency.get('gaps')
    _need(dependency.get('source_id') == path and dependency.get('kind') == dataset['kind']
          and dependency.get('status') == 'review_required'
          and type(context) is dict and context.get('dataset_sha256') == digest(dataset)
          and dependency.get('placement_ids') == consumers and type(gaps) is list
          and all(map(_text, gaps)), 'changed_dependency')
    usable = (bool(consumers) and not set(gaps) - {'databricks.visibility_unverified'}
              and type(plan) is dict and plan.get('source_id') == path and type(plan.get('cases')) is list
              and all(map(_text, plan['cases']))
              and {'rows', 'totals', 'allowed', 'restricted', 'denied', 'missing_attribute'} <= set(plan['cases']))
    fields, seen, controls = {}, set(), {}
    access = joined = False
    context_pin = digest(context)
    for row in mappings:
        sid, kind = row.get('source_id'), row.get('kind')
        definition = row.get('definition')
        _need(kind in ('measure', 'dimension', 'parameter', 'join', 'access', 'unknown') and type(definition) is dict
              and type(sid) is str and sid not in seen, 'invalid_mapping')
        seen.add(sid)
        matched = (row.get('status') == 'reuse_candidate' and _text(row.get('target_id'))
                   and _pin(row.get('evidence_sha256')) and kind != 'unknown'
                   and (kind in ('dimension', 'parameter') or _pin(row.get('checks_sha256'))))
        if kind == 'access':
            _need(sid == path + '/access' and digest(definition) == context.get('access_sha256'),
                  'changed_access_binding')
            matched = matched and _pin(definition.get('policy_sha256')) and _pin(definition.get('joins_sha256'))
            access = matched
        else:
            prefix = path + '/' + kind + '/'
            field = unquote(sid[len(prefix):])
            _need(_text(field) and sid == prefix + quote(field, safe='')
                  and definition.get('context_sha256') == context_pin, 'changed_model_binding')
            if kind == 'join':
                matched = matched and _pin(definition.get('join_sha256'))
                joined = True
            if kind == 'parameter':
                pid = definition.get('placement_id')
                matched = (matched and _text(pid) and pid not in controls and field == definition.get('keyword')
                           and _parameter_matches(dataset, definition, placed.get(pid), scope_pin))
                if matched:
                    controls[pid] = field
            if kind in ('dimension', 'measure'):
                _need(field not in fields, 'ambiguous_field')
                matched = (matched and _pin(definition.get('expression_sha256')) and _pin(definition.get('field_sha256'))
                           and _text(definition.get('data_type')) and _text(definition.get('aggregation')))
                fields[field] = definition.get('expression_sha256')
        usable = usable and matched
        items.add(aid, kind, sid, 'direct' if matched else 'blocked',
                  'DMA matched this definition.' if matched else 'Resolve this model mapping in DMA.',
                  row, owner='DMA', target_id=row['target_id'] if matched else None)
    if path + '/access' not in seen:
        items.add(aid, 'access', path + '/access', 'blocked', 'Access evidence is missing.', dependency, owner='DMA')
    usable = (usable and access and bool(fields) and (joined or context.get('joins_sha256') == digest({}))
              and all(_text(f.get('name')) and f['name'] in fields for f in dataset['fields']))
    if dataset.get('parameters'):
        usable = (usable and len(controls) == len(dataset['parameters'])
                  and set(controls.values()) == {p.get('keyword') for p in dataset['parameters']})
    items.add(aid, 'dataset', path, 'direct' if usable else 'blocked',
              'Model definitions match. Verify results and access.' if usable else 'Resolve the dataset evidence in DMA.',
              [dependency, plan, mappings], owner='DMA')
    return (fields, set(controls)) if usable else ({}, set())


def _placement(items, aid, placement, review, bindings, complete):
    pid, kind = placement['id'], placement['kind']
    _need(review.get('placement_sha256') == digest(placement)
          and all(review.get(k) == placement[k] for k in ('page_id', 'widget_id', 'dataset_ids', 'kind')),
          'changed_placement')
    observed = _index(review.get('queries'), 'query_id')
    control = placement['control']
    widget = placement['definition']['widget']
    plain = (kind == 'text' and not placement['dataset_ids'] and not placement['queries']
             and placement['definition'].keys() <= {'widget', 'position', 'mobilePosition'}
             and set(widget) == {'name', 'multilineTextboxSpec'}
             and type(widget['multilineTextboxSpec']) is dict and set(widget['multilineTextboxSpec']) == {'lines'}
             and type(widget['multilineTextboxSpec']['lines']) is list
             and all(type(line) is str for line in widget['multilineTextboxSpec']['lines']))
    supported = kind in ('table', 'bar', 'line', 'counter') or control is not None
    valid = complete and (plain or (bool(placement['queries']) and supported))
    for entry in placement['queries']:
        name, query = entry['name'], entry['query']
        dataset = query.get('datasetName')
        fields, controls = bindings.get(dataset, ({}, set()))
        row = observed.pop((name,), {})
        columns = query.get('fields', [])
        verified = (row.get('query_sha256') == digest(query) and row.get('dataset_id') == dataset
                    and type(row.get('fields')) is list and len(row['fields']) == len(columns))
        if query.get('parameters'):
            verified = verified and not columns and row.get('has_parameters') is True and pid in controls
        else:
            verified = (verified and bool(columns) and row.get('has_parameters') is False
                        and all(type(r) is dict and _text(f.get('name')) and r.get('id') == f['name']
                                and fields.get(f['name']) == r.get('expression_sha256') == digest(f.get('expression'))
                                for f, r in zip(columns, row['fields'])))
        valid = valid and verified
        items.add(aid, 'query', pid + '/query/' + quote(name, safe=''), 'approximation' if verified else 'blocked',
                  'Check grain, sorting, limits and totals.' if verified else 'Resolve the query bindings in DMA.',
                  [entry, row], owner='OAA' if verified else 'DMA')
    _need(not observed, 'unselected_query')
    if control is not None:
        valid = valid and bool(control['bindings'])
        items.add(aid, 'control', pid, 'approximation' if valid else 'blocked',
                  'Verify scope, defaults, exclusions and reset.' if valid else 'Resolve control bindings and scope.',
                  control, scope=control['scope'])
    items.add(aid, 'placement', pid, 'approximation' if valid else 'blocked',
              'Check layout and behavior against the selected draft.' if valid else 'Resolve placement evidence.',
              placement, optional=plain and valid, page_id=placement['page_id'], widget_id=placement['widget_id'],
              kind=kind)


def build(wave, inventory, report, *, exclusions=None):
    """After resume, inventory every selected item. Only static notes can be excluded."""
    assets = _scope(wave, inventory, report)
    scope_pin = digest({k: v for k, v in wave.items() if k != 'target_sha256'})
    items = _Items(wave, report, exclusions)
    placements = _index(report['placements'], 'asset_id', 'placement_id')
    dependencies = _index(report['dependencies'], 'asset_id', 'dataset_id')
    plans = _index(report['tests'], 'source_id')
    mappings = defaultdict(list)
    for row in report['mappings']:
        _need(type(row) is dict and _text(row.get('asset_id')) and _text(row.get('dataset_id')), 'invalid_mapping')
        mappings[row['asset_id'], row['dataset_id']].append(row)
    for asset in assets:
        aid = asset['asset_id']
        complete = inventory['coverage'] == 'complete' and not asset['provisional']
        if (not complete or report['blockers'] or report['proposals'] or not report['mappings']
                or not _text(wave['model_revision']) or not _text(wave.get('model_id'))
                or digest(None) in (wave['semantic_sha256'], wave['target_sha256'])):
            items.add(aid, 'model', aid, 'blocked', 'Resolve source, model and access gaps before review.',
                      items.report, owner='DMA')
        items.add(aid, 'dashboard', aid, 'direct' if complete else 'blocked',
                  'Draft identity retained.' if complete else 'Confirm the complete draft and listing.',
                  asset['source_sha256'])
        for key in ('filters', 'parameters', 'settings', 'uiSettings'):
            if asset['metadata'].get(key):
                presentation = key == 'uiSettings'
                items.add(aid, key, aid, 'approximation' if presentation else 'blocked',
                          'Verify the presentation.' if presentation else 'Review dashboard-level behavior.',
                          asset['metadata'][key])
        for page in asset['pages']:
            items.add(aid, 'page', page['id'], 'direct' if complete else 'blocked',
                      'Page membership retained.' if complete else 'Verify the original page listing.', page)
        consumers = defaultdict(list)
        for placement in asset['placements']:
            for name in placement['dataset_ids']:
                consumers[name].append(placement['id'])
        bindings = {}
        placed = {p['id']: p for p in asset['placements']}
        for dataset in asset['datasets']:
            name = dataset['id']
            key = aid, name
            dependency = dependencies.pop(key, {})
            plan = plans.pop((dependency.get('source_id'),), None)
            bindings[name] = _dataset(items, aid, dataset, consumers[name], dependency, mappings.pop(key, []), plan,
                                      placed, scope_pin)
        for name in sorted(consumers.keys() - bindings.keys()):
            missing = dependencies.pop((aid, name), {})
            items.add(aid, 'dataset', name, 'blocked', 'The referenced dataset is missing.', missing, owner='DMA')
        for placement in asset['placements']:
            _placement(items, aid, placement, placements.pop((aid, placement['id']), {}), bindings, complete)
    _need(not (placements or dependencies or plans or mappings), 'evidence_outside_selection')
    _need(not items.remaining, 'unknown_or_stale_exclusion')
    result = dict(schema='databricks-aibi-content.v1', wave_sha256=items.wave, model_report_sha256=items.report,
                  destination=wave['destination'], items=list(items.rows.values()),
                  blockers=[k for k, v in items.rows.items() if v['status'] == 'blocked'],
                  native_validation='not_run', production_ready=False, **flow.OFFLINE)
    flow._bytes(result)
    return result
