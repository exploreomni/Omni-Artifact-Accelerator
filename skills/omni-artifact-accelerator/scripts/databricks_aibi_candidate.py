"""Verify an existing private Databricks AI/BI candidate without preparing a write.

The signed-in OAA host supplies the project, independent scope digest and
source asset. A dashboard and an App require separate projects and reviews.
Only content fingerprints and approved identifiers leave this adapter.
"""
import importlib.util
import os
from pathlib import Path


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


flow = _load(Path(__file__).with_name('databricks_aibi_migration.py'))
fidelity = flow._local('migration_fidelity')
P = fidelity.P
G = P.routing_helper('stage_gates')
need, digest = flow._need, flow.digest

PINS = ('proposal_sha256', 'wave_sha256', 'source_sha256', 'baseline_sha256',
        'candidate_sha256', 'iteration_sha256')
IDS = ('asset_id', 'destination', 'source_revision', 'project_id')
PRIVATE = ('instance', 'origin', 'document_id', 'model_id', 'source_path', 'baseline_path', 'artifact_path')


def _gates(root, scope, release):
    report = P.stage_require(root, 'release' if release else 'review')
    candidate, reviews = report['candidate'], report['reviews']
    need(report['required'] and not report['findings'] and report['choice_authenticated'] is True
         and report['selected_option_id'] == 'source-baseline' and set(report['stage_bindings']) == set(G.STAGES)
         and candidate['candidate_sha256'] == scope['candidate_sha256']
         and candidate['event_sha256'] == scope['iteration_sha256']
         and digest(candidate['artifacts']) == digest(scope['artifacts']), 'reviewed_candidate_required')
    need('security' in reviews and all(row['outcome'] == 'resolved'
         and row['reviewer'] not in candidate['builders'] for row in reviews.values()), 'open_reviews')
    if release:
        need(report['release_ready'] is True and report['migration_parity'] == 'matched'
             and set(reviews) == set(G.REVIEW_SCOPES), 'independent_reviews_required')
    return report


def _source(fd, asset, scope):
    base = fidelity._baseline(fd, scope['baseline_path'])
    evidence = fidelity.Evidence(fd)
    source = evidence.capture(scope['baseline_path'], document=True)
    raw = evidence.capture(scope['source_path'], binary=True)
    need(base['baseline_sha256'] == scope['baseline_sha256'] and not base['unresolved']
         and not base['uncovered_components'] and not base['deviations']
         and (base.get('dashboard_ids') == [scope['asset_id']] if scope['destination'] == 'dashboard'
              else 'dashboard_ids' not in base)
         and source['source_evidence'] == [scope['source_path']]
         and all(pin in base['pins'] for pin in evidence.pins.values())
         and P.digest(raw) == scope['source_sha256'], 'source_baseline_changed')
    inventory = flow._local('databricks_aibi_source').reader.capture(
        raw, instance=scope['instance'], captured_at=asset['captured_at'], dashboard_id=scope['asset_id'],
        revision=scope['source_revision'], title=asset['title'], expected=asset['expected'])
    need(inventory['coverage'] == 'complete' and digest(inventory['assets']) == digest([asset]),
         'source_capture_changed')

    # The source baseline, placement map and independent capture must agree.
    views = {view['id']: view for view in base['views']}
    placements = {p['id']: p for p in asset['placements']}
    bindings = scope['bindings']
    need(type(bindings) is dict and placements and placements.keys() == bindings.keys(), 'missing_placement')
    covered, targets = set(), set()
    for page in asset['pages']:
        members = page['placement_ids']
        view_id, = {bindings[pid]['view_id'] for pid in members}
        view = views[view_id]
        target, = {bindings[pid]['target_page'] for pid in members}
        controls = {pid for pid in members if placements[pid]['control'] is not None}
        need(view_id not in covered and target not in targets and set(view['controls']) == controls
             and set(view['components']) == set(members) - controls, 'incomplete_source_view')
        targets.add(target)
        covered.add(view_id)
    need(covered == views.keys(), 'extra_source_view')
    return placements


