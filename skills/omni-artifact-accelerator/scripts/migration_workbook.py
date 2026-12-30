"""Optional migration intake. Persist local source evidence, owner decisions and immutable wave receipts."""
import importlib.util
from pathlib import Path
from collections import defaultdict
import os
import re
import json

HERE = Path(__file__).resolve().parent
STATE = 'contracts/migration-workbook.json'
LOCK = 'contracts/.migration-workbook.lock'
CHOICES = ['create', 'use_existing', 'continue']
ASSET_KINDS = {'dashboard', 'look', 'report', 'workbook', 'app', 'page', 'card', 'project',
               'liveboard', 'answer', 'document', 'analysis', 'pro_code_app', 'dossier', 'app_studio_app', 'custom_app', 'subpage'}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


P = module('workbook_project', HERE / 'analyst_project.py')
register = module('workbook_register', HERE / 'migration_register.py')


def source_module(name):
    return module(name, HERE.parents[1] / 'omni-artifact-translator' / 'scripts' / (name + '.py'))


def text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 1024 and all(ord(c) >= 32 for c in value)


def fields(request, required, optional=()):
    P.need(isinstance(request, dict) and set(required) <= request.keys() <= set(required) | set(optional)
           and all(text(v) for v in request.values()), 'migration_workbook_invalid_request')


def pin(root, path):
    return {'path': path, 'sha256': P.digest(P.read_bytes(P.relative_file(root, path)))}


def check_pin(root, record):
    P.need(pin(root, record['path']) == record, 'migration_workbook_input_changed')


def immutable(root, name, value):
    raw = P.json_bytes(value)
    digest = P.digest(raw)
    path = f'contracts/migration-{name}-{digest}.json'
    try:
        P.private_write(root / path, raw)
    except FileExistsError:
        P.need(pin(root, path)['sha256'] == digest, 'migration_workbook_evidence_collision')
    return {'path': path, 'sha256': digest}


def read_state(root, project):
    if not os.path.lexists(root / STATE):
        return None
    state = P.read_json(P.relative_file(root, STATE))[0]
    P.need(isinstance(state, dict) and state.get('schema') == 'oaa-migration-workbook.v1'
           and state.get('project_id') == project['id'], 'migration_workbook_state_invalid')
    return state


def eligible(root, project):
    return (project['mode'] == 'migration' and
            P.routing_helper('product_intent').check(root)['scope'] != 'focused_repair')


def source_metadata(asset, details, links=()):
    if not isinstance(details, dict):
        return asset
    usage = details.get('usage')
    if text(usage):
        asset['usage'] = usage
    else:
        counters = {key: details[key] for key in ('view_count', 'viewCount', 'last_viewed_at', 'lastViewedAt')
                    if type(details.get(key)) in (int, str)}
        if counters:
            asset['usage'] = json.dumps(counters, sort_keys=True, ensure_ascii=False)
    values = details.get('dependencies', [])
    values = [val for val in values if text(val)] if isinstance(values, list) else []
    deps = list(dict.fromkeys([*values, *links]))
    if deps:
        asset['dependencies'] = deps
    return asset


