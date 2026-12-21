"""Read-only Looker dashboard workbook inventory. No write adapter or release authority."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import re

_spec = importlib.util.spec_from_file_location('governance_rebuild', Path(__file__).with_name('dashboard_rebuild.py'))
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)
P, C, L = R.P, R.CHARTS, R.sibling('looker_row_limits')
digest, need = C.digest, P.need
VERSION = 'looker-workbook-pilot.v1'
DISPLAY = {'label', 'view_label', 'description', 'markdown', 'format', 'value_format', 'format_config'}
ACCESS = {'access_filters', 'always_where_filters', 'access_grants', 'required_access_grants',
          'access_filter', 'always_where_sql', 'sql_always_where', 'access_boost', 'mask', 'masks'}
JOINS = {'joins', 'relationships', 'join', 'relationship', 'on_sql'}
FIELDS = {'dimensions', 'measures', 'filters'}
TIERS = ('must_promote', 'should_promote', 'local', 'unresolved')
WARNING_TYPES = ('TOPIC_CHANGES', 'FORBIDDEN_OPERATOR', 'UNPARSEABLE_CAST', 'OTHER')
INSPECTION_HOLDS = {'unavailable': 'verify_workbook_access', 'warnings': 'review_workbook_warnings'}
QUESTION = 'Will anyone using these dashboards have Viewer or Restricted Querier access?'
CONFLICT_QUESTION = 'Audience settings disagree. Confirm the intended audience and reconcile the saved route and captures.'
HANDOFF_MAX_BYTES = 8 * 1024 * 1024


def hashed(v):
    return isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v) is not None


def audience(value):
    roles = value if isinstance(value, list) else [value]
    names = {str(x).strip().casefold().replace(' ', '_').replace('-', '_') for x in roles}
    if names & {'viewer', 'restricted_querier', 'viewer_facing', 'mixed'}:
        return 'viewer'
    if names and names <= {'querier', 'querier_only'}:
        return 'querier'
    return 'unknown'


def _effective_audience(saved, spec, asset):
    """More specific choices may tighten a default but never remove Viewer protections."""
    group = asset.get('audience_group', 'default')
    choices = spec.get('audiences', {})
    roles = [audience(value) for value in saved if value is not None]
    conflict = 'viewer' in roles and 'querier' in roles
    role = 'viewer' if 'viewer' in roles else 'querier' if 'querier' in roles else 'unknown'
    for source, key in ((spec, 'audience'), (choices, group), (asset, 'audience')):
        if key not in source:
            continue
        selected = audience(source[key])
        if role == 'viewer' and selected != 'viewer':
            conflict = True
        else:
            role = selected
    return role, conflict


def _merge(base, local):
    if type(base) is dict and type(local) is dict:
        return {**base, **{k: _merge(base.get(k), v) for k, v in local.items()}}
    return local


def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k.casefold()
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def _uses(obj, field):
    if isinstance(obj, dict):
        return any(_uses(k, field) or _uses(v, field) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_uses(v, field) for v in obj)
    return isinstance(obj, str) and (obj == field or obj.startswith(field + '[') or '${' + field + '}' in obj)


def _references(obj):
    """Include filter keys, control targets, sorts and calculated dependencies, even when hidden."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _references(k)
            yield from _references(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _references(v)
    elif isinstance(obj, str):
        yield from re.findall(r'\b([A-Za-z][A-Za-z0-9_]*)\.[A-Za-z][A-Za-z0-9_]*', obj)


def _file(path):
    return re.sub(r'\.ya?ml$', '', path.rsplit('/', 1)[-1])


def _view(path):
    return re.sub(r'(\.query)?\.view$', '', _file(path))


def _tier(kind, delta, previous, edits):
    keys = set(_keys(delta))
    if keys & ACCESS:
        return 'must_promote', 'access_policy'
    if keys & JOINS or 'query' in keys:
        return 'must_promote', 'join_or_query'
    if previous is not None:
        return ('local', 'tile_format') if edits <= DISPLAY else ('must_promote', 'shared_override')
    if kind == 'measures' or re.search(r'\b(case|iff|if)\b', str(delta.get('sql', '')), re.I):
        return 'should_promote', 'business_logic'
    if ((kind == 'filters' or delta.get('filter_only') is True)
            and delta.keys() <= DISPLAY | {'type', 'hidden', 'filter_only', 'suggestion_list',
                                           'default_filter', 'filter_single_select_only'}):
        return 'local', 'filter_only'
    if (delta.keys() <= DISPLAY | {'sql', 'type', 'hidden', 'order_by_field', 'sort'}
            and ('sql' not in delta or re.fullmatch(r'(?i)(?:\$\{TABLE\}\.)?[A-Z_][A-Z0-9_]*', delta['sql']))):
        return 'local', 'single_document'
    return 'unresolved', 'review_field_dependencies'


def _fields(path, view, local, base, topic, contexts):
    for kind, items in local.items():
        if kind not in FIELDS or type(items) is not dict:
            yield _structure(path, kind, items, base, view)
            continue
        for name, delta in items.items():
            key = view + '.' + name
            previous = base.get(kind, {}).get(name)
            context = contexts.get(key, {})
            if topic and (context.get('topic_path') != path or context.get('join_scope') != 'topic'):
                context = {}
            if not topic and context.get('view_path') != path:
                context = {}
            row = {'path': path, 'field': key, 'view': view, 'kind': kind, 'name': name,
                   'context': context, 'previous_sha256': digest(previous)}
            if any(name in base.get(other, {}) or name in local.get(other, {}) for other in FIELDS - {kind}):
                yield dict(row, tier='unresolved', reason='field_kind_collision')
                continue
            if type(delta) is not dict or not name or not view:
                yield dict(row, tier='unresolved', reason='opaque_or_removed_field')
                continue
            effective = _merge(previous or {}, delta)
            edits = {k for k in delta if not isinstance(previous, dict) or
                     k not in previous or digest(effective[k]) != digest(previous[k])}
            if not edits and previous is not None:
                continue
            tier, reason = _tier(kind, delta, previous, edits)
            yield dict(row, tier=tier, reason=reason, definition=effective,
                       display={k: delta[k] for k in sorted(edits & DISPLAY)})


def _structure(path, key, value, base, view=None):
    nested = set(_keys({key: value}))
    if nested & ACCESS:
        tier, reason = 'must_promote', 'access_policy'
    elif nested & JOINS:
        tier, reason = 'must_promote', 'relationship'
    elif key in base and key in DISPLAY:
        tier, reason = 'local', 'tile_format'
    elif key in base:
        tier, reason = 'must_promote', 'structural_override'
    else:
        tier, reason = 'unresolved', 'unclassified_edit'
    return {'path': path, 'view': view, 'key': key, 'tier': tier, 'reason': reason,
            'before_sha256': digest(base.get(key)), 'after_sha256': digest(value)}


def classify(authored, shared, contexts, view_names=None):
    """Walk authored Omni file deltas, never the entire inherited model."""
    view_names = view_names or {}
    by_view = defaultdict(list)
    for path in shared:
        if _file(path).endswith('.view'):
            by_view[view_names.get(path, _view(path))].append(path)
    for path, local in sorted(authored.items()):
        file, base = _file(path), shared.get(path, {})
        if path in shared and digest(local) == digest(base):
            continue
        if file == 'relationships':
            if local != [] or path in shared:
                yield _structure(path, 'relationships', local, {})
            continue
        need(type(local) is dict and type(base) is dict, 'invalid_authored_layer')
        changes = {k: v for k, v in local.items()
                   if k not in base or digest(_merge(base[k], v)) != digest(base[k])}
        if not changes:
            continue
        if 'query' in changes or 'sql' in changes or file.endswith('.query.view') and path not in shared:
            yield {'path': path, 'tier': 'must_promote', 'reason': 'helper_query',
                   'before_sha256': digest(base), 'definition': _merge(base, changes)}
        elif file.endswith('.view'):
            yield from _fields(path, view_names.get(path, _view(path)), changes, base, False, contexts)
        elif file.endswith('.topic'):
            for key, val in changes.items():
                if key != 'views' or type(val) is not dict:
                    yield _structure(path, key, val, base)
                    continue
                for view, fields in val.items():
                    paths = by_view[view]
                    need(len(paths) == 1, 'ambiguous_topic_view')
                    inherited = _merge(shared[paths[0]], base.get('views', {}).get(view, {}))
                    yield from _fields(path, view, fields, inherited, True, contexts)
        else:
            for key, val in changes.items():
                yield _structure(path, key, val, base)


def _page_index(tenant, folder, page):
    cursor, seen, records = None, set(), {}
    while cursor not in seen and len(seen) < 1000:
        seen.add(cursor)
        listing = page(tenant, folder, cursor)
        info = listing['pageInfo']
        need(type(listing['records']) is list and len(listing['records']) <= 1000, 'invalid_page')
        for item in listing['records']:
            doc = item['document_id']
            need(R.identifier(doc) and doc not in records and item['origin'] == tenant and
                 item['folder_id'] == folder and R.identifier(item['revision']), 'invalid_listing')
            records[doc] = item
        if info['hasNextPage'] is False:
            need(not info.get('nextCursor'), 'contradictory_cursor')
            return records
        cursor = info['nextCursor']
        need(info['hasNextPage'] is True and R.identifier(cursor), 'invalid_cursor')
    raise ValueError('incomplete_pagination')

def _measure(query, observations, scope, helper):
    if observations is not None and observations.get('scope_sha256') != scope:
        observations = None
    result = (L.plan_helper if helper else L.plan_tile)(query, observations)
    if helper and type(query.get('limit')) is int and query['limit'] < L.HELPER_MINIMUM:
        result['capped'] = True
    result.update(query_sha256=digest(query), scope_sha256=scope,
                  evidence_sha256=digest(observations) if observations else None)
    return result


def _access_inspection(observation, scope):
    """Summarize observed Omni warnings independently of inferred model edits."""
    counts = dict.fromkeys(WARNING_TYPES, 0)
    result = {'status': 'unavailable', 'scope_sha256': scope, 'counts': counts, 'warnings_sha256': None}
    if (not isinstance(observation, dict) or observation.get('scope_sha256') != scope
            or observation.get('complete') is not True or type(observation.get('warnings')) is not list):
        return result
    warnings = observation['warnings']
    for warning in warnings:
        # Preserve an unknown warning as a hold without copying SQL or user data to the summary.
        code = warning.get('code') if isinstance(warning, dict) else warning
        message = warning.get('message') if isinstance(warning, dict) else warning
        if code not in WARNING_TYPES:
            text = message if isinstance(message, str) else ''
            code = ('UNPARSEABLE_CAST' if re.search(r'\bcast\b', text, re.I) and re.search(
                r'\b(?:unparseable|cannot parse|could not parse|unable to parse|parse error)\b', text, re.I)
                else 'OTHER')
        counts[code] += 1
    return dict(result, status='warnings' if warnings else 'clean', warnings_sha256=digest(warnings))


def _document(asset, meta, doc, shared, baseline_hash, model_id, prior):
    target, source = asset['target'], asset['source']
    state, layer = doc['state'], doc['layer']
    expected = dict(target, revision=meta['revision'])
    need(doc['phase'] == 'published' and all(doc['target'].get(k) == v for k, v in expected.items())
         and all(meta.get(k, v) == v for k, v in expected.items())
         and all(d.get('source', source) == source for d in (doc, meta)), 'document_binding_changed')
    need(state['identifier'] == target['document_id'] and state['modelId'] == model_id
         and layer['model_id'] == model_id and R.identifier(layer['id']) and layer['id'] != model_id
         and layer['id'] == state['workbookModelId'] and R.identifier(layer['revision'])
         and layer['baseline_sha256'] == baseline_hash and layer['complete'] is True
         and type(layer['authored']) is dict, 'workbook_binding_changed')
    need(hashed(asset['capture_sha256']) and R.identifier(asset['source_revision']), 'source_pin_required')
    need(all(d.get(k, asset[k]) == asset[k] for d in (doc, meta)
             for k in ('capture_sha256', 'source_revision')), 'source_revision_changed')
    need(type(doc['drafts']) is list and all(R.identifier(d['draft_id']) and
         (d['branch_id'] is None or R.identifier(d['branch_id'])) for d in doc['drafts']), 'draft_inventory')
    pins = {'source': source, 'source_revision': asset['source_revision'], 'capture_sha256': asset['capture_sha256'],
            'target': expected, 'document_sha256': digest(state), 'workbook_model_id': layer['id'],
            'workbook_revision': layer['revision'], 'workbook_sha256': digest(layer['authored']),
            'baseline_sha256': baseline_hash, 'access_sha256': doc['access_sha256']}
    need(hashed(pins['access_sha256']), 'access_scope_required')
    scope = digest(pins)
    names = doc.get('view_names', {})
    edits = list(classify(layer['authored'], shared, doc.get('contexts', {}), names))
    tiles = state['queryPresentations']['data']
    raw_controls = state.get('controls', {})
    controls = raw_controls.get('data', raw_controls)
    need(isinstance(tiles, dict) and tiles and isinstance(controls, dict), 'tile_inventory')
    observations = doc.get('observations', {})
    tile_checks, helpers = {}, {}
    for key, tile in tiles.items():
        query = tile.get('query')
        if query is None and tile.get('type') in ('text', 'markdown'):
            continue
        tile_checks[key] = _measure(query or {}, observations.get('tiles', {}).get(key), scope, False)
        tile_checks[key]['tile_sha256'] = digest(tile)
    paths = {e['path'] for e in edits if e['reason'] == 'helper_query'}
    need(type(doc['helper_paths']) is list and doc['dependencies_complete'] is True, 'dependency_inventory')
    paths.update(doc['helper_paths'])
    # A direct reference to a shared query view must not disappear with a missing annotation.
    topics = {t.get('topicName') or (t.get('query') or {}).get('topic') for t in tiles.values()} - {None}
    prefixes = set(_references([controls, layer['authored'], [v['query'] for v in tile_checks.values()]]))
    for path, definition in shared.items():
        if _file(path).endswith('.topic') and _file(path)[:-6] in topics:
            prefixes.add(definition.get('base_view', ''))
            prefixes.update(_keys(definition.get('joins', {})))
            prefixes.update(_references(definition))
    for path in shared:
        if not _file(path).endswith('.query.view'):
            continue
        # A suffix match adds candidates for inspection only, never a model binding.
        if any(v == names.get(path, _view(path)) or
               (path not in names and v.casefold().endswith('__' + _view(path).casefold()))
               for v in prefixes):
            paths.add(path)
    for path in sorted(paths):
        need(path in shared or path in layer['authored'], 'missing_helper')
        helper = _merge(shared.get(path, {}), layer['authored'].get(path, {}))
        helpers[path] = _measure(helper.get('query', {}), observations.get('helpers', {}).get(path), scope, True)
    for edit in edits:
        key = edit.get('field')
        edit['tiles'] = sorted(k for k, v in tiles.items() if not key or _uses(v, key))
        edit['controls'] = sorted(k for k, v in controls.items() if not key or _uses(v, key))
        edit['id'] = digest([scope, edit['path'], edit.get('kind'), key, edit.get('key')])
        edit['depends_on'] = sorted(e['field'] for e in edits if e.get('field') and e is not edit
                                    and _uses(edit.get('definition'), e['field']))
    need(R.identifier(asset.get('audience_group', 'default')), 'missing_audience_group')
    return {**pins, 'scope_sha256': scope, 'drafts': doc['drafts'], 'edits': edits, 'helpers': helpers,
            'access_inspection': _access_inspection(doc.get('access_inspection'), scope),
            'tiles': tile_checks, 'controls_sha256': digest(raw_controls),
            'topics': sorted(topics),
            'audience': audience(asset['audience']), 'audience_group': asset.get('audience_group', 'default'),
            'ownership_review': C.drift(state, prior, preserve_markdown=True) if prior and prior.get('tiles')
                                else {'protected': {k: 'unverified' for k in tiles}, 'deleted': []}}


def _reuse(edit):
    if edit.get('field') and 'definition' in edit:
        logic = {k: v for k, v in edit['definition'].items() if k not in DISPLAY}
        # This is a review signal only. DMA checks grain, access and join scope before reuse.
        return digest([edit['view'], edit['kind'], logic or edit['name']])


def _finish(doc, seen, exceptions, verify_exception):
    for edit in doc['edits']:
        if edit['reason'] == 'single_document' and len(seen[_reuse(edit)]) > 1:
            edit.update(tier='should_promote', reason='reused_definition')
        if edit['reason'] == 'tile_format':
            destination = 'tile_format'
        elif edit['tier'] == 'unresolved':
            destination = 'manual_review'
        elif edit['tier'] == 'local' and doc['audience'] == 'querier':
            destination = 'workbook'
        elif (edit['tier'] == 'should_promote' and doc['audience'] == 'querier'
              and _exception(doc, edit, exceptions.get(edit['id']), verify_exception)):
            destination = 'workbook_exception'
            edit['decision'] = exceptions[edit['id']]
        elif edit['reason'] == 'shared_override':
            destination = 'isolated_copy'
        else:
            destination = 'model_review'
        edit['destination'] = destination
    counts = Counter(e['tier'] for e in doc['edits'])
    doc['counts'] = {k: counts[k] for k in TIERS}
    doc['verdicts'] = {'viewer': 'block' if doc['edits'] else 'pass',
                       'querier': 'block' if counts['must_promote'] or counts['unresolved']
                       else 'warn' if counts['should_promote'] else 'pass'}
    doc['workbook_verdict'] = doc['verdicts'].get(doc['audience'], 'hold')
    if doc.get('audience_conflict') and doc['workbook_verdict'] == 'pass':
        doc['workbook_verdict'] = 'hold'
    doc['capped_helpers'] = sorted(k for k, v in doc['helpers'].items() if v['capped'] is True)
    doc['pending_proofs'] = [kind + ':' + k for kind in ('helpers', 'tiles')
                             for k, check in doc[kind].items() if check['status'] != 'verified']


def _exception(doc, edit, decision, verify):
    if not callable(verify) or not isinstance(decision, dict):
        return False
    try:
        expires = datetime.fromisoformat(decision['expires'].replace('Z', '+00:00'))
        return (decision['scope_sha256'] == doc['scope_sha256'] and decision['edit_id'] == edit['id']
                and decision['document_id'] == doc['target']['document_id']
                and decision['action'] == 'retain_local' and expires > datetime.now(timezone.utc)
                and all(R.identifier(decision[k]) for k in ('approver', 'reason', 'reference'))
                and verify(dict(decision)) is True)
    except _ERRORS:
        return False


_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, IndexError)