def _dashboard(root, scope, native, state):
    policy = flow._local('dashboard_export_policy')
    need(scope['app_spec_path'] is None and set(state) == {'containers', 'queryPresentations'},
         'saved_dashboard_required')
    layout = policy.layout(state)
    tiles = state['queryPresentations']
    data, order = tiles['data'], tiles['order']
    need(set(tiles) == {'data', 'order'} and type(order) is list and len(order) == len(data)
         and set(order) == data.keys(), 'invalid_saved_queries')
    queries, notes = {}, set()
    for key, tile in data.items():
        check = policy.review(tile)
        if check['kind'] == 'static_text':
            notes.add(key)
        else:
            need(not check['findings'] and check['kind'] in ('native', 'native_kpi'),
                 'review_renderer_required')
            queries[key] = tile
    # Reuse the governed personal-document query contract. No linked tiles,
    # SQL, settings, permission changes or user-supplied endpoints.
    native.create_spec_check(dict(base_url=scope['origin'], slug=scope['document_id'], model_id=scope['model_id'],
        name='Private dashboard', description='', queryPresentations=dict(data=queries, order=list(queries))))
    P.routing_helper('dma_topics').guard(root, P, surface='dashboard', document_id=scope['document_id'],
        context=dict(base_url=scope['origin'], model_id=scope['model_id'], branch_id=None), presentations=tiles)
    targets = {(page, ident): {key} for page, entries in layout.items() for ident, key in entries.items()}
    need(all(layout.values()), 'empty_target_page')
    return targets, data, notes, digest(state)


def _app(root, scope, native, raw, spec, pins):
    need(spec['base_url'] == scope['origin'] and spec['slug'] == scope['document_id']
         and spec['model_id'] == scope['model_id'], 'app_target_changed')
    html = raw.decode('utf-8')
    body = native.create_body(spec, html)
    checked = native.preflight_create(root, P, scope['artifact_path'], scope['app_spec_path'],
                                      {p['path']: p['sha256'] for p in pins})
    need(checked['request_sha256'] == native.digest(body), 'app_body_changed')
    links = P.routing_helper('native_data_consumers').guard(root, P, document_id=spec['slug'],
        app_html=html, presentations=spec['queryPresentations'], reviewed_artifacts=pins)
    need(links['status'] == 'source_bound', 'live_consumer_required')
    targets = {}
    for link in links['bindings']:
        targets.setdefault(link['consumer_id'], set()).add(link['query_key'])
    need(len(targets) == links['consumer_count'], 'unbound_app_consumer')
    return targets, spec['queryPresentations']['data'], set(), digest(body)


def _target(root, fd, scope, placements):
    pins = fidelity.retained_visual_pins(fd, scope['artifacts'])
    reviewed = {p['path']: p for p in pins}
    need(len(reviewed) == len(pins) and all(G._pin(fd, p['path'], P) == p for p in pins),
         'candidate_files_changed')

    def read(path):
        raw = G._read(fd, reviewed[path]['path'], P.MAX_BYTES)
        need(P.digest(raw) == reviewed[path]['sha256'], 'candidate_file_changed')
        return raw

    native = _load(Path(__file__).resolve().parents[2] / 'omni-app-engineer/scripts/native_authoring.py')
    raw = read(scope['artifact_path'])
    app = scope['destination'] == 'app'
    if app:
        spec = G._json(read(scope['app_spec_path']), P)
        targets, tiles, notes, content = _app(root, scope, native, raw, spec, pins)
    else:
        targets, tiles, notes, content = _dashboard(root, scope, native, G._json(raw, P))
    bound = set()
    for pid, placement in placements.items():
        row = scope['bindings'][pid]
        need(set(row) == {'view_id', 'target_page', 'target_id', 'queries'}
             and flow._text(row['target_id']) and (flow._text(row['target_page'])
             or (not app and row['target_page'] == '')), 'invalid_placement_binding')
        key = row['target_id'] if app else (row['target_page'], row['target_id'])
        saved = targets.pop(key)
        queries = row['queries']
        need(type(queries) is dict and queries.keys() == {q['name'] for q in placement['queries']},
             'source_query_changed')
        if placement['kind'] == 'text':
            need(not queries and saved <= notes, 'static_annotation_required')
        else:
            need(queries and {q['key'] for q in queries.values()} == saved and not saved & notes
                 and all(set(q) == {'key', 'tile_sha256'} and digest(tiles[q['key']]) == q['tile_sha256']
                         for q in queries.values()), 'query_binding_changed')
        bound.update(saved)
    need(not targets and bound == tiles.keys(), 'unreviewed_target')
    return content