def listing(root, request):
    """Project native asset identities. Export aliases, tile locators and surrogate object IDs are never substitutes."""
    captured = P.relative_file(root, request['source'])
    value, raw = P.read_json(captured)
    P.need(isinstance(value, dict), 'migration_workbook_source_listing_required')
    access = request['access']
    P.need(access in ('read_only_listing', 'approved_export'), 'migration_workbook_source_access_required')
    ignored, missing = 0, 0
    if value.get('schema') == 'databricks-aibi-inventory.v1' or value.get('platform') == 'databricks_aibi':
        source = module('aibi_source', HERE / 'databricks_aibi_source.py')
        inventory = source.validate_inventory(value)
        P.need(access == 'approved_export' and not any(a['provisional'] for a in inventory['assets']),
               'migration_workbook_confirm_dashboard_identity_and_revision')
    elif value.get('schema') == 'lightdash-snapshot.v1':
        inventory = source_module('lightdash_capture').capture(value)
        P.need(inventory['access'] == access, 'migration_workbook_source_mode_mismatch')
    elif value.get('schema_version') == 'sigma-source-operation.v1':
        sigma = source_module('sigma_source_contract')
        sigma.envelope(value)
        P.need(value['evidence_mode'] == 'live_tenant' and value['operation'] == 'inventory' and access == 'read_only_listing',
               'migration_workbook_live_listing_required')
        instance = value['request']['expected_organization_id']
        rows = [{'asset_type': 'workbook', 'asset_id': str(r.get('workbookId', r.get('id'))),
                 'title': str(r.get('name') or r.get('title') or '')}
                for r in value['result']['workbooks'] if r.get('readable') is not False]
        inventory = {'platform': 'sigma', 'instance': instance, 'scope': json.dumps(value['request']['scope'], sort_keys=True),
                     'captured_at': value['observed_at'], 'coverage': 'partial', 'assets': rows}
    elif value.get('contract_version') == 'domo-to-omni.portfolio-inventory.v1':
        def vendor_digest(data, key):
            canonical = json.dumps({k: v for k, v in data.items() if k != key}, ensure_ascii=False,
                                   sort_keys=True, separators=(',', ':'), allow_nan=False)
            return 'sha256:' + P.digest(canonical.encode())
        P.need(value.get('immutable') is True and vendor_digest(value, 'portfolio_hash') == value.get('portfolio_hash')
               and isinstance(value.get('objects'), list) and text(request.get('scope')) and text(request.get('captured_at')),
               'migration_workbook_invalid_domo_portfolio')
        rows = []
        for obj in value['objects']:
            P.need(isinstance(obj, dict) and obj.get('object_hash') == vendor_digest(obj, 'object_hash')
                   and isinstance(obj.get('identity'), dict), 'migration_workbook_domo_object_changed')
            identity = obj['identity']
            kind, native = identity.get('object_type'), identity.get('native_id')
            if kind not in ASSET_KINDS:
                ignored += 1
            elif type(native) not in (str, int) or not str(native).strip():
                missing += 1
            else:
                rows.append({'asset_type': kind, 'asset_id': str(native),
                             'title': obj.get('title') or identity.get('title') or ''})
        inventory = {'platform': 'domo', 'instance': value.get('source_tenant_ref'), 'scope': request['scope'],
                     'captured_at': request['captured_at'], 'coverage': 'partial', 'assets': rows}
    elif value.get('schema_version') == 'looker-visual-capture.v1':
        looker = source_module('looker_capture')
        capture = looker.check_capture(captured)
        mode = capture['producer']['mode']
        P.need((access == 'read_only_listing' and mode == 'rest' and capture['evidence_mode'] == 'live_tenant') or
               (access == 'approved_export' and mode in ('supplied_api', 'supplied_files')),
               'migration_workbook_source_mode_mismatch')
        source = capture['source']
        dashboard = looker.dashboard(source['dashboard_export'])
        identity = source['identity']
        item = {'asset_type': 'dashboard', 'asset_id': str(dashboard['id']), 'title': dashboard.get('title') or ''}
        inventory = {'platform': 'looker', 'instance': identity['source_instance'],
                     'scope': 'dashboard ' + str(dashboard['id']), 'captured_at': capture['created_at'],
                     'coverage': 'partial', 'assets': [source_metadata(item, dashboard)]}
    elif value.get('kind') in ('omni_analyst_source_inventory', 'source_adapter_result'):
        P.need(access == 'approved_export' and all(text(request.get(k)) for k in ('instance', 'scope', 'captured_at')),
               'migration_workbook_export_identity_required')
        packaged = value['kind'] == 'omni_analyst_source_inventory'
        platform = value['source']['platform'] if packaged else value['source']
        P.need(text(platform) and value.get('schema_version') == 1 and isinstance(value.get('assets' if packaged else 'objects'), list)
               and isinstance(value.get('dependencies', []), list),
               'migration_workbook_invalid_export')
        rows = []
        by_source = defaultdict(list)
        for dep in value.get('dependencies', []):
            if isinstance(dep, dict):
                source_key = dep.get('from_source_key') if packaged else dep.get('source_id')
                target_key = dep.get('to_source_key') if packaged else dep.get('target')
                if text(source_key) and text(target_key):
                    by_source[source_key].append(target_key)
        for item in value['assets' if packaged else 'objects']:
            P.need(isinstance(item, dict), 'migration_workbook_invalid_asset')
            kind = item.get('kind')
            # A Look reference can surface as a typed definition. Query definitions and nested marks are dependencies.
            identity = item.get('source_identity') or {}
            payload = item.get('source_payload' if packaged else 'details') or {}
            P.need(isinstance(identity, dict) and isinstance(payload, dict) and isinstance(kind, str),
                   'migration_workbook_invalid_asset')
            if packaged and platform.casefold() == 'domo' and payload.get('object_type') in ASSET_KINDS:
                kind = payload['object_type']
            if not packaged and platform.casefold() == 'hex' and kind == 'hex_project':
                kind = 'project'
            if packaged and kind == 'definition' and identity.get('reference_kind') == 'look':
                kind = 'look'
            if kind not in ASSET_KINDS or (kind == 'page' and platform.casefold() != 'domo'):
                ignored += 1
                continue
            native = item.get('source_id' if packaged else 'native_id')
            if (type(native) not in (str, int) or not str(native).strip()
                    or (packaged and identity.get('id_kind') != 'native_id')
                    or (not packaged and platform.casefold() == 'tableau' and kind == 'dashboard')):
                # Tableau's offline adapter stores a workbook-scoped dashboard name in native_id.
                missing += 1
                continue
            asset = {'asset_type': kind, 'asset_id': str(native), 'title': item.get('title' if packaged else 'name') or ''}
            source_key = identity.get('object_key') if packaged else item.get('id')
            rows.append(source_metadata(asset, payload, by_source.get(source_key, [])))
        inventory = {'platform': platform, 'instance': request['instance'], 'scope': request['scope'],
                     'captured_at': request['captured_at'], 'coverage': 'partial' if missing else 'unknown', 'assets': rows}
    else:
        P.need({'platform', 'instance', 'scope', 'captured_at', 'coverage', 'assets'} <= value.keys(),
               'migration_workbook_source_listing_required')
        inventory = value
    for key in ('instance', 'scope', 'captured_at'):
        if key in request:
            P.need(request[key] == inventory[key], 'migration_workbook_source_context_mismatch')
    register.validate_inventory(inventory)
    return inventory, {'capture': {'path': request['source'], 'sha256': P.digest(raw)}, 'access': access,
                       'reference': request['reference'], 'unidentified_assets': missing, 'excluded_detail_rows': ignored}