def audit(project, spec, page, read, records, *, yaml_parser=None, verify_exception=None, saved_audience=None):
    """Use the rebuild reader callbacks and a separate, approved denominator and shared model snapshot."""
    if not _in_scope(project):
        return {'status': 'out_of_scope', 'authorization_granted': False}
    need(spec['schema_version'] == VERSION and project['id'] == spec['project_id'], 'wrong_project')
    baseline = spec['baseline']
    tenant, model = R.origin(baseline['instance_url']), baseline['model_id']
    need(set(baseline) == {'instance_url', 'model_id', 'branch_id', 'revision', 'authored', 'resolved', 'schema'}
         and R.identifier(model) and baseline['branch_id'] is None and baseline['revision'] is not None
         and baseline['resolved'] and baseline['authored'].keys() <= baseline['resolved'].keys(), 'main_required')
    def parse(raw):
        try:
            return json.loads(raw, object_pairs_hook=P.reject_duplicate)
        except json.JSONDecodeError:
            need(yaml_parser is not None, 'approved_parser_required')
            return yaml_parser(raw)
    shared = {p: parse(raw) for p, raw in baseline['resolved'].items()}
    base_hash = digest(baseline)
    roster = R.asset_roster({'schema_version': 'dashboard-rebuild-portfolio.v1', 'assets': spec['assets']})
    need(all(a['source']['platform'] == 'looker' and a['target']['origin'] == tenant
             for a in roster.values()), 'looker_lineage_required')
    route = project.get('migration_route')
    saved = (saved_audience, project.get('audience'), (route or {}).get('audience'))
    need(isinstance(spec.get('audiences', {}), dict), 'invalid_audience_groups')
    if route:
        need(route['target']['tenant'] == tenant and route['target']['model'] == model
             and route['destination'] in ('both', 'dashboard')
             and all(a['source_revision'] == route['revision']
                     and a['source'].get(route['source_kind'].casefold() + '_id') in route['source_ids']
                     for a in roster.values()), 'saved_migration_scope_changed')
    known = {a['target']['document_id']: (k, a) for k, a in roster.items()}
    folders = {a['target']['folder_id'] for a in roster.values()}
    bound = {(r['target']['origin'], r['target']['document_id']): k for k, r in records.items()}
    gaps, docs = [], []
    for k, record in records.items():
        if (record['target']['origin'] == tenant and record['target']['folder_id'] in folders
                and record['source']['platform'] == 'looker' and k not in roster):
            gaps.append({'document_id': record['target']['document_id'], 'reason': 'unreconciled_register'})
    for folder in sorted(folders):
        expected = {k for k, (_, a) in known.items() if a['target']['folder_id'] == folder}
        scanned = {}
        try:
            listing = _page_index(tenant, folder, page)
            for key in sorted(set(listing) - expected):
                gaps.append({'document_id': key, 'reason': 'verify_lineage'})
            for key in sorted(expected):
                token, asset = known[key]
                if key not in listing:
                    gaps.append({'document_id': key, 'reason': 'missing_document'})
                    continue
                prior = records.get(token)
                try:
                    need(bound.get((tenant, key), token) == token, 'conflicting_registered_source')
                    need(not prior or (prior['source'] == asset['source'] and prior['target'] == asset['target']
                         and prior['capture_sha256'] == asset['capture_sha256']), 'register_mismatch')
                    role, conflict = _effective_audience(saved, spec, asset)
                    scanned[key] = _document(dict(asset, audience=role), listing[key], read(tenant, folder, key),
                                             shared, base_hash, model, prior)
                    if conflict:
                        scanned[key]['audience_conflict'] = True
                except _ERRORS as exc:
                    code = str(exc) if type(exc) is ValueError and str(exc) in {
                        'register_mismatch', 'source_revision_changed', 'conflicting_registered_source',
                        'workbook_binding_changed', 'document_binding_changed', 'source_pin_required',
                        'draft_inventory', 'access_scope_required', 'dependency_inventory', 'missing_helper',
                        'invalid_authored_layer', 'ambiguous_topic_view'} else 'private_capture_unavailable'
                    gaps.append({'document_id': key, 'reason': 'unverified_document',
                                 'detail': code, 'error_type': type(exc).__name__})
            # Detect folder moves, changed revisions and missing pages during connected reads.
            refreshed = _page_index(tenant, folder, page)
            stale = {k for k in listing.keys() | refreshed.keys()
                     if digest(listing.get(k)) != digest(refreshed.get(k))}
            gaps.extend({'document_id': k, 'reason': 'listing_changed'} for k in sorted(stale))
            docs.extend(v for k, v in scanned.items() if k not in stale)
        except _ERRORS:
            gaps.append({'folder_id': folder, 'reason': 'incomplete_listing', 'documents': sorted(expected)})
    seen, questions, conflicts = defaultdict(set), defaultdict(list), set()
    for doc in docs:
        for edit in doc['edits']:
            seen[_reuse(edit)].add(doc['target']['document_id'])
    for doc in docs:
        _finish(doc, seen, spec.get('exceptions', {}), verify_exception)
        if doc.get('audience_conflict'):
            conflicts.add(doc['audience_group'])
        if doc['audience'] == 'unknown' or doc.get('audience_conflict'):
            questions[doc['audience_group']].append(doc['target']['document_id'])
    report = {'schema_version': VERSION, 'project_id': project['id'], 'mode': 'migration',
              'platform': 'looker', 'surface': 'dashboard', 'target': {'instance_url': tenant, 'model_id': model},
              'baseline_sha256': base_hash, 'shared_revision': baseline['revision'],
              'roster_sha256': digest(spec['assets']), 'expected_documents': len(roster),
              'documents': docs, 'gaps': gaps, 'status': 'incomplete' if gaps else 'complete',
              'questions': [{'group': g, 'documents': ids, 'question': CONFLICT_QUESTION if g in conflicts else QUESTION}
                            for g, ids in questions.items()],
              'pilot_only': True, 'authorization_granted': False}
    return dict(report, audit_sha256=digest(report))

