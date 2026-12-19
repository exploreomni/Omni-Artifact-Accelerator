"""Private, migration-only method and destination decisions. No network access."""
from contextlib import contextmanager
from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

_spec = importlib.util.spec_from_file_location('route_project', Path(__file__).with_name('analyst_project.py'))
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)
need = P.need
ID = re.compile(r'[a-zA-Z0-9_.:-]{1,200}')
SEMANTICS = ('fields', 'formulas', 'joins', 'grain', 'nulls', 'dates', 'filters', 'access')
BEHAVIOR = ('writeback', 'actions', 'embeds', 'hidden_dependencies', 'pivots', 'custom_workflow',
            'shared_controls', 'layout_required', 'role_dependent', 'unresolved_calculations')
SUCCESSOR = 'evidence/migration-successor.json'


def sha(value):
    return P.digest(P.canonical(value))


def text(value):
    return isinstance(value, str) and value == value.strip() and 0 < len(value) <= 256 and value.isprintable()


def _read_observation(directory, step, identity, operation, *args):
    """Bound discovery before an engagement exists. Store only a fingerprint and error counts."""
    key = sha([step, identity])
    path = directory / ('read-' + key + '.json')
    with P.local_file_lock(directory / ('.read-' + key + '.lock'), single_link=True):
        counts = P.read_json(path)[0] if path.exists() else {'failed': 0, 'rate_limited': 0}
        need(counts['failed'] < 2 and counts['rate_limited'] < 3,
             'migration.repeated_' + step + '_failure_check_access_or_supply_pinned_observation')
        try:
            response = operation(*deepcopy(args))
        except Exception:
            # Connector exception messages and bodies can contain private details.
            response = None
        if (type(response) is dict and (type(response.get('status')) is not int or response['status'] < 400)
                and ('kind' if step == 'definition' else 'tenant') in response):
            if any(counts.values()):
                P.write_json(path, {'failed': 0, 'rate_limited': 0}, replace=True)
            return response
        reason = 'rate_limited' if type(response) is dict and response.get('status') == 429 else 'failed'
        counts[reason] += 1
        P.write_json(path, counts, replace=path.exists())
        raise ValueError('migration.' + step + '_' + reason + '_check_connection_before_retry')


def capture(directory, host, selection):
    """Trusted host hook. A link identifies discovery scope only, never a remote job or credential."""
    directory = P.no_links(directory)
    need(directory.is_dir() and type(selection) is dict, 'migration.discovery_scope')
    sanitize(selection, P.json_bytes(selection))
    try:
        authorized = host.authorize_discovery(deepcopy(selection))
    except Exception:
        authorized = False
    need(authorized is True, 'migration.authorize_read_first')
    # Read the definition first so only its actual dependencies are requested.
    source = _read_observation(directory, 'definition', selection, host.read_definition, selection)
    sanitize(source, P.json_bytes(source))
    need(type(source) is dict and source.get('kind') == 'definition'
         and source.get('source_ids') == selection.get('source_ids')
         and source.get('platform') == selection.get('platform'), 'migration.resolve_selected_definition')
    target = _read_observation(directory, 'binding', [selection, sha(source)], host.read_binding, selection, source)
    need(type(target) is dict and target.get('tenant') == selection.get('tenant')
         and target.get('model') == selection.get('model'), 'migration.target_changed')
    records = {name: (obj, P.json_bytes(obj)) for name, obj in [('source', source), ('target', target)]}
    sanitize(target, records['target'][1])
    index = {'schema_version': 1}
    for name, (_, raw) in records.items():
        digest = P.digest(raw)
        path = directory / (name + '-' + digest + '.json')
        if path.exists():
            need(P.read_bytes(path) == raw, 'migration.retained_capture_changed')
        else:
            P.private_write(path, raw)
        index[name] = {'path': path.name, 'sha256': digest}
    path = directory / ('assessment-' + sha(index) + '.json')
    if path.exists():
        need(P.read_json(path)[0] == index, 'migration.retained_index_changed')
    else:
        P.write_json(path, index)
    return path


def sanitize(obj, raw):
    need(len(raw) <= P.MAX_BYTES, 'migration.capture_too_large')
    P.routing_helper('context_packets').scan(raw)
    def check(value):
        if type(value) is dict:
            for key, child in value.items():
                need(key.casefold().replace('-', '_') not in {
                    'authorization', 'password', 'api_key', 'access_token', 'client_secret', 'refresh_token',
                    'cookie', 'private_key', 'credentials', 'raw_response'}, 'migration.redact_capture')
                check(child)
        elif type(value) is list:
            for child in value:
                check(child)
    check(obj)