def status(root, project=None):
    root, project = P.load_project(root) if project is None else (root, project)
    state = read_state(root, project) if project['mode'] == 'migration' else None
    if state is None or not eligible(root, project):
        return None
    result = {key: state[key] for key in ('status', 'source', 'inventory', 'tracker', 'config', 'preview_sha256', 'wave') if key in state}
    if state['status'] == 'continued':
        return result
    try:
        check_pin(root, state['source']['capture'])
        check_pin(root, state['inventory'])
        if state['status'] in ('preview', 'confirmed'):
            for record in state['review_inputs']:
                check_pin(root, record)
        if state['status'] == 'confirmed':
            check_pin(root, state['wave'])
    except (ValueError, OSError):
        return {**{k: v for k, v in result.items() if k not in ('wave', 'preview_sha256')},
                'status': 'review_required', 'reason': 'source_tracker_or_review_changed'}
    if state['status'] == 'offered':
        result['choices'] = CHOICES
    return result


def pilot_plan(root, project, *, passed=False, requested=False):
    """Advise a single Sigma pilot without creating a tracker, listing assets or approving work."""
    route = project.get('migration_route') or {}
    if (route.get('pilot_review') != 'sigma-tabs-v1' or route.get('destination_policy') != 'sigma-preserve-v2'
            or route.get('source_platform') != 'sigma' or route.get('treatment') != 'preserve'
            or route.get('method') != 'accelerator' or len(route.get('source_ids', [])) != 1
            or not eligible(root, project) or os.path.lexists(root / P.routing_helper('migration_route').SUCCESSOR)):
        return None
    saved = status(root, project)
    if saved:
        step = saved['status']
    elif passed is True or requested is True:
        step = 'offer_batch'
    else:
        step = 'pilot_only'
    guidance = {
        'pilot_only': 'Start with this report. You can plan a larger migration later.',
        'offer_batch': 'Would you like to plan more reports? Choose a folder to list, use an existing tracker or stop here.',
        'continued': 'Continue with the selected report without a tracker.',
        'offered': 'Create a tracker, use your own or continue without one.',
        'selected': 'Review your tracker and preview the rows marked Migrate.',
        'preview': 'Confirm the proposed Migrate rows before starting a batch.',
        'review_required': 'The saved inputs changed. Review the updated selection and confirm it again.',
        'confirmed': 'Resume the confirmed Migrate rows within the agreed scope.',
    }
    return {'status': step, 'offer_batch': step == 'offer_batch', 'next_step': guidance[step],
            'authorizes_read': False, 'authorizes_write': False, 'starts_work': False}