def _in_scope(project):
    route = project.get('migration_route') or {}
    return (C.looker_migration(project, {'platform': 'looker'})
            and route.get('source_platform', 'looker').casefold() == 'looker')


def audit_captures(root, spec, *, yaml_parser=None, _reviewed_source=None):
    """Replay private, hash-pinned reads. Capture files stay outside the source checkout."""
    root, project = P.load_project(root)
    if not _in_scope(project):
        return {'status': 'out_of_scope', 'authorization_granted': False}
    records = R.registry(root)
    saved_audience = None
    if project.get('migration_route'):
        source, _ = P.read_json(P.relative_file(root, 'inputs/route-source.json'))
        saved_audience = source.get('audience')
    pages, documents = {}, {}
    for kind, index, key in (('pages', pages, 'cursor'), ('documents', documents, 'document_id')):
        for row in spec[kind]:
            identity = (row['folder_id'], row[key])
            need(identity not in index, 'duplicate_capture')
            index[identity] = row['pin']
    for asset in spec['assets']:
        need(asset['source']['platform'] == 'looker', 'looker_lineage_required')
        key = R.identity(asset)
        prior = records.get(key)
        # Only the frozen publication can requalify a refreshed Looker capture. Check the new
        # pin independently and retain the old ownership evidence. Never rewrite the registry.
        requalifying = (prior is not None and prior.get('capture_sha256') != asset['capture_sha256']
                        and _reviewed_source == (asset['source'], asset['capture_sha256']))
        if prior is None or requalifying:
            R.source_matches(root, asset)
            need(asset['capture']['sha256'] == asset['capture_sha256'], 'capture_pin_changed')
            if requalifying:
                records[key] = dict(prior, capture_sha256=asset['capture_sha256'])
    pin = spec['baseline']
    need(isinstance(pin, dict) and set(pin) == {'path', 'sha256'}, 'private_dashboard_pin_required')
    baseline, raw = _handoff_input(root, pin['path'], 'Pinned baseline')
    need(P.digest(raw) == pin['sha256'], 'dashboard_evidence_changed')
    return audit(project, dict(spec, baseline=baseline),
                 lambda t, f, c: R.pinned_doc(root, pages[f, c]),
                 lambda t, f, d: R.pinned_doc(root, documents[f, d]), records, yaml_parser=yaml_parser,
                 saved_audience=saved_audience)