def read_capture(path):
    """The small assessment indexes two independently retained, sanitized observations."""
    path = P.no_links(path)
    spec, _ = P.read_json(path)
    need(type(spec) is dict and spec.get('schema_version') == 1, 'migration.assessment_version')
    records = {}
    for name in ('source', 'target'):
        pin = spec.get(name)
        if pin is None:
            continue
        need(type(pin) is dict, 'migration.observation_pin')
        obj, raw = P.read_json(P.relative_file(path.parent, pin.get('path')))
        need(P.digest(raw) == pin.get('sha256') and type(obj) is dict, 'migration.changed_' + name)
        sanitize(obj, raw)
        records[name] = (obj, raw)
    return records


def _sigma_control(control, source, multiple):
    if not multiple:
        return 'targets' not in control and control.get('target') == source.get('tile')
    # A control can affect several placements. A one-query shortcut cannot use this form.
    if 'targets' not in control:
        return text(control.get('target'))
    targets = control['targets']
    return ('target' not in control and type(targets) is list and bool(targets)
            and all(map(text, targets)) and len(targets) == len(set(targets)))


def _sigma_needs_app(behavior, requires_app):
    return (requires_app or behavior.get('custom_workflow') or behavior.get('writeback')
            or behavior.get('input_tables') == 'editable')


def _sigma_destination(s, t, missing, express, requires_app):
    """Recommend a destination. Standard review is independent of which surface fits."""
    behavior = s.get('behavior', {})
    capabilities = t.get('capabilities', {})
    tables = behavior.get('input_tables', 'none')
    if tables not in ('none', 'read_only', 'editable'):
        missing.append('Do people edit the input tables here or only read existing values?')
    if behavior.get('unresolved_sql', False) is not False:
        missing.append('Get the missing SQL or its approved definition and verify the calculation against Omni.')
    if behavior.get('unresolved_calculations'):
        missing.append('Check the unresolved Sigma calculations and their results against Omni.')
    counts = [s.get(k) for k in ('queries', 'visible_tiles', 'placements')] + [s.get('tabs', 1)]
    if not all(type(n) is int and n > 0 for n in counts):
        missing.append('Check how many tabs, queries and chart placements are in scope.')
    elif counts[-1] > 1:
        express.append('Verify each tab, including which controls affect it and which leave it unchanged.')
    if tables == 'read_only':
        express.append('Verify where the read-only input values come from and who can see them.')
    if missing:
        return None, missing[0]
    if _sigma_needs_app(behavior, requires_app):
        if capabilities.get('app') is False:
            missing.append('This workflow needs an App. Check whether the selected Omni workspace supports Apps.')
            return None, missing[0]
        why = ('I recommend an Omni App for editing rows. Confirm where changes go and who may save them.'
               if tables == 'editable' or behavior['writeback'] else
               'An Omni App is the best fit for the required custom workflow.')
        express.append('Review the workflow and its permissions before enabling any actions.')
        return 'app', why
    if not express and workbook_fit(s, t):
        return 'workbook', 'An Omni workbook keeps this single query editable with its original filters.'
    if capabilities.get('dashboard') is not True:
        missing.append('Check whether the selected Omni workspace supports a dashboard for this layout and its filters.')
        return None, missing[0]
    if counts[-1] > 1:
        why = 'I recommend an Omni dashboard to keep the tabs and their filters together.'
    elif behavior['pivots']:
        why = 'I recommend an Omni dashboard. Check pivot groupings, totals and filters before building.'
    elif behavior['hidden_dependencies']:
        why = 'I recommend an Omni dashboard. Verify the hidden calculations and dependencies behind the visible charts.'
    elif tables == 'read_only':
        why = 'I recommend an Omni dashboard. This page reads input values without editing them.'
    elif behavior['shared_controls'] or behavior['layout_required'] or any(n > 1 for n in counts):
        why = 'I recommend an Omni dashboard to preserve the page layout and how its filters work.'
    else:
        why = 'I recommend an Omni dashboard. This analysis needs more than the verified single-query workbook supports.'
    return 'dashboard', why


def assess(records, treatment='preserve', method='accelerator', *, requires_app=False, dashboard_fit=None,
           _legacy=False):
    """Offer the next question without changing the pinned assessment used on resume."""
    result = _assessment(records, treatment, method, requires_app=requires_app, _legacy=_legacy)
    if not _legacy and result['next_action'] == 'standard_workflow':
        source, target = records['source'][0], records['target'][0]
        _, basis = P.migration_surface(None, treatment, source['platform'], source['asset_type'],
                                       requires_app, dashboard_fit)
        prompt = P.migration_destination_question(basis, target.get('capabilities'))
        if 'next_step' in result:
            prompt['summary'] = result['next_step'] + ' ' + prompt['summary']
        result.update(prompt)
    return result