def apply(root, request):
    root, project = P.load_project(root)
    action = request.get('action') if isinstance(request, dict) else None
    if action == 'status':
        fields(request, ('action',))
        return status(root, project) or {'status': 'not_offered'}
    P.need(eligible(root, project), 'migration_workbook_requires_full_migration')
    with P.local_file_lock(P.no_links(root / LOCK), wait=True, single_link=True):
        state = read_state(root, project)
        previous = state
        if action == 'observe':
            fields(request, ('action', 'access', 'source', 'reference'), ('instance', 'scope', 'captured_at'))
            inventory, source = listing(root, request)
            retained = immutable(root, 'inventory', inventory)
            if state and state['source'] == source and state['inventory'] == retained:
                return status(root, project)
            if state:
                old_inventory = P.read_json(P.relative_file(root, state['inventory']['path']))[0]
                P.need((old_inventory['platform'], old_inventory['instance']) == (inventory['platform'], inventory['instance']),
                       'migration_workbook_different_source_instance')
            state = {'schema': 'oaa-migration-workbook.v1', 'project_id': project['id'],
                     'status': 'offered', 'source': source, 'inventory': retained}
            if previous and previous['status'] == 'continued':
                state['status'] = 'continued'
            elif previous and previous.get('tracker'):
                state.update(status='selected', tracker=previous['tracker'], config=previous.get('config'))
        else:
            P.need(state is not None, 'migration_workbook_source_listing_required')
            if action == 'continue':
                fields(request, ('action',), ('handoff',))
                if 'handoff' in request:
                    item = P.read_json(P.relative_file(root, request['handoff']))[0]
                    entry = item.get('migration_workbook', item)
                    check_pin(root, state['source']['capture'])
                    check_pin(root, state['inventory'])
                    inventory = P.read_json(P.relative_file(root, state['inventory']['path']))[0]
                    keys = ('platform', 'instance', 'scope', 'captured_at', 'coverage')
                    P.need(entry.get('choice') == 'continue' and entry.get('status') == 'continued'
                           and entry.get('source') == {key: inventory[key] for key in keys}
                           and entry.get('inventory', {}).get('sha256') == state['source']['capture']['sha256'],
                           'migration_workbook_handoff_skip_mismatch')
                state = {k: state[k] for k in ('schema', 'project_id', 'source', 'inventory')}
                state['status'] = 'continued'
            else:
                check_pin(root, state['source']['capture'])
                check_pin(root, state['inventory'])
                inventory = P.read_json(P.relative_file(root, state['inventory']['path']))[0]
                if action in ('create', 'use_existing'):
                    fields(request, ('action', 'tracker'), ('config',) if action == 'use_existing' else ('previous',))
                    tracker = request['tracker']
                    if action == 'create':
                        P.need(re.fullmatch(r'(inputs|deliverables)/[A-Za-z0-9][A-Za-z0-9._-]*\.xlsx', tracker), 'migration_workbook_new_xlsx_required')
                        output = P.no_links(root / tracker)
                        if not (state.get('tracker') == tracker and state.get('created_inventory') == state['inventory']):
                            prior = P.relative_file(root, request['previous']) if 'previous' in request else None
                            register.create_workbook(inventory, output, previous=prior)
                        else:
                            P.relative_file(root, tracker)
                    else:
                        P.relative_file(root, tracker)
                    config = request.get('config')
                    if action == 'use_existing':
                        mapping = P.read_json(P.relative_file(root, config))[0] if config else None
                        prior = next((p['sha256'] for p in state.get('review_inputs', []) if p['path'] == tracker), None)
                        review = register.preview(inventory, P.relative_file(root, tracker), mapping,
                                                  guided=True, reviewed_sha256=prior)
                        if review.get('next_action') in ('review_encoding', 'select_export'):
                            return review
                    if (state.get('tracker'), state.get('config')) == (tracker, config) and state['status'] != 'continued':
                        return status(root, project)
                    state = {k: state[k] for k in ('schema', 'project_id', 'source', 'inventory')}
                    state.update(status='selected', tracker=tracker, config=config)
                    if action == 'create':
                        state['created_inventory'] = state['inventory']
                elif action in ('preview', 'confirm'):
                    fields(request, ('action',) if action == 'preview' else ('action', 'digest', 'confirmation_ref'),
                           ('handoff',) if action == 'confirm' else ())
                    P.need(state.get('tracker'), 'migration_workbook_select_tracker_first')
                    tracker = P.relative_file(root, state['tracker'])
                    inputs = [pin(root, state['tracker'])]
                    config = None
                    if state.get('config'):
                        config, raw_config = P.read_json(P.relative_file(root, state['config']))
                        inputs.append({'path': state['config'], 'sha256': P.digest(raw_config)})
                    if action == 'preview':
                        prior = next((p['sha256'] for p in state.get('review_inputs', []) if p['path'] == state['tracker']), None)
                        result = register.preview(inventory, tracker, config, guided=True, reviewed_sha256=prior)
                        if result.get('next_action') in ('review_encoding', 'select_export'):
                            return result
                        if state.get('status') == 'confirmed' and state['preview_sha256'] == result['preview_sha256'] and state['review_inputs'] == inputs:
                            return result
                        state.pop('wave', None)
                        state['status'] = 'preview'
                    else:
                        P.need(state['status'] in ('preview', 'confirmed') and state.get('preview_sha256') == request['digest']
                               and state.get('review_inputs') == inputs, 'migration_workbook_preview_changed_review_again')
                        result = register.confirm(inventory, tracker, config, request['digest'], request['confirmation_ref'])
                        if 'handoff' in request:
                            received = P.read_json(P.relative_file(root, request['handoff']))[0]
                            P.need(P.canonical(received) == P.canonical(result), 'migration_workbook_handoff_confirmation_mismatch')
                        state.update(status='confirmed', wave=immutable(root, 'wave', result))
                    P.need(result['tracker_sha256'] == inputs[0]['sha256'], 'migration_workbook_tracker_changed')
                    check_pin(root, state['source']['capture'])
                    for record in inputs:
                        check_pin(root, record)
                    state.update(preview_sha256=result['preview_sha256'], review_inputs=inputs)
                else:
                    raise ValueError('migration_workbook_unknown_action')
        P.write_json(root / STATE, state, replace=previous is not None)
        if action in ('preview', 'confirm'):
            return {**result, **({'wave': state['wave']} if action == 'confirm' else {})}
        return status(root, project)


def connected_listing(root, evidence, request):
    """Called only by the authorized source host after it has validated its returned capture."""
    root, project = P.load_project(root)
    if project['mode'] != 'migration' or not eligible(root, project):
        return {}
    if request.get('evidence_mode') == 'live_tenant' and request.get('operation') == 'inventory':
        access = 'read_only_listing'
    elif request.get('schema_version') == 'looker-visual-capture-request.v1' and request.get('evidence_mode') in ('live_tenant', 'manual_transfer'):
        access = 'approved_export' if request['evidence_mode'] == 'manual_transfer' else 'read_only_listing'
    else:
        return {}
    current = status(root, project)
    if current:
        return {'migration_workbook': current}
    pilot = pilot_plan(root, project)
    if pilot is not None:
        return {'pilot_plan': pilot}
    try:
        check_pin(root, evidence)
        return {'migration_workbook': apply(root, {'action': 'observe', 'access': access,
                'source': evidence['path'], 'reference': request['authorization_ref']})}
    except (OSError, ValueError, KeyError, TypeError):
        # Source captures remain usable while an incomplete listing awaits explicit observation.
        return {'migration_workbook_observation': 'no_qualified_asset_listing'}