def recheck_publication(root, host, before, published, *, source=None, capture_sha256=None,
                        capture_pin=None, yaml_parser=None, report_output=None):
    """Re-audit the revision just published. Never clear, publish, retry or grant release authority.

    A connected reader returns private pins from observe_published(target) and
    capture_workbook(binding). Offline recording replays a separate pinned capture set.
    """
    result = {'status': 'held', 'reason': 'workbook_recapture_required', 'authorization_granted': False}
    try:
        root, project = P.load_project(root)
        if not _in_scope(project) or not C.looker_migration(project, source):
            return dict(result, reason='looker_migration_required')
        target = {k: before['target'][k] for k in R.TARGET}
        revision = published['target']['revision']
        expected = dict(target, revision=revision)
        state = published['state']
        if (before['phase'] != 'published' or published['phase'] != 'published'
                or not all(R.identifier(v) for v in (*expected.values(), before['target']['revision']))
                or revision == before['target']['revision'] or published['target'] != expected
                or state['identifier'] != target['document_id'] or not R.identifier(state['modelId'])
                or state['modelId'] != before['state']['modelId']
                or not R.identifier(state['workbookModelId'])):
            return dict(result, reason='published_binding_changed')
        state_hash = digest(state)
        binding = {'target': expected, 'model_id': state['modelId'], 'workbook_model_id': state['workbookModelId'],
                   'document_sha256': state_hash}

        def current():
            live, sha = R.published_state(root, host.observe_published(dict(target)))
            return live['target'] == expected and sha == state_hash

        if host is not None:
            if not current():
                return dict(result, reason='published_binding_changed')
            capture_pin = host.capture_workbook(dict(binding, target=dict(expected)))
        spec = R.pinned_doc(root, capture_pin)
        # The layer itself must belong to this revision, even when Omni reused the workbook ID.
        entry = next((row for row in spec['documents'] if row['document_id'] == target['document_id']
                      and row['folder_id'] == target['folder_id']), None)
        if not entry:
            return dict(result, reason='published_workbook_missing')
        layer = R.pinned_doc(root, entry['pin'])['layer']
        if layer.get('document_revision') != revision or layer.get('document_id') != target['document_id']:
            return dict(result, reason='stale_workbook_capture')
        report = audit_captures(root, spec, yaml_parser=yaml_parser, _reviewed_source=(source, capture_sha256))
        doc = next((d for d in report['documents'] if d['target'] == expected), None)
        if (not doc or doc['document_sha256'] != state_hash
                or doc['workbook_model_id'] != binding['workbook_model_id']
                or (source is not None and doc['source'] != source)
                or (capture_sha256 is not None and doc['capture_sha256'] != capture_sha256)
                or (host is not None and not current())):
            return dict(result, reason='published_binding_changed')
        # DMA consumes the ordinary private audit, including every affected field and consumer.
        # Keep the public result free of native warning text, field names and authored definitions.
        edits = [e['id'] for e in doc['edits'] if e['destination'] in ('model_review', 'isolated_copy', 'manual_review')]
        result.update(capture_set_sha256=capture_pin['sha256'], audit_sha256=report['audit_sha256'],
                      dma_review=bool(edits), dma_review_edits=edits,
                      **{k: doc[k] for k in ('scope_sha256', 'workbook_model_id', 'workbook_revision',
                                             'workbook_verdict', 'access_inspection', 'counts')})
        if report_output is not None:
            try:
                _write_report(root, report_output, report)
            except _ERRORS:
                return dict(result, reason='private_workbook_report_not_saved')
            result['workbook_report_saved'] = True
        if report['gaps']:
            return dict(result, reason='incomplete_workbook_inventory')
        if doc['workbook_verdict'] != 'pass':
            return dict(result, reason='workbook_policy_review')
        hold = INSPECTION_HOLDS.get(doc['access_inspection']['status'])
        if hold:
            return dict(result, reason=hold)
        return dict(result, status='verified', reason='workbook_rechecked')
    except _ERRORS:
        return result


