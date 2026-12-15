"""Fingerprint published presentation records and scan a bounded, read-only folder inventory."""
import hashlib
import importlib.util
import json
from functools import lru_cache
from pathlib import Path

CODE = frozenset({'vegalite', 'omni-custom-vis'})
MARKDOWN = frozenset({'markdown', 'omni-markdown'})


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


@lru_cache(maxsize=1)
def rules():
    path = Path(__file__).resolve().parents[2] / 'omni-bi-engineer/scripts/custom_chart_rules.py'
    spec = importlib.util.spec_from_file_location('oaa_chart_rules_inventory', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module



def presentation(tile):
    """Normalize only the reader's view of the inner config; retain complete original bytes for drift."""
    outer = tile.get('visConfig') or {}
    inner = outer.get('visConfig', outer)
    renderer = inner.get('visType') or outer.get('chartType') or tile.get('type', 'unknown')
    definition = inner.get('config', {k: v for k, v in inner.items() if k != 'visType'})
    return renderer, definition


def markdown_presentation(tile):
    renderer, config = presentation(tile)
    if renderer in MARKDOWN:
        return True
    if renderer != 'omni-kpi' or not isinstance(config, dict):
        return False
    sections = config.get('markdownConfig')
    return isinstance(sections, list) and any(
        isinstance(section, dict) and section.get('type') in {'markdown', 'text'} for section in sections)


def placements(state):
    result = {}
    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            key = node.get('metadata', {}).get('attachedQueryKey')
            if key is None and node.get('as') in ('chart', 'table'):
                key = node.get('id')
            if isinstance(key, str) and isinstance(node.get('instanceKey'), str):
                result.setdefault(key, set()).add(node['instanceKey'])
            walk(node.get('children', []))
    walk(state.get('containers', []))
    return result


def entry(tile):
    kind, config = presentation(tile)
    marker = rules().verified_marker(kind, config) if kind in CODE else None
    return {'vis_type': kind, 'config_sha256': digest(tile.get('visConfig')),
            'query_sha256': digest(tile.get('query')), 'tile_sha256': digest(tile),
            'marker_verified': bool(marker), 'helper_version': marker.get('helper_version') if marker else None}


def structural_digest(state):
    section = state['queryPresentations']
    return digest({**state, 'queryPresentations': {k: v for k, v in section.items() if k != 'data'}})


def classify(key, now, previous):
    old = (previous or {}).get('tiles', {}).get(key)
    if old is None:
        return 'added' if previous and 'tiles' in previous else 'unverified'
    if (now['tile_sha256'] != old['tile_sha256'] or now['vis_type'] != old['vis_type']
            or now['query_sha256'] != old['query_sha256'] or now['config_sha256'] != old['config_sha256']):
        return 'externally_modified'
    return old['origin']


def drift(state, previous=None, *, preserve_markdown=False):
    """A rekey is never an implicit transfer of ownership, even when the query/config are identical."""
    tiles = state['queryPresentations']['data']
    old = (previous or {}).get('tiles', {})
    current = {k: entry(tile) for k, tile in tiles.items()}
    deleted = sorted(old.keys() - tiles.keys())
    protections = {}
    for key, item in current.items():
        status = classify(key, item, previous)
        if status == 'added' and any(old[k]['tile_sha256'] == item['tile_sha256'] for k in deleted):
            status = 'possible_rekey'
        unclaimed_markdown = preserve_markdown and status == 'unverified' and markdown_presentation(tiles[key])
        if unclaimed_markdown or status in {'externally_modified', 'external', 'added', 'possible_rekey'} or (
                item['vis_type'] in CODE and status != 'generated'):
            protections[key] = status
    return {'protected': protections, 'deleted': deleted}


def publication_tiles(state, prior, generated, changed, builder):
    result = {}
    placed = placements(state)
    for key, tile in state['queryPresentations']['data'].items():
        fields = entry(tile)
        status = classify(key, fields, prior)
        if key in changed and key in generated and fields['marker_verified']:
            status = 'generated'
        elif key in changed and fields['vis_type'] not in CODE:
            status = 'reviewed_native'
        elif status == 'added' or status == 'externally_modified':
            status = 'external'
        result[key] = {**fields, 'origin': status, 'builder_sha256': builder,
                       'placements': sorted(placed.get(key, []))}
    return result


def allowed_overrides(target, revision, state, protections, approvals):
    allowed = set()
    for row in approvals:
        key = row['query_key']
        if (key in allowed or key not in protections or row.get('target') != target
                or row.get('revision') != revision or row.get('action') != 'replace_presentation'
                or row.get('tile_sha256') != digest(state['queryPresentations']['data'][key])
                or not all(isinstance(row.get(k), str) and row[k].strip() for k in ('approver','reference'))):
            raise ValueError('overwrite_requires_fresh_named_tile_approval')
        allowed.add(key)
    return allowed


def confirm_overrides(approvals, target, candidate, payload, verify):
    """A local override proposes a change. Only the trusted host can attest the named decision."""
    updates = payload.get('queryPresentations', {}).get('data', {})
    for row in approvals:
        key = row['query_key']
        if key not in updates:
            continue
        operation = {**row, 'target':target, 'candidate_sha256':candidate, 'after_sha256':digest(updates[key])}
        if not callable(verify) or verify(operation) is not True:
            raise ValueError('host_verification_of_named_tile_override_required')


def looker_migration(project, source=None):
    """A folder or renderer name alone never opts a project into Looker rules."""
    if not project or project.get('mode') != 'migration' or 'dashboard' not in project.get('surfaces', []):
        return False
    declared = (project.get('surface_routing') or {}).get('source_platform')
    platform = (source or {}).get('platform')
    choices = [str(v).strip().lower() for v in (declared,platform) if v]
    return bool(choices) and set(choices) == {'looker'}


def inspect_document(doc, metadata, previous, history, observed_at, *, looker_repairs=None):
    state, target = doc['state'], doc['target']
    if (doc.get('phase') != 'published' or any(target[k] != metadata[k] for k in
            ('document_id', 'origin', 'folder_id', 'revision'))):
        raise ValueError('published_inventory_binding_changed')
    scope = drift(state, previous)
    positions = placements(state)
    entries = []
    for key, tile in state['queryPresentations']['data'].items():
        facts = entry(tile)
        kind, config = presentation(tile)
        if kind not in CODE:
            continue
        identity = [target['origin'], target['document_id'], key]
        supplied = doc.get('field_types', {}).get(key, {})
        source_fields = (tile.get('query') or {}).get('fields', [])
        types = dict(supplied)
        for field in source_fields:
            if isinstance(field, str):
                types.setdefault(field, 'unknown')
        lint = rules().lint_chart(kind, config, types, source='queryPresentations.data.' + key,
                                  looker=looker_repairs is not None)
        identity_hash = digest(identity)
        old = history.get(identity_hash, {})
        status = scope['protected'].get(key, classify(key, facts, previous))
        owner = metadata.get('tile_owners', {}).get(key)
        entries.append({'identity': identity, 'folder_id':target['folder_id'], 'placements': sorted(positions.get(key, [])), **facts,
                        'origin': status, 'first_seen': old.get('first_seen', observed_at),
                        'last_seen': observed_at, 'document_revision': target['revision'],
                        'document_owner': metadata.get('document_owner'), 'tile_owner': owner,
                        'owner_source': 'published_tile_metadata' if owner else None,
                        'source': previous.get('source') if previous else metadata.get('source'),
                        'builder_sha256': (previous or {}).get('tiles', {}).get(key, {}).get('builder_sha256'),
                        'date_safety': lint['status'], 'date_fields': lint['date_fields'],
                        'timestamp_fields': lint['timestamp_fields'], 'findings': lint['findings']})
        if looker_repairs is not None:
            entry_row = entries[-1]
            entry_row['date_safe'] = {'safe':True,'unsafe':False,'unknown':None}[lint['status']]
            if lint['status'] != 'safe':
                requests = []
                if lint['status'] == 'unsafe' and not any(
                        f['code'].endswith('unverified') for f in lint['findings']):
                    for field in lint['date_fields']:
                        requests.extend(looker_repairs(key, tile, field))
                entry_row['repair_request'] = requests[0] if len(requests) == 1 else None
                entry_row['next_step'] = ('review_exact_patch' if entry_row['repair_request'] else
                                          'verify_types_and_reads' if lint['status']=='unknown' else 'manual_review')
    return entries, scope['deleted']


def _confirm_folder(origin, folder, page, expected):
    observed, cursors, cursor = {}, set(), None
    while cursor not in cursors and len(cursors) < 1000:
        cursors.add(cursor)
        listing = page(origin, folder, cursor)
        for item in listing['records']:
            doc_id = item['document_id']
            if doc_id in observed or item['folder_id'] != folder or item['origin'] != origin:
                raise ValueError('folder_identity_changed')
            observed[doc_id] = digest(item)
        if listing['pageInfo']['hasNextPage'] is False:
            return {key for key in expected.keys() | observed.keys() if expected.get(key) != observed.get(key)}
        cursor = listing['pageInfo']['nextCursor']
        if not isinstance(cursor, str) or not cursor:
            break
    raise ValueError('unresolved_pagination')


def audit(origin, folder_ids, page, read, receipts, history, observed_at, *, confirm_listing=False,
          project=None, looker_repairs=None):
    """Callbacks read only list pages and published documents. Cursor chains and target identities are bounded."""
    if not folder_ids or len(folder_ids) != len(set(folder_ids)):
        raise ValueError('unique_migration_folders_required')
    result, summaries, gaps = [], [], []
    for folder in sorted(folder_ids):
        seen, checked, cursor = set(), {}, None
        while True:
            if cursor in seen or len(seen) >= 1000:
                gaps.append({'folder': folder, 'reason': 'unresolved_pagination'})
                break
            seen.add(cursor)
            try:
                listing = page(origin, folder, cursor)
                rows, info = listing['records'], listing['pageInfo']
                if not isinstance(rows, list) or len(rows) > 1000 or type(info['hasNextPage']) is not bool:
                    raise ValueError('invalid_folder_page')
                for meta in rows:
                    doc_id = meta['document_id']
                    if meta['folder_id'] != folder or meta['origin'] != origin or doc_id in checked:
                        raise ValueError('folder_listing_identity_changed')
                    checked[doc_id] = digest(meta)
                    try:
                        doc = read(origin, folder, doc_id)
                        receipt = receipts.get((origin, doc_id))
                        if receipt and receipt['target']['folder_id'] != folder:
                            receipt = None
                        source = (receipt or {}).get('source') or meta.get('source') or doc.get('source')
                        repairs = looker_repairs if looker_migration(project, source) else None
                        if repairs and any(isinstance(other,dict) and other.get('platform') and
                                not looker_migration(project,other) for other in (meta.get('source'),doc.get('source'))):
                            raise ValueError('conflicting_document_source')
                        if repairs and source:
                            meta = {**meta,'source':source}
                        entries, deleted = inspect_document(doc, meta, receipt, history, observed_at,
                                                            looker_repairs=repairs)
                        result.extend(entries)
                        summaries.append({'document_id': doc_id, 'folder': folder, 'custom_charts': len(entries),
                                          'deleted_presentation_keys': deleted})
                    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
                        gaps.append({'folder': folder, 'document_id': doc_id, 'reason': 'readback_unavailable',
                                     'error_type': type(exc).__name__})
                if not info['hasNextPage']:
                    break
                cursor = info['nextCursor']
                if not isinstance(cursor, str) or not cursor:
                    raise ValueError('missing_page_cursor')
            except (OSError, KeyError, TypeError, ValueError) as exc:
                gaps.append({'folder': folder, 'reason': 'incomplete_listing', 'error_type': type(exc).__name__})
                break
        if confirm_listing:
            try:
                stale = _confirm_folder(origin, folder, page, checked)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                gaps.append({'folder': folder, 'reason': 'folder_recheck_incomplete', 'error_type':type(exc).__name__})
                stale = set(checked)
            if stale:
                result[:] = [r for r in result if r['folder_id'] != folder or r['identity'][1] not in stale]
                summaries[:] = [r for r in summaries if r['folder'] != folder or r['document_id'] not in stale]
                gaps.extend({'folder':folder, 'document_id':key, 'reason':'folder_or_revision_changed'}
                            for key in sorted(stale))
    report = {'schema_version': 'custom-chart-inventory.v1', 'status': 'incomplete' if gaps else 'complete',
              'documents': summaries, 'tiles': result, 'coverage_gaps': gaps,
              'repair_candidates': [r['identity'] for r in result if r['date_safety'] == 'unsafe']}
    scoped = [r for r in result if 'date_safe' in r]
    if scoped or (not result and looker_migration(project)):
        counts = {k:sum(r['date_safety']==k for r in scoped) for k in ('safe','unsafe','unknown')}
        report['looker_date_review'] = {
            'counts':counts, 'coverage':report['status'], 'out_of_scope':len(result)-len(scoped),
            'status': 'held' if gaps or counts['unknown'] or counts['unsafe'] else 'ready' if scoped else 'no_charts',
            'queue':[{k:r[k] for k in ('identity','document_revision','tile_sha256','tile_owner','document_owner',
                                        'date_fields','findings','repair_request','next_step')}
                     for r in scoped if not r['date_safe']]}
    return report


def audit_summary(report, output):
    summary = {'status':report['status'], 'tiles':len(report['tiles']), 'report':output}
    if 'looker_date_review' in report:
        review = report['looker_date_review']
        summary.update(date_readiness=review['status'],date_counts=review['counts'])
    return summary


def isolated_tile_drift(previous, state, *, preserve_markdown=False):
    if not previous or previous.get('structure_sha256') != structural_digest(state):
        return False
    renderers = CODE | MARKDOWN if preserve_markdown else CODE
    return (any(presentation(t)[0] in CODE or preserve_markdown and markdown_presentation(t)
                for t in state['queryPresentations']['data'].values())
            or any(t['vis_type'] in renderers for t in previous['tiles'].values()))


def check_writes(target, revision, state, payload, previous, approvals=(), *, preserve_markdown=False):
    protections = drift(state, previous, preserve_markdown=preserve_markdown)['protected']
    denied = protections.keys() - allowed_overrides(target, revision, state, protections, approvals)
    updates = payload.get('queryPresentations', {}).get('data', {})
    if denied.intersection(updates):
        raise ValueError('external_presentation_write_refused')
    if denied and 'order' in payload.get('queryPresentations', {}):
        def protected_order(order):
            return [(i, key) for i, key in enumerate(order) if key in denied]
        if protected_order(state['queryPresentations'].get('order', [])) != protected_order(
                payload['queryPresentations']['order']):
            raise ValueError('external_presentation_order_write_refused')
    if denied and 'containers' in payload:
        def protected_nodes(node, path=()):
            if isinstance(node, list):
                return [element for i, child in enumerate(node) for element in protected_nodes(child, (*path, i))]
            if isinstance(node, dict):
                if (node.get('metadata', {}).get('attachedQueryKey') in denied or
                        node.get('as') in ('chart','table','metadata') and node.get('id') in denied):
                    return [(path, digest(node))]
                return protected_nodes(node.get('children', []), (*path, node.get('instanceKey')))
            return []
        if protected_nodes(state.get('containers', [])) != protected_nodes(payload['containers']):
            raise ValueError('external_presentation_layout_write_refused')