def verify(project_root, asset, scope, expected_scope_sha256, *, release=False):
    """Re-read private evidence inside P.trusted_stage_provider(host).

    The host independently binds proposal, wave, target, dependency inventory
    and placement map to this scope. Release checks also require current QA.
    For a create, document_id is the approved slug covered by the absence
    check. content_sha256 hashes exactly {containers, queryPresentations} or
    native.create_body(spec, html) via flow.digest (UTF-8, sorted object keys,
    compact separators, ordered arrays). Track service-generated metadata
    separately and compare the same projection on independent readback.
    Neither result authorizes a write, publication or migration acceptance.
    """
    try:
        need(type(release) is bool and type(scope) is dict
             and set(scope) == set(PINS + IDS + PRIVATE) | {'app_spec_path', 'artifacts', 'packages', 'bindings'}
             and all(flow._pin(scope[k]) for k in PINS) and all(flow._text(scope[k]) for k in IDS + PRIVATE)
             and scope['destination'] in ('app', 'dashboard') and type(scope['packages']) is list
             and type(scope['artifacts']) is list and 0 < len(scope['artifacts']) <= 512
             and digest(scope) == expected_scope_sha256, 'approved_scope_required')
        if scope['packages']:
            result = flow._local('dependency_review').preflight(dict(action='build', context_sha256=expected_scope_sha256,
                packages=scope['packages']), G._host_provider_context.get())
            need(result['status'] == 'verified', 'dependency_review_required')
        with G._root_fd(project_root, P) as (root, fd):
            if os.name != 'nt':
                info = os.fstat(fd)
                need(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'private_project_required')
            _, project = P.load_project(root)
            route = project.get('migration_route', {})
            need(project['mode'] == 'migration' and project['migration_treatment'] == 'preserve'
                 and project['surface_routing']['source_platform'] == 'databricks_aibi'
                 and route.get('method', 'accelerator') == 'accelerator'
                 and route.get('source_platform', 'databricks_aibi') == 'databricks_aibi'
                 and project['surfaces'] == [scope['destination']] and project['id'] == scope['project_id']
                 and (scope['destination'] != 'app' or project['app_release_policy'] == 'candidate-release-v1'),
                 'private_migration_required')
            report = _gates(root, scope, release)
            placements = _source(fd, asset, scope)
            content = _target(root, fd, scope, placements)
            need(fidelity.frozen_candidate(root, scope['baseline_path']) == scope['candidate_sha256']
                 and report['tail_sha256'] == _gates(root, scope, release)['tail_sha256']
                 and digest(scope) == expected_scope_sha256, 'review_changed')
            return dict(schema='databricks-aibi-candidate.v1', **{k: scope[k] for k in PINS + IDS},
                        scope_sha256=expected_scope_sha256, content_sha256=content,
                        bindings_sha256=digest(scope['bindings']), artifacts_sha256=digest(scope['artifacts']),
                        stages_sha256=digest([report['stage_bindings'], report['reviews']['security']['event_sha256']]),
                        qa_verified=release, **flow.OFFLINE)
    except (AttributeError, KeyError, IndexError, TypeError, OSError, ValueError, OverflowError, RecursionError):
        raise ValueError('databricks_aibi.candidate_evidence_required') from None