def review_proposal(audit, review):
    """Reconcile DMA's read-only plan against a fresh audit. No mutation or automatic rebinding."""
    need(review.get('schema_version') == 'looker-promotion-review.v1' and review.get('pilot_only') is True
         and review.get('authorization_granted') is False and review.get('production_ready') is False
         and review['review_sha256'] == digest({k: v for k, v in review.items() if k != 'review_sha256'})
         and audit['audit_sha256'] == digest({k: v for k, v in audit.items() if k != 'audit_sha256'})
         and review['model']['baseline_sha256'] == audit['baseline_sha256']
         and all(review[k] == audit[k] for k in ('target', 'project_id', 'audit_sha256', 'gaps'))
         and set(review['assets']) == {d['target']['document_id'] for d in audit['documents']},
         'stale_model_review')
    output = []
    for doc in audit['documents']:
        key = doc['target']['document_id']
        asset = review['assets'][key]
        need(all(asset[k] == doc[k] for k in ('source', 'target', 'scope_sha256'))
             and asset['binding_sha256'] == digest([doc['tiles'], doc['controls_sha256'], doc['access_sha256']])
             and asset['dependencies_sha256'] == digest({k: v for k, v in asset.items() if k != 'dependencies_sha256'})
             and [s['id'] for s in asset['steps']] == [e['id'] for e in doc['edits']], 'incomplete_bindings')
        bindings = []
        for edit, step in zip(doc['edits'], asset['steps']):
            need(all(edit[k] == step[k] for k in ('path', 'destination', 'tiles', 'controls', 'depends_on'))
                 and step.get('original') == edit.get('field'), 'binding_drift')
            mapping = review['model']['mappings'].get(edit['id'])
            need(mapping == step.get('mapping'), 'mapping_drift')
            target = None
            if mapping and edit.get('field'):
                need(mapping['view'] == edit['view'] and mapping['kind'] == edit['kind']
                     and mapping['action'] in ('reuse', 'promote', 'isolate_override')
                     and R.identifier(mapping['name']), 'invalid_mapping')
                target = mapping['view'] + '.' + mapping['name']
            protected = doc['ownership_review']['protected']
            bindings.append({'id': edit['id'], 'from': edit.get('field'), 'to': target,
                             'action': mapping['action'] if mapping else edit['destination'],
                             'display': {**(mapping or {}).get('tile_display', {}), **edit.get('display', {})},
                             'tiles': [k for k in edit['tiles'] if k not in protected],
                             'owner_review_only': [k for k in edit['tiles'] if k in protected],
                             'controls': edit['controls'], 'depends_on': edit['depends_on']})
        holds = list(asset['holds'])
        inspection = doc.get('access_inspection', {'status': 'unavailable'})
        hold = INSPECTION_HOLDS.get(inspection['status'])
        if hold and hold not in holds:
            holds.append(hold)
        if doc.get('audience_conflict') and 'reconcile_audience' not in holds:
            holds.append('reconcile_audience')
        if doc['audience'] == 'unknown' and 'confirm_audience' not in holds:
            holds.append('confirm_audience')
        output.append({'document_id': key, 'owner': doc['target']['owner_id'], 'bindings': bindings,
                       'audience': doc['audience'], 'sequence': asset['sequence'], 'holds': holds,
                       'workbook_verdict': doc['workbook_verdict'], 'access_inspection': inspection})
    incomplete = audit['gaps'] or len(output) != audit['expected_documents'] or audit['status'] != 'complete'
    return {'status': 'incomplete' if incomplete else 'review_only', 'pilot_only': True,
            'expected_documents': audit['expected_documents'], 'inspected_documents': len(output),
            'authorization_granted': False,
            'production_ready': False, 'documents': output, 'gaps': audit['gaps'],
            'questions': audit['questions'], 'review_sha256': review['review_sha256']}


