"""Record a reviewed dashboard publication for any source through an authenticated, read-only host."""
import importlib.util
from copy import deepcopy
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _registry_tools():
    path = Path(__file__).with_name('dashboard_rebuild.py')
    spec = importlib.util.spec_from_file_location('oaa_publication_registry', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _shape(state, tools):
    data = state['queryPresentations']['data']
    tools.P.need(isinstance(data, dict), 'full_published_presentations_required')
    result = deepcopy(state)
    result['queryPresentations']['data'] = {k: tools.VISUAL.write_shape(v) for k, v in data.items()}
    return result


def _changes(before, after, tools):
    prior = before['queryPresentations']
    current = after['queryPresentations']
    a, b = prior['data'], current['data']
    keys = {k for k in a.keys() | b.keys() if k not in a or k not in b or
            tools.hash_json(tools.VISUAL.write_shape(a[k])) != tools.hash_json(tools.VISUAL.write_shape(b[k]))}
    patch = {'queryPresentations': {'data': {k: b.get(k) for k in keys}}}
    if prior.get('order') != current.get('order'):
        patch['queryPresentations']['order'] = current.get('order', [])
    if tools.hash_json(before.get('containers')) != tools.hash_json(after.get('containers')):
        patch['containers'] = after.get('containers', [])
    return patch


def _verify_shapes(expected, observed, tools):
    tools.P.need(tools.hash_json(_shape(expected, tools)) == tools.hash_json(_shape(observed, tools)),
                 'staged_or_published_content_drift')
    for k, tile in expected['queryPresentations']['data'].items():
        returned = observed['queryPresentations']['data'][k]
        if tile.get('model_extension_id') is not None and 'model_extension_id' in returned:
            tools.P.need(tools.hash_json(tile['model_extension_id']) == tools.hash_json(returned['model_extension_id']),
                         'presentation_model_changed')


def record_publication(root, build_pin, candidate_sha256, host, *, previous_stamp_sha256):
    """Append a local receipt after a native operator publishes a reviewed new or migrated dashboard.

    Freeze the actual payload and a custom-chart-publication-build.v1 manifest in the same candidate.
    The manifest binds source, target, create/update operation, current builder_sha256, generated_keys,
    and pins for payload, expected_state (complete comparable content), bindings and source_capture
    (identifies the source, or the engagement brief for net-new). Updates also pin baseline. Provide
    pin.bytes on payload as recorded in the frozen artifact list.

    host.publication_evidence(binding) returns a private evidence pin for a receipt with staged and
    published readback pins, approval_reference and custom_chart_checks. Staged phase is 'candidate'.
    Each readback binds target, revision, full content and candidate_sha256. host.verify_publication
    authenticates the publication, exact submitted payload, source baseline or new-document creation,
    effective access, model metadata, independent runtime evidence and approver against the supplied
    binding. The host is responsible for an independent fresh read of the published revision. A local
    manifest alone supplies neither publication authority nor observations.
    """
    R = _registry_tools()
    P, C = R.P, R.CHARTS
    root, _ = P.load_project(root)
    build = R.pinned_doc(root, build_pin)
    source, target = build['source'], build['target']
    key = R.identity({'source': source, 'target': target})
    P.need(source['platform'].lower() != 'looker', 'looker_uses_dashboard_rebuild_record')
    version = R.builder_sha256()
    P.need(build.get('schema_version') == 'custom-chart-publication-build.v1'
           and build.get('builder_sha256') == version and build.get('operation') in ('create', 'update'),
           'current_reviewed_publication_build_required')
    gate = P.stage_require(root, 'release')
    P.need(gate.get('required') and gate.get('release_ready') and gate.get('candidate_sha256') == candidate_sha256,
           'current_publication_reviews_required')
    R.freeze_check(root, build, build_pin, candidate_sha256)
    captured = R.build_input(root, build, 'source_capture')
    P.need(captured.get('source_identity') == source, 'source_capture_identity_required')
    expected = R.build_input(root, build, 'expected_state')
    payload = R.build_input(root, build, 'payload')
    P.need(isinstance(payload, dict) and bool(payload), 'frozen_actual_publication_payload_required')
    bindings = R.build_input(root, build, 'bindings')
    pins = build['pins']
    creating = build['operation'] == 'create'
    baseline = None if creating else R.build_input(root, build, 'baseline')
    if not creating:
        P.need(baseline['phase'] == 'published' and R.identifier(baseline['target']['revision']) and
               all(baseline['target'].get(k) == target[k] for k in R.TARGET), 'published_source_baseline_required')
    before = {'queryPresentations': {'data': {}}} if creating else baseline['state']
    proposed = _changes(before, expected, R)
    changed = proposed['queryPresentations']['data']
    submitted = payload.get('queryPresentations', {}).get('data')
    P.need(isinstance(submitted, dict) and changed.keys() <= submitted.keys()
           and (not creating or submitted.keys() == expected['queryPresentations']['data'].keys()),
           'submitted_presentation_keys_differ')
    for k, tile in submitted.items():
        after = expected['queryPresentations']['data'].get(k)
        P.need(tile is None and after is None or isinstance(tile, dict) and isinstance(after, dict)
               and R.hash_json(R.VISUAL.write_shape(tile)) == R.hash_json(R.VISUAL.write_shape(after)),
               'submitted_presentation_content_drift')
    restored = {k for k in changed if k not in before['queryPresentations']['data']}
    generated = build['generated_keys']
    P.need(isinstance(generated, list) and all(isinstance(k, str) for k in generated) and len(generated) == len(set(generated)),
           'unique_generated_presentation_keys_required')
    charts = {k: tile for k, tile in changed.items() if tile is not None and C.presentation(tile)[0] in C.CODE}
    P.need(set(generated) == charts.keys(), 'generated_keys_must_cover_changed_custom_charts')
    lint = C.rules().validate_dashboard_candidate({'queryPresentations': {'data': charts}}, bindings)
    P.need(lint['status'] == 'ready_for_render_check', 'typed_custom_chart_lint_failed')
    binding = {'candidate_sha256': candidate_sha256, 'target': target, 'source': source,
               'operation': build['operation'], 'build_sha256': build_pin['sha256'],
               'payload_sha256': pins['payload']['sha256'], 'expected_sha256': R.hash_json(expected),
               'baseline_sha256': R.hash_json(baseline) if baseline is not None else None}
    evidence_pin = host.publication_evidence(deepcopy(binding))
    proof = R.pinned_doc(root, evidence_pin)
    staged = R.pinned_doc(root, proof['staged'])
    live, live_hash = R.published_state(root, proof['published'])
    P.need(staged.get('phase') == 'candidate' and proof.get('binding') == binding and
           R.identifier(proof.get('approval_reference')) and all(
               d.get('candidate_sha256') == candidate_sha256 and R.identifier(d['target'].get('revision'))
               and all(d['target'].get(k) == target[k] for k in R.TARGET) for d in (staged, live)),
           'exact_staged_and_published_candidate_required')
    _verify_shapes(expected, staged['state'], R)
    _verify_shapes(expected, live['state'], R)
    render = R.sibling('dashboard_render')
    render_inputs = {'custom_chart_checks': proof['custom_chart_checks'], 'readback': proof['published']}
    scope = {'target': live['target'], 'candidate_sha256': candidate_sha256, 'phase': 'published'}
    blockers = []
    evidence = render.Evidence(root)
    for k in generated:
        case = proof['custom_chart_checks'].get(k, {})
        P.need('fixture' in case, 'qualified_custom_chart_render_required')
        fixture = evidence.document(case['fixture'])
        metadata = evidence.document(fixture['field_metadata'])
        model_types = bindings[k]['model_fields']
        P.need(metadata.get('model_ref') == bindings[k]['model_reference'] and all(
            f in metadata['fields'] and C.rules().field_type(metadata['fields'][f]) == C.rules().field_type(model_types[f])
            for f in charts[k]['query']['fields']), 'render_model_field_bindings_differ')
    review = render.CUSTOM.checked(evidence, render_inputs, scope, live['state']['queryPresentations']['data'],
                                   generated, C, blockers)
    P.need(not blockers and len(review) == len(generated), 'qualified_custom_chart_render_required')
    stamp = {'source': source, 'target': target, 'revision': live['target']['revision'],
             'document_sha256': live_hash, 'capture_sha256': pins['source_capture']['sha256'],
             'candidate_sha256': candidate_sha256, 'builder_sha256': version, 'build': build_pin,
             'review': evidence_pin, 'builder_parts': R.builder_parts(), 'structure_sha256': C.structural_digest(live['state'])}
    verification = {**binding, 'proof_sha256': evidence_pin['sha256'], 'published_sha256': live_hash,
                    'revision': stamp['revision'], 'approval_reference': proof['approval_reference']}
    P.need(host.verify_publication(deepcopy(verification)) is True, 'authenticated_publication_required')
    lock = P.no_links(root / 'evidence' / '.dashboard-builds.lock')
    with P.local_file_lock(lock, wait=True, single_link=True):
        R.freeze_check(root, build, build_pin, candidate_sha256)
        R.pinned_doc(root, evidence_pin)
        for pin in [proof['staged'], proof['published'], *evidence.pins.values()]:
            evidence.read(pin)
        records = R.registry(root)
        previous = records.get(key)
        if previous and all(previous.get(k) == v for k, v in stamp.items()) and 'tiles' in previous:
            return {'status': 'already_recorded', 'stamp_sha256': R.hash_json(previous)}
        P.need((R.hash_json(previous) if previous else None) == previous_stamp_sha256, 'concurrent_dashboard_delivery')
        P.need(not any(k != key and (other['target']['origin'], other['target']['document_id']) ==
                       (target['origin'], target['document_id']) for k, other in records.items()), 'target_already_registered')
        if previous:
            P.need(not creating and previous['target'] == target and
                   ((previous['revision'] == baseline['target']['revision'] and
                     previous['document_sha256'] == R.hash_json(before)) or C.isolated_tile_drift(previous, before)),
                   'dashboard_baseline_changed')
            P.need(not restored.intersection(previous.get('tiles', {})), 'externally_removed_presentation')
        revision = baseline['target']['revision'] if baseline else None
        C.check_writes(target, revision, before, proposed, previous)
        C.check_writes(target, revision, before, payload, previous)
        stamp['tiles'] = C.publication_tiles(live['state'], previous, generated, changed, version)
        P.need(all(stamp['tiles'][k]['origin'] == 'generated' and stamp['tiles'][k]['helper_version'] ==
                   C.rules().HELPER_VERSION for k in generated), 'generated_chart_receipt_unverified')
        records[key] = stamp
        R._save(root, records)
    return {'status': 'recorded', 'stamp_sha256': R.hash_json(stamp)}
