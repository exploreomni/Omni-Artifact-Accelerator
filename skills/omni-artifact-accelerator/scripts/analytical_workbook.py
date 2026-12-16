#!/usr/bin/env python3
"""Portable Sigma analysis. Local preparation and readback, trusted-host-only delivery."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
KIND = 'oaa_analytical_workbook'
INTENT = 'evidence/analytical-workbook-intent.json'
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z')
HASH = re.compile(r'[0-9a-f]{64}\Z')


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = _load('workbook_project', HERE / 'analyst_project.py')
SCHEMA = _load('workbook_queries', HERE.parents[1] / 'omni-app-engineer/scripts/native_authoring.py')


def _native():
    # Only use the existing pure tab-ownership merge. Never invoke the native CLI or writer.
    import _imp
    key = '_oaa_workbook_merge_' + P.digest(str(HERE).encode())
    _imp.acquire_lock()
    try:
        if key not in sys.modules:
            file = HERE.parents[1] / 'omni-bi-engineer/scripts/omni_native.py'
            spec = importlib.util.spec_from_file_location(key, file)
            sys.modules[key] = module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except BaseException:
                del sys.modules[key]
                raise
        return sys.modules[key]
    finally:
        _imp.release_lock()


def _need(ok, code):
    P.need(ok, 'analytical_workbook.' + code)


def _text(value):
    return type(value) is str and 0 < len(value) <= 256 and value == value.strip() and value.isprintable()


def _hash(value):
    return P.digest(P.canonical(value))


def _same(a, b):
    return P.canonical(a) == P.canonical(b)


def _read(root, path):
    data, raw = P.read_json(P.relative_file(root, path))
    return data, P.digest(raw)


def _predicate(value, depth=0):
    """Bounded field filters, with no raw SQL or nested query override."""
    if depth > 4 or type(value) is not dict:
        return False
    if value.get('type') == 'composite':
        return (set(value) == {'type', 'filters', 'conjunction'} and value['conjunction'] in ('AND', 'OR')
                and type(value['filters']) is list and bool(value['filters'])
                and all(_predicate(item, depth + 1) for item in value['filters']))
    if (set(value) - {'type', 'kind', 'values', 'left_side', 'right_side', 'is_negative', 'treat_nulls_as_false'}
            or any(type(value[k]) is not bool for k in ('is_negative', 'treat_nulls_as_false') if k in value)):
        return False
    if value.get('type') in ('null', 'boolean'):
        return not (set(value) & {'values', 'left_side', 'right_side', 'kind'})
    if not _text(value.get('kind')):
        return False
    if value.get('type') == 'date':
        bounds = [value[k] for k in ('left_side', 'right_side') if k in value]
        return 'values' not in value and bool(bounds) and all(map(_text, bounds))
    return (value.get('type') in ('string', 'number') and not (set(value) & {'left_side', 'right_side'})
            and type(value.get('values')) is list and all(type(v) in (str, int, float) for v in value['values']))


def _check_route(project):
    route = project.get('migration_route')
    _need(project.get('mode') == 'migration' and project.get('migration_treatment') == 'preserve'
          and project.get('surfaces') == ['workbook'] and type(route) is dict
          and route.get('coordinator') == 'oaa' and route.get('method') == 'accelerator'
          and route.get('source_platform') == 'sigma' and route.get('destination') == 'workbook'
          and route.get('express') is True and route.get('model_fit') == 'verified',
          'sigma_preservation_route_required')
    return route


def _query(spec, binding, target):
    key, tab = spec['key'], spec['tab']
    _need(type(key) is str and re.fullmatch('[1-9][0-9]{0,8}', key), 'numeric_tab_key')
    _need(type(tab) is dict and set(tab) <= {'name', 'type', 'topicName', 'query', 'isSql', 'queryType', 'resultConfig'}
          and tab.get('type') == 'query' and tab.get('topicName') == target['topic']
          and tab.get('queryType', 'TOPIC') == 'TOPIC' and tab.get('isSql') is False and _text(tab.get('name')),
          'editable_topic_query_only')
    q = tab['query']
    _need(type(q) is dict and set(q) <= set(SCHEMA.CREATE_QUERY_ENVELOPE) | {
        'fields', 'table', 'limit', 'version', 'filters', 'sorts', 'join_paths_from_topic_name'}
        and all(_same(q.get(k), t()) for k, t in SCHEMA.CREATE_QUERY_ENVELOPE.items())
        and all(type(q[k]) is t for k, t in SCHEMA.OPTIONAL_QUERY_TYPES.items() if k in q)
        and _text(q.get('table')) and type(q.get('limit')) is int and 0 < q['limit'] <= 10000
        and q.get('join_paths_from_topic_name', target['topic']) == target['topic']
        and binding['query_sha256'] == _hash(q), 'reviewed_semantic_query_required')
    fields = q['fields']
    _need(all(_predicate(value) for value in q.get('filters', {}).values()), 'unsupported_filter')
    _need(type(fields) is list and fields and all(map(_text, fields)) and len(set(fields)) == len(fields)
          and all(type(sort) is dict and set(sort) == {'column_name', 'sort_descending'}
                  and sort['column_name'] in fields and type(sort['sort_descending']) is bool for sort in q.get('sorts', [])),
          'fields_or_sort')
    order = tab.get('resultConfig', {'columnOrder': fields})
    _need(type(order) is dict and set(order) == {'columnOrder'} and type(order['columnOrder']) is list
          and len(order['columnOrder']) == len(fields) and set(order['columnOrder']) == set(fields),
          'display_order')
    columns = binding['columns']
    _need(type(columns) is list and all(type(c) is dict and set(c) == {'field', 'label', 'format', 'source_field'}
          and all(_text(c[k]) for k in ('field', 'label', 'source_field'))
          and (c['format'] is None or _text(c['format'])) for c in columns)
          and [c['field'] for c in columns] == order['columnOrder'], 'reviewed_column_metadata')
    return q


def _scenarios(q, binding):
    states = {'default': q}
    change = binding['date_control']
    if change is not None:
        _need(type(change) is dict and set(change) == {'source_control_id', 'field', 'changed_filter'}
              and _text(change['field']) and _predicate(change['changed_filter'])
              and change['field'] in q.get('filters', {})
              and q['filters'][change['field']]['type'] == change['changed_filter']['type'] == 'date'
              and not _same(change['changed_filter'], q['filters'][change['field']]), 'date_control_state')
        changed = copy.deepcopy(q)
        changed['filters'][change['field']] = change['changed_filter']
        states.update(changed=changed, reset=q)
    expected = binding['result_sha256']
    _need(type(expected) is dict and set(expected) == set(states)
          and all(type(h) is str and HASH.fullmatch(h) for h in expected.values())
          and expected.get('reset', expected['default']) == expected['default'], 'reference_results')
    return states


def _source_cases(source, binding, states):
    """Use the independent, complete source results. A self-consistent target fixture is insufficient."""
    P.routing_helper('sigma_express').baseline(source)
    mapping = {c['source_field']: c['field'] for c in binding['columns']}
    _need(len(mapping) == len(binding['columns']), 'ambiguous_column_lineage')
    contexts = {}
    for name in states:
        case_id = name if name == 'default' else name + '-' + binding['date_control']['source_control_id']
        case = source['cases'][case_id]
        rows = []
        for row in case['rows']:
            _need(type(row) is dict, 'source_row')
            if row.keys() == mapping.keys():
                rows.append({field: row[alias] for alias, field in mapping.items()})
            else:
                _need(set(row) == set(mapping.values()), 'source_column_coverage')
                rows.append(row)
        _need(_hash(rows) == binding['result_sha256'][name], 'source_result_mismatch')
        contexts[name] = case['context']
    return contexts


def _workbook_only(state, plan):
    _need(type(state) is dict and state.get('name') == plan['document']['name']
          and state.get('modelId') == plan['target']['model'] and state.get('app') is None
          and state.get('containers') is None and state.get('hasDashboard', False) is False
          and state.get('hasApp', False) is False, 'wrong_document_or_surface')
    tabs = state.get('queryPresentations', {})
    _need(type(tabs.get('data')) is dict and type(tabs.get('order')) is list
          and set(tabs['order']) == set(tabs['data']) and len(tabs['order']) == len(tabs['data']),
          'complete_tab_inventory')
    return tabs


def _context(plan):
    b = plan['binding']
    return {'target': plan['target'], 'principal': b['principal'], 'document': plan['document'],
            'target_revision': plan['target_revision'],
            'access_sha256': b['access_sha256'], 'lineage_sha256': b['lineage_sha256']}


def _compile(root, project, path):
    route = _check_route(project)
    spec, sha = _read(root, path)
    action = spec.get('action')
    patch = action == 'patch_draft'
    _need(action in ('create', 'patch_draft') and set(spec) == {
        'action', 'document', 'key', 'tab', 'binding'} | ({'before'} if patch else set()), 'spec')
    doc = spec['document']
    _need(type(doc) is dict and set(doc) == {'identifier', 'draft_id', 'name', 'folder_id', 'visibility'}
          and _text(doc['name']) and len(doc['name']) <= 254 and _text(doc['visibility'])
          and (doc['folder_id'] is None or _text(doc['folder_id']))
          and type(doc['identifier']) is str and (ID if patch else SCHEMA.CREATE_ID).fullmatch(doc['identifier']),
          'destination')
    _need((type(doc['draft_id']) is str and ID.fullmatch(doc['draft_id']) and doc['identifier'] != doc['draft_id'])
          if patch else doc['draft_id'] is None, 'draft_identity')
    b, binding_sha = _read(root, spec['binding'])
    _need(type(b) is dict and set(b) == {'source_ids', 'revision', 'target', 'principal', 'baseline_sha256',
          'access_sha256', 'lineage_sha256', 'query_sha256', 'columns', 'date_control', 'result_sha256'}
          and all(_same(b[k], route[k]) for k in ('source_ids', 'revision', 'target')) and _text(b['principal'])
          and all(type(b[k]) is str and HASH.fullmatch(b[k]) for k in ('baseline_sha256', 'access_sha256', 'lineage_sha256')),
          'verified_binding_required')
    source, source_sha = _read(root, 'inputs/route-source.json')
    target, target_sha = _read(root, 'inputs/route-target.json')
    _need(source_sha == route['evidence']['source'] and target_sha == route['evidence']['target'],
          'assessment_changed')
    semantics = target['semantics']
    _need(b['access_sha256'] == _hash({'principal': b['principal'], 'access': semantics['access']})
          and b['lineage_sha256'] == _hash(semantics), 'reviewed_lineage_or_access_changed')
    _need(len(source['controls']) == int(b['date_control'] is not None)
          and (not source['controls'] or source['controls'][0]['id'] == b['date_control']['source_control_id']),
          'control_coverage_required')
    query = _query(spec, b, route['target'])
    _need((set(query['fields']) | set(query.get('filters', {}))) <= set(semantics['fields']),
          'field_outside_verified_topic')
    contexts = _source_cases(source, b, _scenarios(query, b))
    key = spec['key']
    plan = {'schema_version': 1, 'kind': KIND, 'surface': 'workbook', 'project_id': project['id'],
            'route_id': route['route_id'], 'route_sha256': _hash(route), 'target': route['target'],
            'transport': target['capabilities']['transport'], 'target_revision': route['target_revision'],
            'spec': path, 'spec_sha256': sha, 'binding': b, 'binding_sha256': binding_sha,
            'action': action, 'document': doc, 'owned_query_keys': [key], 'contexts': contexts}
    presentations = {'data': {key: spec['tab']}}
    body = {'queryPresentations': presentations}
    if patch:
        before, plan['before_sha256'] = _read(root, spec['before'])
        _need(set(before) == set(_context(plan)) | {'state', 'revision', 'workbook_model_id', 'draft_conflict',
                                                   'has_app', 'has_dashboard'}
              and all(_same(before[k], v) for k, v in _context(plan).items())
              and before['has_app'] is False and before['has_dashboard'] is False
              and before['draft_conflict'] is False and _text(before['revision']) and _text(before['workbook_model_id']),
              'named_draft_or_conflict')
        tabs = _workbook_only(before['state'], plan)
        if key not in tabs['data']:
            presentations['order'] = [*tabs['order'], key]
        else:
            prior = tabs['data'][key]
            _need(prior.get('type') in ('blank', 'query') and set(prior) - {'model_extension_id'} <= set(spec['tab'])
                  and not any(t.get('sourceQueryPresentationKey') == key for t in tabs['data'].values()),
                  'existing_tab_requires_review')
        ownership = {'query_keys': [key], 'control_ids': [], 'container_keys': [], 'settings': [], 'metadata': [],
                     'tab_order': 'order' in presentations, 'control_order': False}
        native = _native()
        try:
            native.expected_state(before['state'], body, ownership)
        except native.NativeError:
            raise ValueError('analytical_workbook.unsafe_draft_patch') from None
        plan['before'] = before
    else:
        _need(doc['folder_id'] is not None or doc['visibility'] == 'private', 'personal_visibility')
        presentations['order'] = [key]
        body.update(containers=None, identifier=doc['identifier'], name=doc['name'], modelId=route['target']['model'])
        if doc['folder_id'] is not None:
            body['folderId'] = doc['folder_id']
    plan['request'] = body
    plan['request_sha256'] = _hash(body)
    return plan


def prepare(root, spec, output):
    """Build a portable request only after the source choice and design checkpoint."""
    root, project = P.load_project(root)
    _check_route(project)
    route = P.routing_helper('migration_route')
    route.active(root, project, 'accelerator')
    route.check_scope(root, project)
    gate = P.stage_require(root, 'build')
    plan = _compile(root, project, spec)
    _need(plan['binding']['baseline_sha256'] == gate['migration_baseline']['baseline_sha256'], 'baseline_changed')
    _need(re.fullmatch(r'deliverables/[A-Za-z0-9_-]{1,96}\.json', output), 'new_deliverable_required')
    raw = P.json_bytes(plan)
    _need(len(raw) <= P.MAX_BYTES, 'oversized_plan')
    P.private_write(root / output, raw)
    return {'status': 'prepared_only', 'candidate': output, 'sha256': P.digest(raw), 'action': plan['action'],
            'request_sha256': plan['request_sha256'], 'publication_authorized': False}


def validate_candidate(root, project, paths):
    """Recompile once from pinned inputs, including retained binary snapshots."""
    _check_route(project)
    found, envelopes = [], []
    for path, sha in paths.items():
        if not path.lower().endswith(('.json', '.bin')):
            continue
        try:
            obj, current = _read(root, path)
        except ValueError:
            continue  # Supporting images and other binary artifacts.
        if type(obj) is dict and obj.get('kind') == 'analyst_candidate' and path.endswith('/candidate.json'):
            envelopes.append(obj)
        if type(obj) is dict and obj.get('kind') == KIND:
            _need(current == sha and _same(_compile(root, project, obj['spec']), obj), 'candidate_changed')
            found.append({'candidate': path, 'sha256': sha, 'action': obj['action'],
                          'owned_query_keys': obj['owned_query_keys'], 'baseline_sha256': obj['binding']['baseline_sha256']})
    _need(len(found) == 1, 'one_plan_required')
    if envelopes:
        primary = [name for name, role in envelopes[0]['artifact_roles'].items() if role == 'primary']
        _need(len(envelopes) == 1 and len(primary) == 1 and envelopes[0]['project_id'] == project['id']
              and envelopes[0]['retained'][primary[0]] == found[0]['candidate']
              and envelopes[0]['artifacts'][primary[0]] == found[0]['sha256'], 'primary_workbook_required')
    return found[0]


def _readback(plan, phase, image):
    _need(phase in ('candidate', 'draft' if plan['action'] == 'patch_draft' else 'published'), 'wrong_phase')
    _need(type(image) is dict and set(image) == set(_context(plan)) | {
        'state', 'phase', 'revision', 'workbook_model_id', 'editable', 'columns', 'has_dashboard', 'has_app'}
        and image['phase'] == phase and image['editable'] is True and image['has_dashboard'] is False
        and image['has_app'] is False and _text(image['revision']) and _text(image['workbook_model_id'])
        and all(_same(image[k], v) for k, v in _context(plan).items()), 'readback_context_or_access')
    state = image['state']
    tabs = _workbook_only(state, plan)
    before = plan.get('before')
    expected = copy.deepcopy(plan['request']['queryPresentations'])
    key = plan['owned_query_keys'][0]
    if before:
        _need(before['workbook_model_id'] == image['workbook_model_id']
              and (phase != 'draft' or image['revision'] != before['revision'])
              and _same({k: v for k, v in state.items() if k != 'queryPresentations'},
                        {k: v for k, v in before['state'].items() if k != 'queryPresentations'}),
              'draft_context_changed')
        existing = before['state']['queryPresentations']
        expected = {**existing, **expected, 'data': {**existing['data'], **expected['data']}}
    actual = copy.deepcopy(tabs)
    _need(key in tabs['data'], 'missing_tab')
    owned = actual['data'][key]
    # Only discard known, inactive server additions on our own editable tab.
    owned.pop('model_extension_id', None)
    for k, v in SCHEMA.CREATE_PRESENTATION_DEFAULTS.items():
        if k not in expected['data'][key] and k in owned and _same(owned[k], v):
            del owned[k]
    _need(_same(actual, expected), 'tab_order_or_content_changed')
    _need(_same(image['columns'], plan['binding']['columns']), 'column_labels_formats_or_lineage')
    return _scenarios(owned['query'], plan['binding'])


def _check_runs(plan, image, runs):
    states = _readback(plan, image['phase'], image)
    _need(type(runs) is list and len(runs) == len(states), 'missing_query_state')
    for (scenario, query), result in zip(states.items(), runs):
        _need(type(result) is dict and set(result) == {'scenario', 'query', 'rows', 'complete', 'principal', 'context',
              'revision', 'workbook_model_id', 'key'} and result['key'] == plan['owned_query_keys'][0]
              and result['scenario'] == scenario and result['complete'] is True
              and _same(result['context'], plan['contexts'][scenario])
              and all(_same(result[k], image[k]) for k in ('principal', 'revision', 'workbook_model_id'))
              and _same(result['query'], query), 'query_or_execution_context_changed')
        rows = result['rows']
        _need(type(rows) is list and all(type(row) is dict and set(row) == set(query['fields']) for row in rows)
              and _hash(rows) == plan['binding']['result_sha256'][scenario], 'result_mismatch')


def _validated(root, path):
    root, project = P.load_project(root)
    plan, sha = _read(root, path)
    _need(type(plan) is dict and plan.get('kind') == KIND and _same(plan, _compile(root, project, plan['spec'])),
          'candidate_changed')
    return plan, sha


def verify(root, candidate, observations):
    """Check retained evidence only. A passing local check cannot authorize a write."""
    plan, sha = _validated(root, candidate)
    if type(observations) is not dict:
        observations, _ = _read(root, observations)
    phase = observations.get('phase') if type(observations) is dict else None
    report = {'status': 'blocked', 'phase': phase if phase in ('candidate', 'draft', 'published') else None,
              'candidate_sha256': sha, 'findings': [], 'qualification': 'supplied_observations_only'}
    try:
        _need(type(observations) is dict and set(observations) == {'candidate_sha256', 'phase', 'image', 'runs'}
              and observations['candidate_sha256'] == sha and observations['image']['phase'] == phase,
              'wrong_candidate_or_phase')
        _check_runs(plan, observations['image'], observations['runs'])
        report['status'] = 'verified'
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        code = str(exc) if type(exc) is ValueError and str(exc).startswith('analytical_workbook.') else 'invalid_observation'
        report['findings'].append(code)
    return report


def _binding(root, candidate):
    plan, sha = _validated(root, candidate)
    create = plan['action'] == 'create'
    gate = P.stage_require(root, 'release' if create else 'review')
    _need(gate['required'] and gate.get('candidate') and
          any(p['sha256'] == sha for p in gate['candidate']['artifacts'])
          and gate['migration_baseline']['baseline_sha256'] == plan['binding']['baseline_sha256'],
          'current_frozen_candidate_required')
    doc = plan['document']
    binding = {**_context(plan), 'action': plan['action'], 'project_id': plan['project_id'], 'transport': plan['transport'],
               'route_id': plan['route_id'], 'candidate_sha256': sha, 'iteration_sha256': gate['candidate_sha256'],
               'owned_query_keys': plan['owned_query_keys'], 'request_sha256': plan['request_sha256'],
               'publishes_immediately': create, 'revision': plan.get('before', {}).get('revision'),
               'before_sha256': plan.get('before_sha256'), 'method': 'POST' if create else 'PATCH',
               'path': '/api/v2/documents' if create else
                       '/api/v2/documents/' + doc['identifier'] + '/draft/' + doc['draft_id']}
    return plan, binding


def _qualified(host, binding, write):
    operations = {'readback', 'run_query'}
    if write:
        operations.update({'inspect', 'authorize', binding['action']})
    else:
        operations.add('confirm_write')
    if not all(callable(getattr(host, name, None)) for name in operations | {'capabilities'}):
        return False
    cap = _host_check(host.capabilities, binding)
    return (type(cap) is dict and cap.get('qualified') is True and cap.get('principal') == binding['principal']
            and cap.get('transport') == binding['transport'] and _same(cap.get('target'), binding['target'])
            and type(cap.get('operations')) is list
            and operations <= set(cap['operations']))


def _host_check(operation, binding):
    try:
        return operation(copy.deepcopy(binding))
    except Exception:
        raise ValueError('analytical_workbook.host_preflight_unavailable') from None


def _finish(root, candidate, host, plan, intent):
    binding = intent['binding']
    phase = 'published' if plan['action'] == 'create' else 'draft'
    image = host.readback(copy.deepcopy(binding))
    states = _readback(plan, phase, image)
    runs = [host.run_query(copy.deepcopy(binding), image['revision'], image['workbook_model_id'], name,
                           copy.deepcopy(query)) for name, query in states.items()]
    observed = {'candidate_sha256': binding['candidate_sha256'], 'phase': phase, 'image': image, 'runs': runs}
    report = verify(root, candidate, observed)
    if report['status'] != 'verified':
        return {**report, 'status': 'reconciliation_required'}
    raw = P.json_bytes(observed)
    _need(len(raw) <= P.MAX_BYTES, 'oversized_observation')
    evidence = 'evidence/analytical-workbook-' + P.digest(raw) + '.json'
    if not (root / evidence).exists():
        P.private_write(root / evidence, raw)
    _need(_read(root, evidence)[1] == P.digest(raw), 'retained_observation_changed')
    P.write_json(root / INTENT, {**intent, 'status': 'verified', 'evidence': evidence,
                                'evidence_sha256': P.digest(raw), 'revision': image['revision']}, replace=True)
    return {**report, 'evidence': evidence, 'qualification': 'host_readback_and_query_replay'}


def _delivery(root, candidate, host, *, reconcile):
    root, _ = P.load_project(root)
    with P.routing_helper('migration_route').writer(root, 'accelerator'):
        existing = _read(root, INTENT)[0] if (root / INTENT).exists() else None
        if existing is not None and existing.get('status') == 'verified':
            _need(_validated(root, candidate)[1] == existing['binding']['candidate_sha256']
                  and _read(root, existing['evidence'])[1] == existing['evidence_sha256'], 'different_or_stale_receipt')
            return {'status': 'already_verified', 'evidence': existing['evidence']}
        if existing is not None and not reconcile:
            return {'status': 'reconciliation_required'}
        if reconcile:
            _need(existing and existing.get('status') == 'outcome_unknown', 'pending_write_required')
        plan, binding = _binding(root, candidate)
        if not _qualified(host, binding, not reconcile):
            return {'status': 'blocked', 'findings': ['qualified_workbook_host_required']}
        if reconcile:
            _need(_same(existing['binding'], binding), 'reconciliation_target_changed')
            intent = existing
        else:
            # A route selection or local plan never confers live authority. The host must
            # independently authenticate the user and verify ownership and live visibility.
            approval = _host_check(host.authorize, binding)
            _need(type(approval) is dict and approval.get('authorized') is True
                  and approval.get('binding_sha256') == _hash(binding) and _text(approval.get('reference'))
                  and _text(approval.get('approver')), 'exact_host_approval_required')
            current = _host_check(host.inspect, binding)
            expected = plan.get('before', {**_context(plan), 'identifier_available': True})
            _need(_same(current, expected), 'target_drift_or_open_draft')
            _need(_same(_binding(root, candidate)[1], binding), 'candidate_or_authority_changed')
            intent = {'status': 'outcome_unknown', 'binding': binding,
                      'approver': approval['approver'], 'approval_reference': approval['reference']}
            P.write_json(root / INTENT, intent)
        try:
            if reconcile:
                # A look-alike document after a slug collision is not proof that we wrote it.
                _need(host.confirm_write(copy.deepcopy(binding)) == _hash(binding), 'unattributed_write')
            else:
                # One fixed transport operation, no publish-draft, discard, fallback or retry.
                result = getattr(host, plan['action'])(copy.deepcopy(binding), P.canonical(plan['request']))
                if result.get('status') == 409:
                    return {'status': 'reconciliation_required', 'findings': ['draft_or_identifier_conflict']}
                doc = binding['document']
                _need(result['status'] == (201 if plan['action'] == 'create' else 200)
                      and result['identifier'] == doc['identifier'] and result.get('draftIdentifier') == doc['draft_id'],
                      'unconfirmed_write')
            return _finish(root, candidate, host, plan, intent)
        except Exception:
            # Never print connector errors, raw responses or a success after ambiguous transport.
            return {'status': 'reconciliation_required', 'findings': ['unconfirmed_write_or_readback']}


def apply(root, candidate, host):
    """Trusted host only. Never resolve a provider from files, environment variables or CLI."""
    return _delivery(root, candidate, host, reconcile=False)


def reconcile(root, candidate, host):
    """Read back the original intent. No write retry."""
    return _delivery(root, candidate, host, reconcile=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('prepare', 'verify'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--project', type=Path, required=True)
        for field in (('spec', 'output') if name == 'prepare' else ('candidate', 'observations')):
            cmd.add_argument('--' + field, required=True)
    args = parser.parse_args(argv)
    try:
        result = (prepare(args.project, args.spec, args.output) if args.command == 'prepare'
                  else verify(args.project, args.candidate, args.observations))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError and str(exc).startswith('analytical_workbook.') else 'invalid_input_or_gate'
        result = {'status': 'blocked', 'findings': [reason]}
    print(json.dumps(result, sort_keys=True))
    return 1 if result['status'] == 'blocked' else 0


if __name__ == '__main__':
    sys.exit(main())