class _PilotError(ValueError):
    """Only fixed, non-sensitive diagnostics may be shown on the command line."""


def _size_check(label, size):
    if size > HANDOFF_MAX_BYTES:
        raise _PilotError(label + ' exceeds the 8 MiB per-file limit. Use a smaller complete '
                          'capture and regenerate its pins. The baseline must fit on its own.')


def _handoff_input(root, relative, label):
    try:
        path = P.relative_file(root, relative)
    except ValueError as exc:
        if str(exc) == 'engagement file exceeds 10 MiB':
            raise _PilotError(label + ' exceeds the 8 MiB per-file limit. Supply a smaller complete capture.') from None
        raise
    _size_check(label, path.stat().st_size)
    value, raw = P.read_json(path)
    _size_check(label, len(raw))
    return value, raw


def _write_report(root, relative, report):
    # A drive-less Windows root such as /report.json resets the project directory.
    if PureWindowsPath(relative).anchor or ':' in relative:
        raise _PilotError('--output must be a project-relative path with forward slashes.')
    try:
        P.routing_helper('stage_gates')._relative(relative)
        target = P.no_links(root / relative)
        need(target.parent.resolve().is_relative_to(root.resolve()), 'output_outside_project')
    except (OSError, ValueError, RuntimeError):
        raise _PilotError('--output must be a safe project-relative path with forward slashes.') from None
    raw = P.json_bytes(report)
    _size_check('--output', len(raw))
    try:
        P.private_write(target, raw)
    except FileExistsError:
        raise _PilotError('--output already exists. Choose a new private report name.') from None


