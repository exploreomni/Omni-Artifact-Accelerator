"""Track published dashboard builds and prepare bounded, read-only rebuild queues."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit


def sibling(name, directory=Path(__file__).resolve().parent):
    spec = importlib.util.spec_from_file_location('oaa_dashboard_' + name, directory / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = sibling('analyst_project')
VISUAL = sibling('dashboard_visual_native', Path(__file__).resolve().parents[2] / 'omni-bi-engineer/scripts')
CHARTS = sibling('custom_chart_inventory')
REPAIR = sibling('custom_chart_repair')
STATE = 'evidence/dashboard-builds.json'
CHART_HISTORY = 'evidence/custom-chart-sightings.json'
TARGET = ('origin', 'folder_id', 'document_id', 'owner_id')
ELIGIBLE = {'qualify_legacy_build', 'requalify_source', 'rebuild', 'rebase_reviewed_tiles'}


def hash_json(value):
    return P.digest(P.canonical(value))


def builder_parts():
    """Hash release code, independent of installation path and Git line-ending mode."""
    skills = Path(__file__).resolve().parents[2]
    files = []
    for skill, patterns in (
            ('omni-artifact-translator', ('looker_parity*.py', 'looker_visual*.py', 'looker_presentation.py')),
            ('omni-bi-engineer', ('omni_native.py', '*dashboard*visual*.py', '*native*visual*.py')),
            ('omni-artifact-accelerator', ('dashboard_render*.py', 'dashboard_rebuild.py'))):
        for pattern in patterns:
            files.extend((skills / skill / 'scripts').glob(pattern))
    def fingerprint(paths):
        return hash_json({file.relative_to(skills).as_posix():
                          hashlib.sha256(file.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                          for file in sorted(set(paths))})
    custom = [f for f in files if f.stem.startswith('dashboard_render_custom')]
    files = set(files) - set(custom)
    for relative in ('omni-artifact-accelerator/scripts', 'omni-bi-engineer/scripts'):
        for pattern in ('custom_chart*.py','custom_chart*.js','dashboard_render_custom.mjs','custom_chart*.json'):
            custom.extend((skills / relative).glob(pattern))
    custom.append(skills / 'omni-artifact-accelerator/references/custom-chart-patch-patterns.json')
    return {'core':fingerprint(files), 'custom_charts':fingerprint(custom)}


def builder_sha256():
    return hash_json(builder_parts())


def origin(value):
    P.need(isinstance(value, str), 'dashboard_origin_required')
    parts = urlsplit(value)
    P.need(parts.scheme == 'https' and parts.hostname and not parts.username and not parts.password
           and not parts.query and not parts.fragment and not parts.path and parts.port in (None, 443),
           'expected_https_origin')
    return value


def identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 512 and value == value.strip() and value.isprintable()


def identity(asset):
    source, target = asset['source'], asset['target']
    look = source.get('platform') == 'looker' and set(source) == {'platform','origin','look_id'}
    P.need((look or set(source) == {'platform','origin','dashboard_id'}) and set(target) == set(TARGET)
           and all(identifier(v) for v in (*source.values(), *target.values())), 'invalid_dashboard_identity')
    origin(source['origin'])
    origin(target['origin'])
    return hash_json(source)


def asset_roster(spec):
    P.need(isinstance(spec, dict) and spec.get('schema_version') == 'dashboard-rebuild-portfolio.v1'
           and isinstance(spec.get('assets'), list) and 0 < len(spec['assets']) <= 10000, 'invalid_dashboard_portfolio')
    assets, targets = {}, set()
    for asset in spec['assets']:
        key = identity(asset)
        dest = (asset['target']['origin'], asset['target']['document_id'])
        P.need(key not in assets and dest not in targets, 'duplicate_dashboard_binding')
        assets[key] = asset
        targets.add(dest)
    return assets


def pinned_doc(root, pin):
    P.need(isinstance(pin, dict) and set(pin) == {'path', 'sha256'}, 'private_dashboard_pin_required')
    path = P.relative_file(root, pin['path'])
    doc, raw = P.read_json(path)
    P.need(P.digest(raw) == pin['sha256'], 'dashboard_evidence_changed')
    return doc


def build_input(root, build, name):
    pin = build['pins'][name]
    return pinned_doc(root, {k:pin[k] for k in ('path', 'sha256')})


def reviewed_bindings(build, review_spec):
    for key in ('bindings', 'fidelity'):
        pin = build['pins'][key]
        identity = {field: pin[field] for field in ('path', 'sha256')}
        if review_spec[key] != identity and review_spec[key] != pin:
            return False
    return True


def registry(root):
    path = P.no_links(root / STATE)
    if not path.exists():
        return {}
    doc, _ = P.read_json(path)
    P.need(doc.get('schema_version') == 'dashboard-build-index.v1' and type(doc.get('assets')) is dict,
           'invalid_dashboard_build_index')
    return doc['assets']


def published_state(root, pin):
    doc = pinned_doc(root, pin)
    P.need(doc['phase'] == 'published' and identifier(doc['target']['revision'])
           and isinstance(doc['state']['queryPresentations']['data'], dict),
           'published_readback_required')
    return doc, hash_json(doc['state'])


def source_matches(root, asset):
    captured = pinned_doc(root, asset['capture'])
    if asset['source']['platform'] == 'looker':
        declared = captured['source']['identity']
        P.need(captured.get('schema_version') == 'looker-visual-capture.v1'
               and declared['source_instance'] == asset['source']['origin'], 'source_capture_identity_changed')
        if 'look_id' in asset['source']:
            # A Look is a distinct source even when its numeric ID collides with a dashboard.
            # Rebuild only with a real, single-Look dashboard capture for presentation replay.
            export = captured['source'].get('dashboard_export',{})
            dashboard = export.get('dashboard') if export.get('kind')=='looker_dashboard_export' else export
            elements = dashboard.get('dashboard_elements') if isinstance(dashboard,dict) else None
            P.need(isinstance(elements,list) and len(elements)==1 and dashboard.get('id')==declared['dashboard_id']
                   and elements[0].get('look_id')==asset['source']['look_id'], 'single_look_capture_required')
            return declared['dashboard_id']
        P.need(declared['dashboard_id'] == asset['source']['dashboard_id'], 'source_capture_identity_changed')
    else:
        P.need(captured.get('source_identity') == asset['source'], 'source_adapter_identity_required')
    return asset['source']['dashboard_id']


def prior_target(root, target):
    for receipt in registry(root).values():
        if all(receipt['target'].get(k) == target[k] for k in ('origin','document_id')):
            P.need(receipt['target'] == target, 'dashboard_target_owner_changed')
            return receipt
    return None


def audit_folders(root, tenant, folders, page, read, *, confirm_listing=False):
    """Remember sightings across partial scans, even when a chart becomes inaccessible."""
    root, project = P.load_project(root)
    origin(tenant)
    P.need(all(identifier(f) for f in folders), 'invalid_inventory_folder')
    records = {(r['target']['origin'], r['target']['document_id']):r for r in registry(root).values()}
    history_path = P.no_links(root / CHART_HISTORY)
    report = CHARTS.audit(tenant, folders, page, read, records, {}, datetime.now(timezone.utc).isoformat(),
                          confirm_listing=confirm_listing, project=project, looker_repairs=REPAIR.looker_repair_requests)
    with P.local_file_lock(root / 'evidence/.custom-chart-sightings.lock', wait=True, single_link=True):
        history = P.read_json(history_path)[0] if history_path.exists() else {}
        for tile in report['tiles']:
            tile['first_seen'] = history.setdefault(hash_json(tile['identity']), tile['first_seen'])
        P.need(len(P.json_bytes(history)) <= P.MAX_BYTES, 'inventory_history_full')
        P.write_json(history_path, history, replace=history_path.exists())
    return report


def audit_captures(root, spec):
    P.need(spec['schema_version'] == 'custom-chart-folder-captures.v1', 'unknown_inventory_version')
    pages, documents = {}, {}
    for row in spec['pages']:
        key = (row['folder_id'], row['cursor'])
        P.need(key not in pages, 'duplicate_inventory_page')
        pages[key] = row['pin']
    for row in spec['documents']:
        key = (row['folder_id'], row['document_id'])
        P.need(key not in documents, 'duplicate_inventory_document')
        documents[key] = row['pin']
    return audit_folders(root, spec['origin'], spec['folders'],
        lambda tenant, folder, cursor: pinned_doc(root, pages[folder, cursor]),
        lambda tenant, folder, doc: pinned_doc(root, documents[folder, doc]))


def plan(root, spec, limit=16):
    root, _ = P.load_project(root)
    P.need(type(limit) is int and 1 <= limit <= 100, 'dashboard_batch_limit')
    enrolled = asset_roster(spec)
    records, version = registry(root), builder_sha256()
    parts = builder_parts()
    registered_targets = {(rec['target']['origin'], rec['target']['document_id']):registered_key
                          for registered_key, rec in records.items()}
    queue, actions = [], 0
    for key, asset in sorted(enrolled.items()):
        old = records.get(key)
        source_matches(root, asset)
        live, state_hash = published_state(root, asset['published'])
        target = asset['target']
        revision = live['target']['revision']
        old_parts = (old or {}).get('builder_parts', {})
        helper_changed = bool(old_parts) and old_parts.get('custom_charts') != parts['custom_charts']
        preserve_markdown = asset['source']['platform'] == 'looker'
        delta = CHARTS.drift(live['state'], old, preserve_markdown=preserve_markdown)
        helper_stale = sorted(k for k,tile in (old or {}).get('tiles', {}).items() if
                              tile['origin'] == 'generated' and k not in delta['protected'] and
                              k not in delta['deleted'] and (helper_changed or
                              tile['helper_version'] != CHARTS.rules().HELPER_VERSION))
        if registered_targets.get((target['origin'],target['document_id']), key) != key:
            action = 'owner_review'
        elif old and (old['target'] != target or old['source'] != asset['source']):
            action = 'owner_review'
        elif any(live['target'].get(k) != target[k] for k in TARGET):
            action = 'owner_review'
        elif old and (old['revision'] != revision or old['document_sha256'] != state_hash):
            isolated = CHARTS.isolated_tile_drift(old, live['state'], preserve_markdown=preserve_markdown)
            action = 'rebase_reviewed_tiles' if isolated else 'target_drift'
        elif not old:
            action = 'qualify_legacy_build'
        elif old['capture_sha256'] != asset['capture']['sha256']:
            action = 'requalify_source'
        elif helper_stale:
            action = 'rebuild'
        elif old['builder_sha256'] != version:
            helper_only = (old_parts.get('core') == parts['core'] and
                           old_parts.get('custom_charts') != parts['custom_charts'])
            owns_code = any(t['origin'] == 'generated' for t in old.get('tiles', {}).values())
            action = 'current' if helper_only and not owns_code else 'rebuild'
        else:
            action = 'current'
        eligible = action in ELIGIBLE
        ready = eligible and actions < limit
        actions += int(ready)
        queue.append({'source':asset['source'], 'target':target, 'action':action, 'in_batch':ready,
                      'tile_drift':delta, 'helper_recheck_keys':helper_stale,
                      'previous_stamp_sha256':hash_json(old) if old else None,
                      'revision':revision, 'document_sha256':state_hash, 'capture_sha256':asset['capture']['sha256']})
    return {'schema_version':'dashboard-rebuild-plan.v1', 'builder_sha256':version, 'assets':queue,
            'outside_current_scope':len(records.keys() - enrolled.keys()), 'publication_authorized':False}


def _save(root, records):
    path = P.no_links(root / STATE)
    value = {'schema_version':'dashboard-build-index.v1', 'assets':records}
    raw = P.json_bytes(value)
    P.need(len(raw) <= P.MAX_BYTES, 'dashboard_build_index_full')
    if os.name == 'nt':
        P.routing_helper('windows_files').private_write(path, raw, replace=path.exists())
    else:
        fd, temporary = tempfile.mkstemp(prefix='.dashboard-index-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)


def freeze_check(root, provenance, build_pin, candidate_hash):
    gates = P.routing_helper('stage_gates')
    with gates._root_fd(root, P) as (_, fd):
        project, _, journal = gates._context(root, fd, P)
        candidate = gates._replay(root, project, journal, P)['candidate']
        P.need(candidate and gates._fresh(fd, candidate, P)
               and candidate['payload']['candidate_sha256'] == candidate_hash, 'published_candidate_not_current')
        artifacts = candidate['payload']['artifacts']
        P.need(provenance['pins']['payload'] in artifacts and
               any((a['path'],a['sha256']) == (build_pin['path'],build_pin['sha256']) for a in artifacts),
               'freeze_visual_build_and_payload')


def _compare_workbook_binding(before, observed):
    """Compare the same workbook reference across publish. Keep the original readback for audit."""
    old, new = before.get('workbookModelId'), observed.get('workbookModelId')
    if not identifier(old) or not identifier(new) or old == new:
        return observed
    prior = before['queryPresentations']['data']
    tiles = dict(observed['queryPresentations']['data'])
    for key, tile in tiles.items():
        was_bound = prior.get(key, {}).get('model_extension_id') == old
        P.need(was_bound == (tile.get('model_extension_id') == new), 'published_workbook_reference_changed')
        if was_bound:
            tiles[key] = dict(tile, model_extension_id=old)
    return dict(observed, workbookModelId=old, queryPresentations=dict(observed['queryPresentations'], data=tiles))


def record(root, spec, delivery, *, host=None, workbook_output=None):
    """Stamp an exact published revision after re-running its evidence check. Never publish."""
    root, project = P.load_project(root)
    assets = asset_roster(spec)
    key = hash_json(delivery['source'])
    asset = assets[key]
    dashboard_id = source_matches(root, asset)
    before, before_hash = published_state(root, asset['published'])
    target = asset['target']
    P.need(all(before['target'].get(k) == target[k] for k in TARGET), 'unowned_rebuild_baseline')
    review_spec = pinned_doc(root, delivery['review'])
    report = sibling('dashboard_render').review(root, review_spec)
    P.need(report['phase'] == 'published' and report['status'] == 'verified'
           and all(report['target'].get(k) == target[k] for k in TARGET)
           and report['dashboard_id'] == dashboard_id
           and report['capture_sha256'] == asset['capture']['sha256'], 'verified_owned_published_dashboard_required')
    readback, state_hash = published_state(root, review_spec['readback'])
    P.need(readback['target'] == report['target'] and readback['candidate_sha256'] == report['candidate_sha256'],
           'published_readback_binding_changed')
    version = builder_sha256()
    provenance = pinned_doc(root, delivery['build'])
    P.need(provenance.get('schema_version') == 'dashboard-native-build.v1'
           and provenance.get('builder_sha256') == version
           and provenance.get('revision') == before['target']['revision']
           and provenance.get('document_sha256') == before_hash
           and provenance.get('capture_sha256') == report['capture_sha256']
           and provenance.get('dashboard_id') == report['dashboard_id']
           and provenance.get('pins', {}).get('fidelity', {}).get('sha256') == report['fidelity_sha256']
           and provenance.get('target') == target and reviewed_bindings(provenance, review_spec),
           'published_builder_provenance_required')
    payload = build_input(root, provenance, 'payload')
    ownership = build_input(root, provenance, 'ownership')
    looker = CHARTS.looker_migration(project, asset['source'])
    check_workbook = looker and (bool(payload) or readback['target']['revision'] != before['target']['revision'])
    P.need(workbook_output is None or check_workbook, 'workbook_output_requires_looker_publish')
    observed = readback['state']
    if check_workbook:
        observed = _compare_workbook_binding(before['state'], observed)
    P.need(VISUAL.published_matches(before['state'], payload, observed, ownership),
           'published_state_differs_from_frozen_visual_change')
    # Anchor the compiler receipt and payload to the actual frozen engagement candidate.
    # A dashboard with similar figures or a report for an earlier iteration cannot be stamped.
    freeze_check(root, provenance, delivery['build'], report['candidate_sha256'])
    stamp = {'source':asset['source'], 'target':target, 'revision':report['target']['revision'],
             'document_sha256':state_hash, 'capture_sha256':report['capture_sha256'],
             'candidate_sha256':report['candidate_sha256'], 'builder_sha256':version,
             'review':delivery['review'], 'build':delivery['build']}
    if looker and report.get('custom_charts'):
        stamp['custom_charts'] = report['custom_charts']
    if check_workbook:
        review = sibling('looker_workbook_audit').recheck_publication(
            root, host, before, readback, source=asset['source'], capture_sha256=report['capture_sha256'],
            capture_pin=delivery.get('workbook_captures'), report_output=workbook_output)
        if review['status'] != 'verified':
            return {'status': 'held', 'workbook_review': review}
        # The full audit includes the prior registry's ownership verdict, which changes on first
        # registration. Pin the immutable capture and scope so a receipt retry stays idempotent.
        stamp['workbook_review'] = {k: v for k, v in review.items() if k not in ('audit_sha256', 'workbook_report_saved')}
    lock = P.no_links(root / 'evidence' / '.dashboard-builds.lock')
    with P.local_file_lock(lock, wait=True, single_link=True):
        records = registry(root)
        previous = records.get(key)
        if (looker and not check_workbook and previous and previous.get('workbook_review')
                and previous['revision'] == stamp['revision'] and previous['document_sha256'] == state_hash
                and previous['capture_sha256'] == stamp['capture_sha256']):
            stamp['workbook_review'] = previous['workbook_review']
        approvals = build_input(root, provenance, 'bindings').get('tile_overrides', [])
        if previous and all(previous.get(k) == v for k,v in stamp.items()) and 'tiles' in previous:
            return {'status':'already_recorded','stamp_sha256':hash_json(previous)}
        P.need(delivery['previous_stamp_sha256'] == (hash_json(previous) if previous else None),
               'concurrent_dashboard_delivery')
        P.need(not any(k != key and (v['target']['origin'], v['target']['document_id']) ==
                       (target['origin'], target['document_id']) for k, v in records.items()),
               'target_already_registered')
        preserve_markdown = asset['source']['platform'] == 'looker'
        if previous:
            P.need(previous['target'] == target and ((previous['revision'] == before['target']['revision']
                   and previous['document_sha256'] == before_hash) or CHARTS.isolated_tile_drift(
                       previous, before['state'], preserve_markdown=preserve_markdown)), 'dashboard_baseline_changed')
        CHARTS.check_writes(target, before['target']['revision'], before['state'], payload, previous, approvals,
                            preserve_markdown=preserve_markdown)
        stamp['builder_parts'] = builder_parts()
        stamp['structure_sha256'] = CHARTS.structural_digest(readback['state'])
        stamp['tiles'] = CHARTS.publication_tiles(readback['state'], previous,
            provenance.get('report', {}).get('generated_custom_keys', ()),
            payload.get('queryPresentations', {}).get('data', {}), version)
        P.need(all(tile['origin'] != 'generated' or tile['helper_version'] == CHARTS.rules().HELPER_VERSION
                   for tile in stamp['tiles'].values()), 'generated_chart_helper_requalification_required')
        records[key] = stamp
        _save(root, records)
    return {'status':'recorded','stamp_sha256':hash_json(stamp)}


def run_batch(root, portfolio, host, limit=16):
    """An existing host supplies private compilation, scoped publication and native observations.

    reserve_once must durably bind the key and exact operation before a write.
    On ambiguity return immediately; only reconciliation or a fresh reviewed operation can resume.
    """
    root, project = P.load_project(root)
    roster = asset_roster(portfolio)
    queue = plan(root, portfolio, limit)
    completed, available = [], limit
    for item in queue['assets']:
        if item['action'] not in ELIGIBLE or not available:
            continue
        asset = roster[hash_json(item['source'])]
        looker = CHARTS.looker_migration(project, item['source'])
        operation = {**item, 'builder_sha256':queue['builder_sha256']}
        identity_key = hash_json(operation)
        outcome = {'source':item['source'], 'operation_sha256':identity_key, 'status':'prepare_failed'}
        completed.append(outcome)
        try:
            REPAIR.require_no_main_draft(host, item['target'], authorized_draft=asset.get('authorized_draft'),
                                         looker=looker)
            available -= 1
            prepared = host.prepare_candidate(operation)
            review_spec = pinned_doc(root, prepared['review'])
            check = sibling('dashboard_render').review(root, review_spec)
            if (check['phase'] != 'candidate' or check['status'] != 'verified'
                    or check['capture_sha256'] != item['capture_sha256']
                    or check['dashboard_id'] != source_matches(root, asset)
                    or any(check['target'][k] != item['target'][k] for k in TARGET)):
                outcome['status'] = 'candidate_held'
                break
            build = pinned_doc(root, prepared['build'])
            P.need(build['schema_version'] == 'dashboard-native-build.v1' and
                   build['builder_sha256'] == queue['builder_sha256'] and build['target'] == item['target']
                   and build['capture_sha256'] == item['capture_sha256'] and build['dashboard_id'] == check['dashboard_id']
                   and build['pins']['fidelity']['sha256'] == check['fidelity_sha256']
                   and reviewed_bindings(build, review_spec)
                   and build['document_sha256'] == item['document_sha256'] and build['revision'] == item['revision'],
                   'prepared_rebuild_binding_changed')
            operation['tile_overrides'] = build_input(root, build, 'bindings').get('tile_overrides', [])
            operation.update(candidate_sha256=check['candidate_sha256'], evidence_sha256=check['evidence_sha256'],
                             build=prepared['build'])
            freeze_check(root, build, prepared['build'], check['candidate_sha256'])
            # Re-read through the host immediately before the durable reservation and publish.
            # publish_candidate must enforce the same precondition atomically at its write boundary.
            live, state_hash = published_state(root, host.observe_published(item['target']))
            if (any(live['target'].get(k) != item['target'][k] for k in TARGET)
                    or live['target']['revision'] != item['revision'] or state_hash != item['document_sha256']):
                outcome['status'] = 'target_drift'
                break
            payload = build_input(root, build, 'payload')
            candidate = pinned_doc(root, review_spec['readback'])
            ownership = build_input(root, build, 'ownership')
            CHARTS.check_writes(item['target'], item['revision'], live['state'], payload,
                                prior_target(root, item['target']), operation['tile_overrides'],
                                preserve_markdown=looker)
            if (candidate.get('phase') != 'candidate' or candidate.get('target') != check['target']
                    or candidate.get('candidate_sha256') != check['candidate_sha256']
                    or not VISUAL.published_matches(live['state'], payload, candidate.get('state'), ownership)):
                outcome['status'] = 'candidate_content_drift'
                break
            gate = P.stage_require(root, 'release')
            P.need(gate.get('required') and gate.get('release_ready')
                   and gate.get('candidate_sha256') == check['candidate_sha256'], 'current_release_reviews_required')
            if payload == {}:
                # Requalify the existing publication. An empty compiled patch never needs a native write.
                published_spec = host.review_published(operation)
            else:
                draft = prepared.get('draft_id')
                if draft is None:
                    REPAIR.require_no_main_draft(host, item['target'], looker=looker)
                else:
                    P.need(identifier(draft), 'invalid_prepared_draft_id')
                    active = REPAIR.draft_status(host.list_drafts(item['target']),
                                                 document_id=item['target']['document_id'], looker=looker,
                                                 origin=item['target']['origin'] if looker else None)
                    if asset.get('authorized_draft') and asset['authorized_draft']['draft_id'] != draft:
                        raise REPAIR.DraftConflict(active)
                    if [r['draft_id'] for r in active['drafts']] != [draft]:
                        raise REPAIR.DraftConflict(active)
                    fresh_draft = host.observe_draft_state(item['target'], draft)
                    P.need(hash_json(fresh_draft) == hash_json(candidate['state']), 'prepared_main_draft_changed')
                    operation['draft_id'] = draft
                CHARTS.confirm_overrides(operation['tile_overrides'], item['target'], check['candidate_sha256'],
                                         payload, getattr(host, 'verify_tile_overwrite', None))
                if host.authorize_publication(operation) is not True:
                    outcome['status'] = 'awaiting_publication_approval'
                    break
                if host.reserve_once(identity_key, operation) is not True:
                    outcome['status'] = 'reconciliation_required'
                    break
                outcome['status'] = 'reconciliation_required'
                published_spec = host.publish_candidate(operation)
            delivery = {'source':asset['source'], 'previous_stamp_sha256':item['previous_stamp_sha256'],
                        'review':published_spec, 'build':prepared['build']}
            published = pinned_doc(root, published_spec)
            P.need(published['candidate_sha256'] == check['candidate_sha256'], 'published_wrong_candidate')
            if payload == {}:
                observed, content_hash = published_state(root, published['readback'])
                P.need(content_hash == state_hash and observed['target'] == live['target'], 'unchanged_target_drift')
            result = record(root, portfolio, delivery, host=host)
            if result['status'] == 'held':
                outcome.update(result, published_new_revision=bool(payload))
                break
            outcome.update(status=result['status'], stamp_sha256=result['stamp_sha256'],
                           published_new_revision=bool(payload))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            if isinstance(exc, HTTPError) and exc.code == 409:
                exc.close()
                exc = REPAIR.DraftConflict.from_409(host, item['target'], looker=looker)
            if isinstance(exc, REPAIR.DraftConflict):
                # A confirmed rejection frees a batch slot. Keep any durable write reservation.
                available = limit - sum(r['status'] != 'draft_blocked' for r in completed[:-1])
                outcome.update(status='draft_blocked', conflict=exc.report)
                continue
            outcome['error_type'] = type(exc).__name__
            break
    blocked = sum(item['action'] in ('owner_review','target_drift') for item in queue['assets'])
    eligible = sum(item['action'] in ELIGIBLE for item in queue['assets'])
    successful = sum(row['status'] in ('recorded','already_recorded') for row in completed)
    remaining = eligible - successful
    if blocked or successful < len(completed):
        status = 'held'
    elif remaining:
        status = 'batch_complete'
    else:
        status = 'complete'
    return {'schema_version':'dashboard-rebuild-batch.v1', 'results':completed, 'plan':queue,
            'status':status, 'remaining_eligible':remaining,
            'blocked_assets':blocked + sum(r['status'] in ('draft_blocked', 'held') for r in completed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('version')
    create_check = commands.add_parser('chart-create-check')
    create_check.add_argument('--state', required=True)
    create_check.add_argument('--bindings', required=True)
    charts = commands.add_parser('chart-inventory')
    charts.add_argument('--captures', required=True)
    charts.add_argument('--output', required=True, help='New private project-relative report')
    evaluate = commands.add_parser('plan')
    evaluate.add_argument('--portfolio', required=True)
    evaluate.add_argument('--limit', type=int, default=16)
    stamp = commands.add_parser('record')
    stamp.add_argument('--portfolio', required=True)
    stamp.add_argument('--delivery', required=True)
    stamp.add_argument('--workbook-output', help='New private project-relative Looker workbook audit for DMA')
    audit = commands.add_parser('saved-query-requests')
    audit.add_argument('--spec', required=True)
    audit.add_argument('--output', required=True, help='New private project-relative JSON file')
    batch = commands.add_parser('review-batch')
    batch.add_argument('--spec', action='append', required=True, help='Repeat for each Looker review spec')
    batch.add_argument('--output', required=True, help='New private project-relative guide')
    check = commands.add_parser('review')
    check.add_argument('--spec', required=True)
    check.add_argument('--comparison', type=int, help='Export this zero-based page/width pair to a new private HTML file')
    check.add_argument('--html', help='New project-relative file for the paired original images and tile crops')
    args = parser.parse_args()
    try:
        root, project = P.load_project(args.project)
        def load(path):
            return P.read_json(P.relative_file(root, path))[0]
        if args.action == 'version':
            result = {'builder_sha256':builder_sha256()}
        elif args.action == 'chart-create-check':
            result = CHARTS.rules().validate_dashboard_candidate(load(args.state), load(args.bindings),
                                                                 looker=CHARTS.looker_migration(project))
        elif args.action == 'chart-inventory':
            P.routing_helper('stage_gates')._relative(args.output)
            report = audit_captures(root, load(args.captures))
            P.write_json(root / args.output, report)
            result = CHARTS.audit_summary(report,args.output)
        elif args.action == 'saved-query-requests':
            P.routing_helper('stage_gates')._relative(args.output)
            requests = sibling('dashboard_render').saved_query_requests(root, load(args.spec))
            P.write_json(root / args.output, requests)
            result = {'requests':len(requests['requests']), 'path':args.output, 'executed':False}
        elif args.action == 'review-batch':
            P.need(CHARTS.looker_migration(project), 'looker_dashboard_migration_required')
            P.routing_helper('stage_gates')._relative(args.output)
            renderer = sibling('dashboard_render')
            guide = renderer.batch_guide([renderer.review(root, load(path)) for path in args.spec])
            P.write_json(root / args.output, guide)
            result = dict(status=guide['status'], documents=len(guide['reviews']),
                          limits=len(guide['limits']), path=args.output, publication_authorized=False)
        elif args.action == 'review':
            renderer = sibling('dashboard_render')
            result = renderer.review(root, load(args.spec))
            P.need((args.comparison is None) == (args.html is None), 'comparison_index_and_output_required')
            if args.html is not None:
                P.routing_helper('stage_gates')._relative(args.html)
                P.need(args.html.endswith('.html') and 0 <= args.comparison < len(result['comparisons']),
                       'invalid_comparison_output')
                page = renderer.comparison_html(root, result, args.comparison)
                P.private_write(root / args.html, page.encode('utf-8') if isinstance(page,str) else page)
                result['comparison_file'] = args.html
        elif args.action == 'plan':
            result = plan(root, load(args.portfolio), args.limit)
        else:
            result = record(root, load(args.portfolio), load(args.delivery), workbook_output=args.workbook_output)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 2 if result.get('status') in ('held', 'incomplete', 'blocked') else 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, 'Dashboard workflow could not verify the supplied evidence (' + type(exc).__name__ + ').\n')


if __name__ == '__main__':
    raise SystemExit(main())