def _assessment(records, treatment, method, *, requires_app, _legacy):
    need(method in ('accelerator', 'importer') and treatment in P.TREATMENTS, 'migration.invalid_choice')
    s = records.get('source', ({},))[0]
    t = records.get('target', ({},))[0]
    sigma = s.get('platform') == 'sigma' and treatment == 'preserve' and method == 'accelerator'
    guided = sigma and not _legacy
    ids = s.get('source_ids')
    target = {key: t.get(key) for key in ('tenant', 'model', 'connection', 'topic')}
    gaps, missing = [], []
    if not (s.get('via') in ('api', 'cli', 'mcp', 'export') and s.get('kind') == 'definition'
            and text(s.get('authorization_ref')) and text(s.get('revision'))
            and text(s.get('asset_type')) and text(s.get('platform'))
            and re.fullmatch('[a-z0-9_-]{1,64}', s['platform'])
            and type(ids) is list and 0 < len(ids) <= 512 and all(map(text, ids)) and len(ids) == len(set(ids))):
        missing.append('Get read access to the selected Sigma page or an approved export with its definition and version.'
                       if guided else 'Capture the authorized source definition, selected IDs and revision. A link or result set alone is insufficient.')
    if not (t.get('via') in ('api', 'cli', 'mcp', 'export') and text(t.get('authorization_ref'))
            and text(target['tenant']) and re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::\d+)?', target['tenant'])
            and urlsplit(target['tenant']).hostname and text(target['model']) and ID.fullmatch(target['model'])
            and text(target['connection']) and text(t.get('revision'))):
        missing.append('Check the selected Omni workspace, data connection and current model version.'
                       if guided else 'Verify the target tenant, connection and model revision.')
    ready = not missing
    if not text(target['topic']):
        missing.append('Check which existing Omni data matches this page.' if guided else 'Identify the governed Topic.')
    # Values are normalized semantic evidence, not a single caller-supplied fit flag.
    need(all(type(x.get('semantics', {})) is dict for x in (s, t)), 'migration.invalid_semantics')
    for key in SEMANTICS:
        left, right = [x.get('semantics', {}).get(key) for x in (s, t)]
        if any(value is None or value == '' or value == 'unknown' or
               (key in ('fields', 'grain', 'nulls', 'dates', 'access') and not value)
               or (key == 'fields' and (type(value) is not list or not all(map(text, value)))) for value in (left, right)):
            missing.append('Compare ' + key + ' in Sigma and Omni.' if guided else 'Verify ' + key)
        elif P.canonical(left) != P.canonical(right):
            gaps.append(key)
    reuse = 'mismatch' if gaps else 'incomplete' if missing else 'verified'
    if gaps:
        missing.append('Resolve only these semantic differences — ' + ', '.join(gaps))
    rec, why = None, 'Retain the existing surface policy.'
    express = []
    capable = t.get('capabilities', {})
    need(type(capable) is dict, 'migration.capabilities')
    if method == 'importer':
        why = 'Check export, mapping, scope and transfer approval in importer preflight.'
    elif sigma:
        behavior = s.get('behavior', {})
        need(type(behavior) is dict, 'migration.behavior')
        if not all(type(behavior.get(k)) is bool for k in BEHAVIOR):
            missing.append('Check the Sigma page for hidden data, interactions and values people can change.'
                           if guided else 'Inventory the selected behavior and dependencies.')
        multiple = any(type(s.get(k)) is int and s[k] > 1 for k in ('tabs', 'visible_tiles', 'placements'))
        controls = s.get('controls')
        if not (type(controls) is list and (controls or text(s.get('no_controls_evidence')))
                and all(type(c) is dict and text(c.get('id')) and ID.fullmatch(c['id'])
                        and text(c.get('kind')) and text(c.get('label'))
                        and (c.get('target') == s.get('tile') if _legacy else _sigma_control(c, s, multiple))
                        and {'default', 'changed', 'reset'} <= c.keys()
                        and c['default'] == c['reset'] and c['default'] != c['changed'] for c in controls)
                and len(controls) == len({c['id'] for c in controls})):
            missing.append('Verify control targets, defaults, changed values and reset or supply evidence of no controls.')
        if not (all(text(s.get(k)) for k in ('page', 'tile', 'query_id', 'audience', 'lineage_ref'))
                and all(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', s[k]) for k in ('page', 'tile'))):
            missing.append('Identify the page, tile, query, lineage and audience.')
        if not (type(ids) is list and len(ids) == 1 and all(type(s.get(k)) is int and s[k] == 1
                for k in ('queries', 'visible_tiles', 'placements'))):
            express.append('Use standard review for multiple or unknown queries and placements.')
        if any(behavior.get(k) for k in ('actions', 'embeds', 'hidden_dependencies', 'pivots',
                                          'role_dependent', 'unresolved_calculations')):
            express.append('Use standard review for nontrivial behavior, calculations or access.')
        if type(controls) is list and len(controls) > 1 and not s.get('combination_cases'):
            express.append('Capture material control combinations.')
        if not _legacy:
            rec, why = _sigma_destination(s, t, missing, express, requires_app)
            if reuse == 'verified' and (behavior.get('unresolved_sql', False) is not False or
                                        behavior.get('unresolved_calculations') is not False or
                                        behavior.get('input_tables', 'none') not in ('none', 'read_only', 'editable')):
                reuse = 'incomplete'
        # Replay the original decision exactly for pinned routes created before explicit Sigma routing.
        elif behavior.get('custom_workflow') or behavior.get('writeback'):
            rec, why = 'app', 'Custom workflows and writeback require full design and authorization.'
            express.append(why)
        elif not (missing or express):
            if workbook_fit(s, t):
                rec, why = 'workbook', 'One editable query fits the verified Topic and its tab filters.'
            elif capable.get('dashboard') is True:
                rec, why = 'dashboard', 'Shared controls, layout or unavailable workbook behavior require a dashboard.'
            else:
                missing.append('Review a local query or qualify a compatible destination and its controls.')
        if rec is None:
            why = (missing + express)[0]
    choices = ['app'] if rec == 'app' else ['dashboard', 'app']
    if rec == 'workbook':
        choices.insert(0, 'workbook')
    if 'dashboard' in choices and capable.get('dashboard') is not True:
        choices.remove('dashboard')
    guidance = {}
    if not _legacy and s.get('platform') == 'lightdash' and method == 'accelerator':
        guidance['next_step'] = 'Check the model with DMA, then review the private content proposal in chat.'
    if guided:
        if capable.get('app') is False:
            choices.remove('app')
        guidance['summary'] = why if rec else 'I need more information to recommend an Omni destination.'
        guidance['next_step'] = 'Would you like to use this destination?' if rec else why
        if rec and type(ids) is list and len(ids) == 1:
            guidance['pilot_review'] = P.routing_helper('sigma_pilot').capture_plan(s)
    return {'schema_version': 1, 'method': method, 'coordinator': 'oaa', 'treatment': treatment,
            **guidance,
            'next_action': ('importer_preflight' if method == 'importer' and ready else
                            'confirm_destination' if rec else 'resolve_evidence' if missing else 'standard_workflow'),
            'choices': choices if sigma and rec else [],
            'recommendation': rec, 'reason': why, 'model_fit': reuse, 'gap_ids': gaps,
            'questions': missing + express, 'identity_ready': ready, 'express_eligible': bool(
                sigma and rec in ('workbook', 'dashboard') and not (missing or express)),
            'evidence': {k: P.digest(v[1]) for k, v in records.items()}, 'authorizes_write': False}


def workbook_fit(s, t):
    caps = t['capabilities'] if 'capabilities' in t else {}
    behavior = s.get('behavior', {})
    return (not behavior.get('layout_required') and not behavior.get('shared_controls')
            and caps.get('editable_workbook') is True and text(caps.get('verification_ref'))
            and caps.get('transport') in ('mcp', 'api', 'cli')
            and (not s.get('controls') or (caps.get('tab_filters') is True and len(s['controls']) == 1
                and s['controls'][0]['kind'] in ('date', 'date_range'))))


def decision(records, treatment, method, destination, platform, kind, requires_app, previous=None, *,
             _legacy=False, _pilot=True):
    # Route IDs include the original recommendation and reason. Keep mutable
    # interview wording out of both new selections and replay of existing ones.
    info = _assessment(records, treatment, method, requires_app=requires_app, _legacy=_legacy)
    need(info['identity_ready'], 'migration.capture_source_and_target_first')
    s, t = records['source'][0], records['target'][0]
    need(not platform or platform.casefold() == s['platform'], 'migration.platform_changed')
    need(not kind or kind.casefold() == s['asset_type'].casefold(), 'migration.source_kind_changed')
    need(destination, 'migration.confirm_destination_before_init')
    if method == 'importer':
        need(destination != 'workbook', 'migration.importer_model_target_is_not_an_analysis_workbook')
    if destination == 'workbook':
        need(info['express_eligible'] and info['recommendation'] == 'workbook' and not requires_app,
             'migration.workbook_not_qualified')
    simple = info['express_eligible'] and not requires_app and (destination == 'workbook' or
        (destination == 'dashboard' and t.get('capabilities', {}).get('dashboard') is True))
    route = {k: info[k] for k in ('schema_version', 'coordinator', 'method', 'treatment', 'evidence',
                                  'model_fit', 'gap_ids', 'recommendation', 'reason')}
    if not _legacy and s['platform'] == 'sigma' and treatment == 'preserve' and method == 'accelerator':
        behavior = s.get('behavior', {})
        if _sigma_needs_app(behavior, requires_app):
            need(destination in ('app', 'both'), 'migration.resolve_required_app_behavior')
        if destination in ('app', 'both'):
            need(t.get('capabilities', {}).get('app') is not False, 'migration.app_unavailable')
        if destination in ('dashboard', 'both'):
            need(t.get('capabilities', {}).get('dashboard') is not False, 'migration.dashboard_unavailable')
        need(behavior.get('input_tables', 'none') in ('none', 'read_only', 'editable'),
             'migration.resolve_input_table_usage')
        need(behavior.get('unresolved_sql', False) is False, 'migration.resolve_source_sql')
        route['destination_policy'] = 'sigma-preserve-v2'
        if _pilot and len(s['source_ids']) == 1:
            route['pilot_review'] = 'sigma-tabs-v1'
    route.update(source_platform=s['platform'], source_kind=s['asset_type'], source_ids=s['source_ids'],
                 revision=s['revision'], target={k: t.get(k) for k in ('tenant', 'model', 'connection', 'topic')},
                 target_revision=t['revision'], destination=destination, selection='explicit',
                 express=simple, previous=previous)
    route['route_id'] = sha(route)
    return route


def retain(root, project, prepared):
    route, records = prepared
    project['migration_route'] = route
    for key, (_, raw) in records.items():
        P.private_write(root / ('inputs/route-' + key + '.json'), raw)
    P.write_json(root / 'contracts/migration-route.json', {'project': project['id'], 'route': route})


def validate(root, project):
    route = project.get('migration_route')
    path = root / 'contracts/migration-route.json'
    if route is None:
        need('workbook' not in project['surfaces'] and not os.path.lexists(path), 'migration.missing_route')
        return
    need(type(route) is dict and project.get('mode') == 'migration' and
         route.get('treatment') == project.get('migration_treatment') and
         route.get('destination') == ('both' if len(project['surfaces']) == 2 else project['surfaces'][0]),
         'migration.route_changed')
    need(P.read_json(path)[0] == {'project': project['id'], 'route': route}, 'migration.route_pin_changed')
    records = {k: P.read_json(P.relative_file(root, 'inputs/route-' + k + '.json')) for k in ('source', 'target')}
    routing = project['surface_routing']
    expected = decision(records, route['treatment'], route['method'], route['destination'],
                        routing['source_platform'], routing['source_kind'], routing['requires_app'], route['previous'],
                        _legacy='destination_policy' not in route, _pilot='pilot_review' in route)
    need(P.canonical(expected) == P.canonical(route), 'migration.stale_assessment')


def summary(root, project):
    route = project.get('migration_route')
    if not route:
        handoff = project.get('coordinator_handoff', {})
        default = 'dma' if project.get('dma_continuation') else 'oaa'
        return {'coordinator': handoff.get('coordinator', default),
                **({'route_id': handoff['decision_sha256']} if handoff else {}),
                'superseded': os.path.lexists(root / SUCCESSOR),
                'method': 'accelerator', 'destination': project['surfaces'], 'selection':
                project.get('surface_routing', {}).get('basis', 'retained'), 'authorizes_write': False}
    result = {k: route[k] for k in ('coordinator', 'method', 'destination', 'route_id', 'express',
                                   'model_fit', 'gap_ids', 'selection', 'recommendation', 'reason')}
    result.update(authorizes_write=False, superseded=os.path.lexists(root / SUCCESSOR))
    if route['method'] == 'importer':
        status = P.routing_helper('bi_import_handoff').status(root)
        result['import'] = {k: status[k] for k in ('run_id', 'status', 'pending') if k in status}
    return result


def active(root, project, method):
    need(project.get('mode') == 'migration' and project.get('migration_route', {}).get('method', 'accelerator') == method,
         'migration.method_conflict')
    need(not os.path.lexists(root / SUCCESSOR), 'migration.resume_linked_successor')
    route = project.get('migration_route', {})
    if route.get('previous'):
        path = 'evidence/migration-predecessor.json'
        need(os.path.lexists(root / path), 'migration.incomplete_successor')
        link = P.read_json(P.relative_file(root, path))[0]
        need(link.get('prior_id') == route['previous'] and link.get('new_route') == route['route_id']
             and link.get('successor_id') == project['id'], 'migration.incomplete_successor')
    if method != 'importer':
        need(not os.path.lexists(root / 'evidence/bi-import.json'), 'migration.reconcile_unknown_import')


@contextmanager
def writer(root, method):
    root = P.no_links(root)
    with P.local_file_lock(root / 'evidence/.migration-owner.lock', single_link=True):
        _, project = P.load_project(root)
        active(root, project, method)
        check_scope(root, project)
        yield project


# Operation classes never grant credentials, execution or publication.
OPERATIONS = {
    'model_read': ('getmodeltopic', 'getmodelviews', 'listmodels', 'listmodeltopics', 'getmodel',
                   'gettopic', 'listtopics', 'modelsgetviews', 'modelsgettopic', 'describemodelyaml'),
    'query': ('getdata', 'runquery', 'queryrun', 'queriesrun', 'executequery'),
    'document_read': ('getdocument', 'getdashboard', 'getapp', 'getappdraft', 'documentsget', 'listdocuments'),
    'document_write': ('createdocument', 'updatedocument', 'updatedraft', 'documentscreate', 'documentsupdatedraft'),
    'import_model': ('importbimodel',), 'import_content': ('importbicontent', 'biimportsstartcontent'),
    'import_status': ('getbiimport', 'biimportsget'), 'import_mapping': ('getbiimportmapping', 'biimportsmapping'),
    'import_transfer': ('biimportscreate',), 'import_start': ('biimportsstart',),
    'import_decision': ('acceptbiimport', 'cancelbiimport', 'rejectbiimport', 'biimportsdecide'),
}
ENDPOINTS = {
    r'GET /api/v1/models/[^/]+/(?:topics|views)(?:/[^/]+)?': 'model_read',
    r'POST /api/v1/query/run': 'query',
    r'GET /api/v2/documents/[^/]+': 'document_read',
    r'(?:POST /api/v2/documents|PATCH /api/v2/documents/[^/]+(?:/draft/[^/]+)?)': 'document_write',
    r'POST /api/unstable/bi-imports': 'import_transfer',
    r'POST /api/unstable/bi-imports/[^/]+/start': 'import_start',
    r'POST /api/unstable/bi-imports/[^/]+/content': 'import_content',
    r'GET /api/unstable/bi-imports/[^/]+': 'import_status',
    r'GET /api/unstable/bi-imports/[^/]+/mapping': 'import_mapping',
    r'POST /api/unstable/bi-imports/[^/]+/(?:accept|reject|cancel)': 'import_decision',
}


def classify(provider, operation):
    if provider != 'omni' or not text(operation):
        return None
    # Only canonical route identities. The host retains the actual parameters.
    if re.fullmatch(r'[A-Z]+ /[a-zA-Z0-9/_-]+', operation):
        return next((purpose for path, purpose in ENDPOINTS.items() if re.fullmatch(path, operation)), None)
    name = re.sub(r'^(?:mcp__(?:codex_apps__)?omni(?:__|_)|omni[. _-])', '', operation.casefold())
    name = re.sub(r'[. _-]', '', name)
    return next((purpose for purpose, names in OPERATIONS.items() if name in names), None)


def require_operation(root, purpose, provider, operation):
    root, project = P.load_project(root)
    need(purpose in OPERATIONS and classify(provider, operation) == purpose, 'migration.wrong_operation')
    if purpose.startswith('import'):
        active(root, project, 'importer')
        need(purpose in ('import_status', 'import_mapping', 'import_content', 'import_model'),
             'migration.separate_import_authority_required')
    elif purpose == 'document_write':
        active(root, project, 'accelerator')
        check_scope(root, project)
        need(not project.get('migration_route', {}).get('gap_ids'), 'migration.verify_returned_binding_first')
    return {'purpose': purpose, 'eligible': True, 'authorizes_write': False}


def check_scope(root, project):
    route = project.get('migration_route')
    if not route or not os.path.lexists(root / 'contracts/migration-workbook.json'):
        return None
    status = P.routing_helper('migration_workbook').status(root, project)
    if not status or status['status'] == 'continued':
        return None
    need(status['status'] == 'confirmed', 'migration.confirm_current_wave')
    wave, raw = P.read_json(P.relative_file(root, status['wave']['path']))
    need(P.digest(raw) == status['wave']['sha256'] and wave['platform'].casefold() == route['source_platform']
         and set(route['source_ids']) <= {a['asset_id'] for a in wave['assets']
                                        if a['asset_type'].casefold() == route['source_kind'].casefold()},
         'migration.outside_confirmed_wave')
    return status['wave']['sha256']


def handoff(root, decision=None):
    root, project = P.load_project(root)
    active(root, project, 'accelerator')
    route = project.get('migration_route')
    need(route and route['gap_ids'], 'migration.no_verified_model_gap')
    P.interview_context(root, project)
    shared = P.routing_helper('interview_decisions').handoff(project)
    wave = check_scope(root, project)
    if decision is not None:
        need(type(decision) is dict and decision.get('route_id') == route['route_id']
             and decision.get('gap_ids') == route['gap_ids'] and text(decision.get('decision_ref'))
             and decision.get('allow_model_changes') is True, 'migration.confirm_model_scope')
        P.routing_helper('migration_workbook').immutable(root, 'model-scope', decision)
    return dict(schema_version=1, coordinator='oaa', coordinator_id=project['id'],
                **({'interview': shared} if shared else {}),
                decision_sha256=route['route_id'], method=route['method'], source_platform=route['source_platform'],
                source_revision=route['revision'], assets=[{'asset_type': route['source_kind'], 'asset_id': key}
                                                          for key in route['source_ids']],
                destination='multiple' if route['destination'] == 'both' else route['destination'],
                treatment=route['treatment'], model_id=route['target']['model'], target_origin=route['target']['tenant'],
                gap_ids=route['gap_ids'], confirmed_wave_sha256=wave, allow_model_changes=decision is not None,
                **({'pilot_review': route['pilot_review']} if 'pilot_review' in route else {}),
                allow_warehouse_changes=False, authorizes_target_write=False)


def _reconciled(root):
    for folder in ('.omni-native', '.omni-app-native'):
        executions = P.no_links(root / folder / 'executions')
        if not executions.exists():
            continue
        for item in executions.iterdir():
            directory = P.no_links(item)
            if not directory.is_dir():
                continue
            intent = directory / 'intent.json'
            if not os.path.lexists(intent):
                continue
            evidence = directory / 'reconciliation.json'
            if not os.path.lexists(evidence):
                evidence = directory / 'receipt.json'
            need(evidence.exists(), 'migration.reconcile_native_write')
            latest = P.read_json(evidence)[0]
            need(latest.get('candidate_sha256') == P.read_json(intent)[0].get('candidate_sha256') == item.name
                 and latest.get('status') in ('readback_matched', 'before_state_observed'),
                 'migration.reconcile_native_write')


def _copy_pin(root, output, pin):
    raw = P.read_bytes(P.relative_file(root, pin['path']))
    need(P.digest(raw) == pin['sha256'], 'migration.changed_original_source')
    path = P.no_links(output / pin['path'])
    if path.exists():
        need(P.read_bytes(path) == raw, 'migration.conflicting_retained_input')
        return
    for folder in reversed(path.parents):
        if output in folder.parents and not folder.exists():
            if os.name == 'nt':
                P.routing_helper('windows_files').mkdir_private(folder)
            else:
                folder.mkdir(mode=0o700)
    P.private_write(path, raw)


def successor(root, assessment, destination, method, *, output=None, confirmation=None):
    """Preview first. Never re-purpose an old candidate or migrate approvals."""
    root, project = P.load_project(root)
    current_interview = P.interview_context(root, project)
    old = project.get('migration_route', {})
    with writer(root, old.get('method', 'accelerator')):
        need(not project.get('dma_continuation') and not project.get('dma_import'),
             'migration.reconcile_retained_dma_scope_first')
        _reconciled(root)
        prior = summary(root, project)
        need(not prior.get('import', {}).get('pending'), 'migration.reconcile_import_first')
        intent = 'evidence/analytical-workbook-intent.json'
        if os.path.lexists(root / intent):
            need(P.read_json(P.relative_file(root, intent))[0].get('status') == 'verified',
                 'migration.reconcile_workbook_first')
        records = read_capture(assessment)
        treatment = project.get('migration_treatment')
        new = decision(records, treatment, method, destination, None, None, False, project['id'])
        if not old and project.get('surface_routing', {}).get('source_platform'):
            need(project['surface_routing']['source_platform'].casefold() == new['source_platform'],
                 'migration.changed_source_platform')
        if old:
            need(all(old[k] == new[k] for k in ('source_ids', 'source_platform', 'source_kind')),
                 'migration.changed_scope')
        wave = check_scope(root, {**project, 'migration_route': new})
        state = P.stage_status(root)
        need(state.get('status') != 'invalid', 'migration.reconcile_original_engagement')
        preview = {'prior_id': project['id'], 'prior_route': old.get('route_id'),
                   'new_route': new['route_id'], 'destination': destination, 'method': method,
                   'confirmed_wave': wave, 'prior_stage_tail': state.get('tail_sha256'),
                   'renew': ['destination', 'source_specification', 'design', 'candidate', 'reviews', 'external_writes'],
                   'authorizes_write': False}
        if current_interview and current_interview['updates']:
            preview['interview_revision'] = current_interview['revision']
        if output is None:
            return {**preview, 'preview_sha256': sha(preview)}
        need(type(confirmation) is dict and confirmation.get('preview_sha256') == sha(preview)
             and text(confirmation.get('decision_ref')) and text(confirmation.get('remote_reconciliation_ref'))
             and confirmation.get('pending_writes') is False, 'migration.reconcile_and_confirm_successor')
        # The child's previous ID keeps its writer inactive until every retained input is verified.
        output = P.no_links(output)
        need(not output.exists() and output.parent == root.parent, 'migration.new_sibling_required')
        result = P.init(output, project['name'], 'migration', destination, migration_treatment=treatment,
                        context_policy=project.get('context_policy'), prepared_route=(new, records))
        # The same report may change output. Retain confirmed goals, never
        # account choices, approvals, display preferences or pending proposals.
        retained = P.routing_helper('interview_decisions').handoff(project)
        if retained and old and old['revision'] == new['revision']:
            P.interview(output, dict(revision=P.interview(output)['revision'], items=retained['items']))
        # Reuse only immutable, verified inputs, never a prior stage journal or a write authorization.
        for record in project['sources'] if not old or old['revision'] == new['revision'] else []:
            src = record['path']
            if not src.startswith('inputs/') or src in ('inputs/route-source.json', 'inputs/route-target.json'):
                continue
            _copy_pin(root, output, record)
            P.register(output, 'sources', src, record['id'])
        if os.path.lexists(root / 'contracts/migration-workbook.json'):
            tracker = P.routing_helper('migration_workbook')
            saved = tracker.read_state(root, project)
            need(saved['status'] in ('continued', 'confirmed'), 'migration.reconcile_tracker')
            for pin in [saved['source']['capture'], saved['inventory'], *saved.get('review_inputs', []),
                        *([saved['wave']] if wave else [])]:
                tracker.check_pin(root, pin)
                _copy_pin(root, output, pin)
            saved = {**saved, 'project_id': P.load_project(output)[1]['id']}
            P.write_json(output / 'contracts/migration-workbook.json', saved)
            need(check_scope(output, P.load_project(output)[1]) == wave, 'migration.scope_changed')
        need(P.interview(root).get('revision') == (current_interview or {}).get('revision') and
             P.stage_status(root).get('tail_sha256') == preview['prior_stage_tail'] and
             check_scope(root, {**project, 'migration_route': new}) == wave, 'migration.changed_during_transfer')
        link = {**preview, 'successor': output.name, 'successor_id': P.load_project(output)[1]['id'],
                'decision_ref': confirmation['decision_ref'],
                'reconciliation_ref': confirmation['remote_reconciliation_ref']}
        P.write_json(root / SUCCESSOR, link)
        P.write_json(output / 'evidence/migration-predecessor.json', link)
        return result


def _lightdash_paths():
    scripts = Path(__file__).resolve().parent
    return (scripts.parent.parent / 'omni-artifact-translator/scripts/lightdash_content.py',
            scripts / 'lightdash_drift.py', scripts / 'lightdash_review.py', scripts / 'lightdash_migration.py',
            scripts / 'lightdash_evidence.py', scripts / 'migration_chat_review.py', scripts / 'migration_route.py')


def lightdash_converter_sha256():
    """Pin the installed converter and checks, independent of checkout line endings."""
    return sha([(path.name, path.read_text(encoding='utf-8')) for path in _lightdash_paths()])


def lightdash_proposal(current):
    """Read-only proposal for a confirmed Lightdash wave. Never load a converter from input."""
    def load(path):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    revision = lightdash_converter_sha256()
    translator, drift, review = map(load, _lightdash_paths()[:3])
    wave, recap, bindings = review.evidence(current)
    comparison = drift.compare(wave, current['live'], current['publication'])
    content = translator.translate(current['inputs'][1], wave, current['report'], exclusions=current.get('exclusions'))
    if not comparison['blockers']:
        need(current['live']['origin'] == bindings['origin'], 'lightdash.destination_changed')
        destinations = {(r['asset_type'], r['asset_id']): r['destination'] for r in current['live']['documents']}
        for asset in content['assets']:
            asset['destination'] = destinations[asset['asset_type'], asset['asset_id']]
    files = dict(content=content, drift=comparison)
    result = dict(schema_version='migration-proposal.v1', source_platform='lightdash', route=wave['destination'],
                  revision=review.REVISION, converter_sha256=revision, bindings=bindings, files=files,
                  status=review.disposition(wave, recap, bindings, files), production_ready=False,
                  target_write_authority=False, migration_accepted=False)
    review.digest(result)
    need(revision == lightdash_converter_sha256(), 'lightdash.converter_changed')
    return result