def _summary(report, review):
    docs = report['documents']
    summary = {key: report[key] for key in ('status', 'expected_documents', 'questions', 'gaps')}
    summary.update(inspected_documents=len(docs), pilot_only=True, authorization_granted=False, production_ready=False)
    if review:
        summary.update(documents=len(docs), holds=len(report['gaps']) + sum(len(d['holds']) for d in docs))
    else:
        summary['documents'] = [
            {'id': d['target']['document_id'], 'owner': d['target']['owner_id'],
             **{k: d[k] for k in ('audience', 'counts', 'verdicts', 'workbook_verdict', 'access_inspection',
                                   'capped_helpers', 'pending_proofs')}} for d in docs]
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--captures', required=True)
    parser.add_argument('--review', help='Recheck a private DMA proposal against current captures')
    parser.add_argument('--output', help='Optional new private project-relative report for DMA')
    args = parser.parse_args()
    try:
        root, project = P.load_project(args.project)
        if not _in_scope(project):
            print(json.dumps({'status': 'out_of_scope'}))
            return
        report = audit_captures(root, P.read_json(P.relative_file(root, args.captures))[0])
        if args.review:
            report = review_proposal(report, _handoff_input(root, args.review, '--review')[0])
        if args.output and report.get('pilot_only'):
            _write_report(root, args.output, report)
        print(json.dumps(_summary(report, args.review)))
    except _PilotError as exc:
        parser.error(str(exc))
    except _ERRORS as exc:
        parser.error('Unable to bind private Looker inventory (' + type(exc).__name__ + ')')


if __name__ == '__main__':
    main()
