"""Bounded, offline A–F checkpoints for cooperating hosts, not an authority service.

The host supplies an already qualified in-process provider with
``verify_choice(binding, receipt_ref) -> authenticated_subject | None``. It must
authenticate an actual user's selection of these exact options in this engagement.
No provider is loaded from requests, paths, environment variables or CLI arguments.
Stored subjects/receipts are never sufficient for the strict host policy.
The explicit conversation-evidence policy records an actual user reply as
workflow evidence only. It does not authenticate a person or grant execution.

Evidence is hash pinned, not semantically authenticated. This module cannot stop
arbitrary file/code edits, qualify a host, certify real access, prove how/when work
was performed, or confer publication, native, rendered or business acceptance.
Candidate and review files must be preserved snapshots, not overwritten in place.
"""
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat

if os.name != 'nt':
    import fcntl

POLICY = 'data-first-v1'
QUALITY_POLICY = 'experience-evidence-v1'
EXPERIENCE_POLICY = 'experience-continuity-v1'
HOST_SELECTION = 'host-verified-v1'
CHAT_SELECTION = 'conversation-evidence-v1'
JOURNAL = 'stage-gates.json'
LOCK = '.stage-gates.lock'
KIND = 'oaa_stage_gate_journal'
STAGES = ('access', 'analysis', 'narrative', 'brief', 'options', 'choice', 'design')
REVIEW_SCOPES = ('security', 'ui_ux', 'product_owner', 'qa')
REVIEW_OUTCOMES = ('resolved', 'changes_requested', 'unobserved')
REVIEW_BASES = ('source', 'rendered', 'native', 'human')
MAX_EVENTS = 256
MAX_JOURNAL_BYTES = 2 * 1024 * 1024
SOURCE_ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = {
    'incremental_policy': {'policy_decision'},
    'selection_policy': {'policy_decision'},
    'access': {'data', 'user_access'},
    'analysis': {'profile', 'queries', 'insights', 'expectations'},
    'narrative': {'narrative', 'traceability', 'refresh'},
    'brief': {'brief'}, 'options': {'comparison'}, 'design': {'design'},
    'review': {'review'},
}
EXTRA = {
    'incremental_policy': {'policy', 'mode', 'expected_tail_sha256'},
    'review_carry_forward': {'scope', 'source_review_sha256', 'iteration_sha256', 'candidate_sha256',
                             'expected_tail_sha256', 'assessed_by'},
    'workflow_requalification': {'expected_tail_sha256', 'previous_start'},
    'selection_policy': {'selection_policy', 'expected_tail_sha256'},
    'access': {'source_scope', 'user_identity'},
    'analysis': {'analyst', 'bi_engineer'},
    'narrative': {'storyteller', 'analyst'}, 'brief': set(),
    'options': {'options'}, 'choice': {'option_id', 'receipt_ref'},
    'design': {'resolved'}, 'candidate': {'iteration_id', 'builders', 'artifacts'},
    'review': {'scope', 'reviewer', 'outcome', 'basis', 'iteration_sha256', 'candidate_sha256'},
}
LIMITS = (
    'Evidence integrity and recorded order only; no semantic/access/chronology authentication.',
    'Conversation choices are agent-attested workflow evidence, not independently authenticated approval.',
    'Strict host choices require a qualified provider; no production provider ships here.',
    'Raw file/code edits outside this API are not constrained.',
    'Review readiness does not authorize publication or certify native/rendered/human acceptance.',
)


def _helpers(P):
    if P is None:
        spec = importlib.util.spec_from_file_location(
            'stage_gate_project_helpers', Path(__file__).with_name('analyst_project.py'))
        P = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(P)
    return P


@lru_cache(maxsize=1)
def _incremental():
    spec = importlib.util.spec_from_file_location('oaa_incremental_review', Path(__file__).with_name('incremental_review.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def _windows():
    return _helpers(None).validation_helper().windows_files()


def _need(ok, code):
    if not ok:
        raise ValueError(code)


def _text(value, limit=4096):
    return type(value) is str and 0 < len(value.strip()) <= limit and not any(ord(c) < 32 for c in value)


def _ident(value):
    return type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value) is not None


def _hash(value):
    return type(value) is str and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def _relative(value):
    _need(_text(value, 1024), 'stage_gate_relative_path_required')
    p = Path(value)
    _need(not p.is_absolute() and '..' not in p.parts and '\\' not in value and
          p.as_posix() == value and value not in {'.', JOURNAL, LOCK} and
          not any(part.startswith('.stage-gates-') for part in p.parts),
          'stage_gate_unsafe_path')
    return value


@contextmanager
def _root_fd(root, P):
    root = P.no_links(root)
    _need(root.is_dir() and root == root.resolve() and not root.resolve().is_relative_to(SOURCE_ROOT),
          'stage_gate_private_engagement_outside_package_required')
    if os.name == 'nt':
        with _windows().pinned_directory(root, private_root=True) as directory:
            yield root, directory
        return
    # Check every ancestor through openat: neither an existing symlink nor a
    # parent swapped to a symlink may redirect evidence or durable state writes.
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in root.parts[1:]:
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = new
        yield root, fd
    finally:
        os.close(fd)


def _read(fd, relative, maximum):
    parts = Path(relative).parts
    _need(parts and not Path(relative).is_absolute() and '..' not in parts and
          '\\' not in relative and Path(relative).as_posix() == relative,
          'stage_gate_unsafe_path')
    if os.name == 'nt':
        return _windows().read(fd, relative, maximum)
    current = os.dup(fd)
    handle = None
    try:
        for part in parts[:-1]:
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = new
        handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        before = os.fstat(handle)
        _need(stat.S_ISREG(before.st_mode) and before.st_size <= maximum,
              'stage_gate_bounded_regular_file_required')
        chunks, total = [], 0
        while True:
            block = os.read(handle, min(65536, maximum + 1 - total))
            if not block:
                break
            chunks.append(block)
            total += len(block)
            _need(total <= maximum, 'stage_gate_file_too_large')
        after = os.fstat(handle)
        _need((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
              (after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'stage_gate_input_changed')
        return b''.join(chunks)
    finally:
        if handle is not None:
            os.close(handle)
        os.close(current)


def _json(raw, P):
    def invalid(_):
        raise ValueError('stage_gate_nonfinite_json')
    try:
        result = json.loads(raw, object_pairs_hook=P.reject_duplicate, parse_constant=invalid)
        P.canonical(result)
        return result
    except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('stage_gate_invalid_json') from exc


def _pin(fd, relative, P):
    _relative(relative)
    data = _read(fd, relative, P.MAX_BYTES)
    _need(bool(data), 'stage_gate_empty_evidence')
    return {'path': relative, 'sha256': P.digest(data), 'bytes': len(data)}


def _pin_shape(value, allow_empty=False):
    _need(type(value) is dict and set(value) == {'path', 'sha256', 'bytes'}, 'stage_gate_invalid_pin')
    _relative(value['path'])
    _need(_hash(value['sha256']) and type(value['bytes']) is int and
          (0 if allow_empty else 1) <= value['bytes'] <= 10 * 1024 * 1024, 'stage_gate_invalid_pin')


def _pins(payload):
    result = list(payload.get('evidence', {}).values())
    result.extend(payload.get('discovery_dependencies', []))
    result.extend(payload.get('experience_dependencies', []))
    result.extend(payload.get('startup_dependencies', []))
    result.extend(payload.get('migration_dependencies', []))
    result.extend(option['evidence'] for option in payload.get('options', []))
    result.extend(payload.get('artifacts', []))
    if 'review_manifest' in payload:
        result.append(payload['review_manifest'])
        result.extend({k: d[k] for k in ('path', 'sha256', 'bytes')} for d in payload['review_dependencies'])
    if payload.get('selected_intent') is not None:
        result.append(payload['selected_intent'])
    return result


def _fresh(fd, event, P):
    try:
        return all(_pin(fd, pin['path'], P) == pin for pin in _pins(event['payload']))
    except (ValueError, OSError):
        return False


def _workflow_fresh(root, event, P, *, contexts=None, workflow=None, snapshot=None, incremental=False,
                    candidate_drift=()):
    """Compare phase-relevant startup/ownership bytes, not self-attested authority."""
    if 'workflow_quality_policy' not in event['payload']:
        return True  # historical events remain readable without invented startup
    try:
        workflow = workflow or P.routing_helper('delivery_workflow')
        action = 'review' if event['stage'] == 'review_carry_forward' else event['stage']
        expected = (contexts or {}).get(event['sha256'], event['payload']['workflow_context'])
        check = workflow.phase_check(root, action, _snapshot=snapshot, _recorded_context=expected)
        # A read-only inspection can still verify upstream events when the only
        # failed phase check is the separately identified working candidate.
        upstream_only = (bool(candidate_drift) and action in STAGES and action != 'design' and snapshot is not None
                         and check['findings'] == ['selected_intent_inconsistent']
                         and snapshot['state'].get('integrity_issue') == 'dependency_pins'
                         and set(snapshot['state']['stale_paths']) == set(candidate_drift))
        return (check['status'] == 'ready' or upstream_only) and (check['context'] == expected or
            incremental and action in STAGES and workflow.semantic_phase_context(check['context']) ==
            workflow.semantic_phase_context(expected))
    except (ValueError, OSError, KeyError, TypeError):
        return False


def _context(root, fd, P, *, changed_candidates=None):
    project = _json(_read(fd, 'project.json', P.MAX_BYTES), P)
    _need(type(project) is dict and project.get('kind') == 'omni_analyst_project' and
          type(project.get('schema_version')) is int and project['schema_version'] == 1 and
          _text(project.get('id'), 256) and project.get('mode') in {'net-new', 'migration', 'enhancement'},
          'stage_gate_invalid_project')
    if 'migration_treatment' in project:
        _need(project['mode'] == 'migration' and project['migration_treatment'] in {'pending', 'preserve', 'redesign'},
              'stage_gate_invalid_migration_treatment')
    try:
        decision = _read(fd, P.TREATMENT_RECORD, P.MAX_BYTES)
    except FileNotFoundError:
        pass
    else:
        P.apply_migration_treatment(project, _json(decision, P))
    if 'migration_route' in project or 'workbook' in project.get('surfaces', []) or os.path.lexists(root / 'contracts/migration-route.json'):
        P.routing_helper('migration_route').validate(root, project)
    policy = project.get('stage_gate_policy')
    _need('stage_gate_policy' not in project or policy == POLICY, 'stage_gate_unknown_policy')
    _need('workflow_quality_policy' not in project or project['workflow_quality_policy'] == QUALITY_POLICY,
          'stage_gate_unknown_quality_policy')
    _need('experience_intent_policy' not in project or project['experience_intent_policy'] == EXPERIENCE_POLICY,
          'stage_gate_unknown_experience_policy')
    required = project['mode'] == 'net-new' or policy == POLICY
    selected = project.get('design_intent')
    selected_dependencies = []
    if selected is not None:
        _pin_shape(selected)
        raw = _read(fd, selected['path'], P.MAX_BYTES)
        _need(P.digest(raw) == selected['sha256'] and len(raw) == selected['bytes'],
              'stage_gate_selected_intent_changed')
        record = _json(raw, P)
        _need(type(record) is dict and type(record.get('spec')) is dict, 'stage_gate_invalid_intent')
        # The selected record is immutable, but its referenced design, brand,
        # assets, requirements and original spec can change independently. Check
        # the exact saved dependency manifest without treating unresolved product
        # decisions or missing functional selections as an integrity failure.
        pins = record.get('pins')
        _need(type(pins) is list and len(pins) <= 256 and 'spec_file' in record,
              'stage_gate_invalid_selected_dependency_manifest')
        for expected in [*pins, record['spec_file']]:
            _pin_shape(expected, allow_empty=True)
            selected_dependencies.append(expected)
        _need([pin['path'] for pin in pins] == P.intent_helper().references(record['spec']),
              'stage_gate_selected_dependency_manifest_mismatch')
        spec = record['spec']
    else:
        draft = project.get('design_intent_draft')
        spec = _json(_read(fd, _relative(draft), P.MAX_BYTES), P) if draft else {}
        _need(type(spec) is dict, 'stage_gate_invalid_intent')
    if 'product' in spec:
        product = spec['product']
        _need(type(product) is dict and product.get('scope') in
              {'new_experience', 'material_redesign', 'migration', 'focused_repair'}, 'stage_gate_invalid_product_scope')
        required = required or product['scope'] in {'new_experience', 'material_redesign'}
    try:
        journal = _json(_read(fd, JOURNAL, MAX_JOURNAL_BYTES), P)
        required = True  # deleting a scope annotation never disables an existing lifecycle
    except FileNotFoundError:
        journal = {'schema_version': 1, 'kind': KIND, 'project_id': project['id'],
                   'engagement': str(root), 'events': []}
    if required:
        changed = []
        for expected in selected_dependencies:
            data = _read(fd, expected['path'], P.MAX_BYTES)
            if len(data) != expected['bytes'] or P.digest(data) != expected['sha256']:
                _need(changed_candidates is not None, 'stage_gate_selected_dependency_changed')
                changed.append(expected['path'])
        if changed:
            # A file that also defines requirements, branding or another input
            # cannot be treated as an isolated edit to the implementation.
            inputs = {record['spec_file']['path'], *P.intent_helper().references(spec, include_candidates=False)}
            _need(inputs.isdisjoint(changed), 'stage_gate_selected_dependency_changed')
            changed_candidates.extend(changed)
    # Genuine pre-policy work keeps role-scoped intent checks. A stale visual
    # contract cannot turn unrelated legacy source investigation into a new
    # product lifecycle. Net-new scope or any retained journal always stays gated.
    return project, required, journal


def _current_spec(fd, project, P):
    """Read the current canonical working spec; _context verifies selected pins."""
    selected = project.get('design_intent')
    if selected:
        return _json(_read(fd, selected['path'], P.MAX_BYTES), P)['spec']
    return _json(_read(fd, _relative(project['design_intent_draft']), P.MAX_BYTES), P)


def _discovery_snapshot(fd, project, payload, P, *, current=True):
    """Validate D's immutable spec and source dependencies, not user authenticity."""
    spec = _json(_read(fd, payload['evidence']['intent']['path'], P.MAX_BYTES), P)
    P.intent_helper().validate(spec, project)
    helper = P.routing_helper('product_intent')
    context = helper.visual_context(spec)
    _need(context is not None, 'stage_gate_visual_discovery_required')
    refresh_required = payload.get('data_refresh_version') == 1
    experience_required = payload.get('experience_intent_version') == 1
    if experience_required:
        _need(helper.experience_report(spec)['status'] == 'ready', 'stage_gate_experience_intent_required')
    if refresh_required:
        _need(helper.refresh_context(spec) is not None, 'stage_gate_data_refresh_interview_required')
    quality_required = project.get('workflow_quality_policy') == QUALITY_POLICY
    if quality_required:
        _need(helper.quality_check(spec)['status'] == 'ready', 'stage_gate_experience_quality_required')
    paths = sorted(spec['product']['note_paths'])
    inventory = spec['product'].get('source_inventory_path')
    if inventory:
        paths = sorted(set([*paths, inventory]))
    if 'discovery_dependencies' in payload:
        _need([p['path'] for p in payload['discovery_dependencies']] == paths,
              'stage_gate_discovery_dependency_manifest_mismatch')
    if current:
        live = _current_spec(fd, project, P)
        P.intent_helper().validate(live, project)
        _need(helper.visual_context(live) == context and
              live['product']['scope'] == spec['product']['scope'] and
              live['product'].get('source_inventory_path') == inventory,
              'stage_gate_visual_discovery_changed_reopen_brief')
        if quality_required:
            _need(helper.quality_context(live) == helper.quality_context(spec),
                  'stage_gate_experience_quality_changed_reopen_brief')
        if refresh_required:
            _need(helper.refresh_context(live) == helper.refresh_context(spec),
                  'stage_gate_data_refresh_changed_reopen_brief')
        if experience_required:
            _need(helper.experience_context(live) == helper.experience_context(spec),
                  'stage_gate_experience_intent_changed_reopen_brief')
    return helper.visual_report(spec), paths


def _concept_inputs(root, fd, project, options, P, *, source_baseline=None):
    """Shared source checks for pre-review dispatch and the recorded options gate."""
    helper = P.routing_helper('product_intent')
    spec = _current_spec(fd, project, P)
    results, visuals, dependencies = [], [], {}
    for option in options:
        path = option['evidence']['path']
        result = (helper.validate_concept(root, path, spec, P, source_baseline=source_baseline) if source_baseline
                  else helper.validate_concept(root, path, spec, P))
        metadata = result['metadata']
        if project.get('app_release_policy') == 'candidate-release-v1':
            surfaces = metadata.get('surface_metadata', [metadata])
            _need(all(m.get('action_sequence') for m in surfaces if m['surface'] == 'app'),
                  'stage_gate_concept_first_view_and_result_required')
        _need(metadata['option_id'] == option['id'], 'stage_gate_concept_option_id_mismatch')
        results.append(metadata)
        visuals.append(set(metadata['representative_artifact_sha256s']))
        for pin in result['dependencies']:
            _pin_shape(pin)
            _need(_pin(fd, pin['path'], P) == pin, 'stage_gate_concept_dependency_changed')
            _need(pin['path'] not in dependencies or dependencies[pin['path']] == pin,
                  'stage_gate_conflicting_concept_dependency')
            dependencies[pin['path']] = pin
    normalize = lambda value: ' '.join(value.casefold().split())
    _need(all(visuals) and all(not visuals[i] & visuals[j] for i in range(3) for j in range(i)),
          'stage_gate_three_distinct_representative_artifacts_required')
    _need(len({normalize(r['analytical_scope']) for r in results}) == 1,
          'stage_gate_comparable_concept_scope_required')
    _need(len({(normalize(r['structure']), normalize(r['primary_interaction'])) for r in results}) == 3,
          'stage_gate_distinct_product_structures_required')
    return spec, results, dependencies


def concept_preflight(root, request, P=None):
    """Prepare a small reviewer packet from the current analytical and design evidence."""
    P = _helpers(P)
    _need(type(request) is dict and set(request) <= {'options', 'claims', 'source_baseline'} and
          ('options' in request or not request), 'stage_gate_concept_preflight_request_invalid')
    gate = P.stage_require(root, 'options')
    with _root_fd(root, P) as (root, fd):
        project, _, journal = _context(root, fd, P)
        state = _replay(root, project, journal, P)
        _need(gate['tail_sha256'] == state['tail'], 'stage_gate_evidence_changed_during_preflight')
        sources = {stage: state['current'][stage]['payload']['evidence'] for stage in ('analysis', 'narrative', 'brief')}
        packet = {'tail_sha256': state['tail'], 'analytical_and_design_evidence': sources,
                  'creative_review_complete': False, 'rendered_verified': False, 'choice_recorded': False}
        if project.get('migration_treatment') == 'preserve':
            _need(not request, 'stage_gate_faithful_migration_requires_source_baseline')
            return {**packet, 'status': 'prepare_source_baseline'}
        if not request:
            return {**packet, 'status': 'concept_inputs_ready'}
        # Validate the ordinary options request shape without creating an event.
        _payload_shape('options', {'options': request['options'], 'evidence': {'comparison': 'evidence/pending.json'}}, saved=False)
        options = [dict(o, evidence=_pin(fd, o['evidence'], P)) for o in request['options']]
        source = None
        if project.get('migration_treatment') == 'redesign':
            _need('source_baseline' in request, 'stage_gate_migration_baseline_required')
            evidence = {'source_baseline': _pin(fd, request['source_baseline'], P)}
            source = _migration_baseline(root, fd, project, {'evidence': evidence}, P)
        else:
            _need('source_baseline' not in request, 'stage_gate_unexpected_migration_baseline')
        _, concepts, _ = _concept_inputs(root, fd, project, options, P, source_baseline=source)
        proofs = request.get('claims', [])
        _need(type(proofs) is list and len(proofs) <= 128, 'stage_gate_invalid_concept_claims')
        labels = {c['option_id']: {s for surface in c.get('surface_metadata', [c])
                                  for s in surface['representative_labels']} for c in concepts}
        for row in proofs:
            _need(type(row) is dict and set(row) == {'option_id', 'label', 'evidence_role', 'excerpt'}
                  and _ident(row['option_id']) and _text(row['label'], 512)
                  and row['label'] in labels.get(row['option_id'], ()) and _text(row['excerpt'])
                  and row['evidence_role'] in ('expectations', 'insights', 'profile', 'queries'),
                  'stage_gate_concept_claim_or_label_missing')
            pin = sources['analysis'][row['evidence_role']]
            raw = _read(fd, pin['path'], P.MAX_BYTES)
            _need(P.digest(raw) == pin['sha256'] and row['excerpt'].encode() in raw,
                  'stage_gate_concept_claim_excerpt_missing')
        return {**packet, 'status': 'ready_for_creative_review', 'linked_claim_count': len(proofs), 'concepts': [
                    {'id': o['id'], 'manifest': o['evidence'], 'visuals': c['representative_artifacts'],
                     'scope': c['analytical_scope'], 'structure': c['structure'], 'interaction': c['primary_interaction']}
                    for o, c in zip(options, concepts)]}


def _offered_ids(payload):
    if payload.get('migration_treatment') == 'preserve':
        return ['source-baseline']
    return [option['id'] for option in payload['options']]


def _migration_baseline(root, fd, project, payload, P):
    pin = payload['evidence']['source_baseline']
    result = P.routing_helper('migration_fidelity').baseline(root, pin['path'], visual=P.is_preserve_dashboard(project))
    _need(pin in result['pins'] and all(_pin(fd, d['path'], P) == d for d in result['pins']),
          'stage_gate_source_baseline_changed')
    return dict(result, source_baseline_path=pin['path'], migration_treatment=project['migration_treatment'])


def _experience_options(root, fd, project, payload, P, *, source_baseline=None):
    if payload.get('migration_treatment') == 'preserve':
        return []
    if payload.get('migration_treatment') == 'redesign' and source_baseline is None:
        source_baseline = _migration_baseline(root, fd, project, payload, P)
    spec, results, dependencies = _concept_inputs(root, fd, project, payload['options'], P,
                                                  source_baseline=source_baseline)
    for pin in P.routing_helper('experience_review').comparison(
            root, payload['evidence']['comparison']['path'], payload['options'], results, spec, P,
            expected_reviewer=payload.get('workflow_context', {}).get('responsibilities', {}).get('creative_review', {}).get('worker')):
        _need(_pin(fd, pin['path'], P) == pin, 'stage_gate_comparison_changed')
        dependencies[pin['path']] = pin
    return [dependencies[path] for path in sorted(dependencies)]


def review_requests(root, P=None):
    """Blank reviewer-owned returns for the current frozen candidate and remaining scopes."""
    P = _helpers(P)
    report = P.stage_require(root, 'review')
    candidate = report['candidate']
    root, project = P.load_project(root)
    additional = {}
    if project.get('migration_route', {}).get('express'):
        additional['sigma_coverage'] = None
        if project['surfaces'] == ['workbook']:
            additional['workbook_observations'] = None
    _need(candidate is not None, 'stage_gate_candidate_required')
    pending = report['host_checkpoint']['pending_review_scopes']
    result = {'candidate_sha256': report['candidate_sha256'], 'requests': [
        {'stage': 'review', 'scope': scope, 'iteration_sha256': candidate['event_sha256'],
         'candidate_sha256': report['candidate_sha256'], 'reviewer': None, 'outcome': None,
         'basis': None, 'evidence': ({'review': None, 'migration_observations': None, **additional}
              if scope == 'qa' and report.get('migration_treatment') else {'review': None})}
        for scope in pending]}
    if project['mode'] == 'net-new' and pending:
        with _root_fd(root, P) as (_, fd):
            spec = _current_spec(fd, project, P)
        result['brief'] = P.routing_helper('review_brief').build(
            root, spec, candidate, P, REVIEW_OUTCOMES, REVIEW_BASES)
        result['brief']['observations_needed'] = {
            key: {'basis': report['reviews'][key]['basis'], 'prior_review': report['reviews'][key]['evidence']['review']}
            for key in report.get('review_gaps', ())}
    return result


def review_preflight(root, request, P=None):
    """Read-only feedback for one review. Record always checks the current state again."""
    P = _helpers(P)
    root, project = P.load_project(root)
    _need(project['mode'] == 'net-new', 'review_preflight_requires_new_build')
    report = P.stage_require(root, 'review')
    _need(report['status'] == 'incomplete' or report['release_ready'], 'stage_gate_review_not_current')
    with _root_fd(root, P) as (_, fd):
        spec = _current_spec(fd, project, P)
        return P.routing_helper('review_brief').preflight(
            root, spec, report, request, P, P.routing_helper('stage_gates'), fd)


def _refresh_handoff(fd, project, payload, P):
    """Preserve an adopted refresh decision independently of quality-policy age."""
    spec = _current_spec(fd, project, P)
    helper = P.routing_helper('product_intent')
    if helper.refresh_context(spec) is None:
        return  # Unadopted historical designs need no new interview.
    path = payload['evidence']['design']['path']
    app_designs = {s.get('design_path') for s in spec['selections'] if s['surface'] == 'app'}
    _need(app_designs == {path}, 'stage_gate_refresh_handoff_must_match_app_design')
    helper.validate_refresh_handoff(_json(_read(fd, path, P.MAX_BYTES), P), spec)


def _experience_handoff(root, fd, project, payload, state, P):
    """Keep the selected proposal and resolved design tied to the actual choice."""
    _need(project.get('design_intent') is not None, 'stage_gate_selected_intent_required')
    spec = _current_spec(fd, project, P)
    path = payload['evidence']['design']['path']
    selected_designs = {s.get('design_path') for s in spec['selections']}
    _need(selected_designs == {path}, 'stage_gate_handoff_must_cover_all_selected_surfaces')
    offer = state['current']['options']['payload']
    treatment = offer.get('migration_treatment')
    source = _migration_baseline(root, fd, project, offer, P) if treatment else None
    handoff = P.routing_helper('product_intent').validate_handoff
    result = handoff(root, path, spec, P, source_baseline=source) if source else handoff(root, path, spec, P)
    if source:
        _need(result['metadata'].get('source_baseline_sha256') == offer['baseline_sha256'] and
              result['metadata'].get('source_baseline_path') == source['source_baseline_path'],
              'stage_gate_handoff_must_match_source_baseline')
    choice = state['current']['choice']['payload']['option_id']
    if treatment == 'preserve':
        selected = offer['evidence']['source_baseline']
    else:
        selected = next(o['evidence'] for o in offer['options'] if o['id'] == choice)
        _need(result['metadata']['option_id'] == choice and
              result['metadata']['concept_manifest_path'] == selected['path'],
              'stage_gate_handoff_must_match_selected_concept')
    design = _json(_read(fd, path, P.MAX_BYTES), P)
    adjustments = design['experience_handoff'].get('selection_adjustments')
    if adjustments is not None:
        _need(type(adjustments) is dict and set(adjustments) == {'response_path', 'elements'},
              'stage_gate_selection_adjustments_invalid')
        response = state['current']['choice']['payload'].get('evidence', {}).get('user_response')
        _need(response is not None and adjustments['response_path'] == response['path'],
              'stage_gate_adjustments_need_actual_choice_response')
        rows = adjustments['elements']
        _need(type(rows) is list and 0 < len(rows) <= 16, 'stage_gate_adjustments_elements_required')
        _need(treatment != 'preserve', 'stage_gate_concept_adjustments_require_design_options')
        option_ids = set(_offered_ids(offer))
        journey_ids = {j['id'] for j in design['journeys']}
        for row in rows:
            _need(type(row) is dict and set(row) == {'option_id', 'source_locator', 'application', 'journey_ids'}
                  and row['option_id'] in option_ids and _text(row['source_locator']) and _text(row['application'])
                  and type(row['journey_ids']) is list and bool(row['journey_ids'])
                  and all(type(j) is str and j in journey_ids for j in row['journey_ids']),
                  'stage_gate_adjustment_must_trace_option_to_journey')
    dependencies = {}
    for pin in result['dependencies']:
        _pin_shape(pin)
        _need(_pin(fd, pin['path'], P) == pin, 'stage_gate_handoff_dependency_changed')
        _need(pin['path'] not in dependencies or dependencies[pin['path']] == pin,
              'stage_gate_conflicting_handoff_dependency')
        dependencies[pin['path']] = pin
    _need(dependencies.get(selected['path']) == selected,
          'stage_gate_handoff_concept_binding_changed')
    return [dependencies[path] for path in sorted(dependencies)]



def _stage_prefix(names):
    return bool(names) and set(names) == set(STAGES[:len(names)])


def _same_startup_source(old, new):
    revision = old.get('git', {}).get('head')
    before, after = old.get('source_expectation', {}), new.get('source_expectation', {})
    return (isinstance(revision, str) and re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', revision)
            and revision == new.get('git', {}).get('head')
            and all(before.get(k) == after.get(k) for k in ('kind', 'revision', 'manifest_sha256'))
            and all(old.get(k) == new.get(k) for k in
                    ('package_files', 'source_mode', 'host', 'entrypoint', 'execution_path'))
            and old.get('brief_pins') == new.get('brief_pins'))


def _requalification(root, fd, project, request, state, P, provider):
    """Requalify exact prior A–E events after a truthful source startup, never F."""
    _need(request['expected_tail_sha256'] == state['tail'], 'stage_gate_requalification_tail_mismatch')
    current = state['current']
    _need(_stage_prefix(current) and all(_fresh(fd, event, P) for event in current.values()),
          'stage_gate_requalification_current_evidence_required')
    _need(all(event['payload'].get('workflow_quality_policy') == QUALITY_POLICY for event in current.values()),
          'stage_gate_requalification_prior_quality_context_required')
    _need('design' not in current or current['design']['payload']['selected_intent'] == project.get('design_intent'),
          'stage_gate_requalification_selected_intent_changed')
    workflow = P.routing_helper('delivery_workflow')
    run, pointer = workflow.active_run(root, project)
    _need(run.get('previous_start') == request['previous_start'], 'stage_gate_requalification_previous_start_mismatch')
    dependencies, visited = {}, set()
    while pointer is not None:
        _need(type(pointer) is dict and set(pointer) == {'path', 'sha256'} and
              pointer['path'] not in visited and len(visited) < 64, 'stage_gate_requalification_startup_chain_invalid')
        pin = _pin(fd, pointer['path'], P)
        _need(pin['sha256'] == pointer['sha256'], 'stage_gate_requalification_startup_changed')
        dependencies[pin['path']] = pin
        visited.add(pin['path'])
        retained = _json(_read(fd, pin['path'], P.MAX_BYTES), P)
        if len(current) < len(STAGES) and pointer == request['previous_start']:
            _need(_same_startup_source(retained, run), 'stage_gate_prefix_source_changed')
        brief = _pin(fd, retained['brief_retained'], P)
        dependencies[brief['path']] = brief
        pointer = retained.get('previous_start')
    if 'brief' in current:
        _discovery_snapshot(fd, project, current['brief']['payload'], P)
    if 'options' in current:
        offer = current['options']['payload']
        _need(offer.get('migration_treatment') == project.get('migration_treatment'),
              'stage_gate_migration_treatment_changed')
        _need(_experience_options(root, fd, project, offer, P) ==
              offer.get('experience_dependencies', []), 'stage_gate_requalification_options_changed')
    if 'design' in current:
        _need(_experience_handoff(root, fd, project, current['design']['payload'], state, P) ==
              current['design']['payload']['experience_dependencies'], 'stage_gate_requalification_handoff_changed')
    choice = current.get('choice', {}).get('payload')
    if state['selection_policy'] is not None:
        _need(_fresh(fd, state['selection_policy'], P), 'stage_gate_stale_selection_policy')
        if choice is not None:
            _conversation_response(fd, choice, P)
    elif choice is not None:
        subject = _subject(provider, _binding(root, project, current['options'], choice['option_id']), choice['receipt_ref'])
        _need(subject is not None and subject == choice['subject'], 'stage_gate_trusted_choice_unverified')
    contexts = {}
    for stage, event in current.items():
        previous_context = state['requalified_contexts'].get(event['sha256'], event['payload']['workflow_context'])
        if len(current) < len(STAGES):
            _need(previous_context.get('run') == request['previous_start'], 'stage_gate_prefix_startup_changed')
        contexts[stage] = {'event_sha256': event['sha256'],
                          'workflow_context': workflow.requalify_context(root, previous_context, stage)}
    return dict(request, workflow_quality_policy=QUALITY_POLICY, phase_contexts=contexts,
                startup_dependencies=[dependencies[p] for p in sorted(dependencies)])


def _payload_shape(stage, payload, saved=True):
    if stage == 'review_carry_forward':
        expected = set(EXTRA[stage])
        if saved:
            expected.update({'reviewer', 'outcome', 'basis', 'evidence', 'origin_review_sha256', 'proof_sha256',
                             'request_sha256'})
            if 'workflow_quality_policy' in payload:
                expected.update({'workflow_quality_policy', 'workflow_context'})
            original = {k: payload[k] for k in EXTRA['review'] | {'evidence'}}
            if 'experience_dependencies' in payload:
                expected.add('experience_dependencies')
                original['experience_dependencies'] = payload['experience_dependencies']
            if 'workflow_quality_policy' in payload:
                original.update({k: payload[k] for k in ('workflow_quality_policy', 'workflow_context')})
            if 'app_release_policy' in payload:
                expected.add('app_release_policy')
                original['app_release_policy'] = payload['app_release_policy']
            _payload_shape('review', original)
            _need(all(_hash(payload[k]) for k in ('origin_review_sha256', 'proof_sha256', 'request_sha256')),
                  'stage_gate_invalid_carry_provenance')
        _need(set(payload) == expected and payload['scope'] in REVIEW_SCOPES and
              all(_hash(payload[k]) for k in ('source_review_sha256', 'iteration_sha256', 'candidate_sha256',
                                              'expected_tail_sha256')) and _text(payload['assessed_by'], 256),
              'stage_gate_invalid_carry_fields')
        return
    if stage == 'workflow_requalification':
        expected = set(EXTRA[stage])
        if saved:
            expected.update({'workflow_quality_policy', 'phase_contexts', 'startup_dependencies'})
        _need(type(payload) is dict and set(payload) == expected, 'stage_gate_invalid_requalification_fields')
        pointer = payload['previous_start']
        _need(_hash(payload['expected_tail_sha256']) and type(pointer) is dict and
              set(pointer) == {'path', 'sha256'} and _hash(pointer['sha256']), 'stage_gate_invalid_requalification')
        _relative(pointer['path'])
        if saved:
            _need(payload['workflow_quality_policy'] == QUALITY_POLICY and
                  type(payload['phase_contexts']) is dict and _stage_prefix(payload['phase_contexts']),
                  'stage_gate_invalid_requalification_contexts')
            for value in payload['phase_contexts'].values():
                _need(type(value) is dict and set(value) == {'event_sha256', 'workflow_context'} and
                      _hash(value['event_sha256']) and type(value['workflow_context']) is dict and
                      bool(value['workflow_context']), 'stage_gate_invalid_requalification_context')
            pins = payload['startup_dependencies']
            _need(type(pins) is list and 2 <= len(pins) <= 128, 'stage_gate_requalification_startups_required')
            for pin in pins:
                _pin_shape(pin)
            _need([p['path'] for p in pins] == sorted({p['path'] for p in pins}),
                  'stage_gate_duplicate_startup_dependency')
        return
    expected = set(EXTRA[stage]) | ({'evidence'} if stage in EVIDENCE else set())
    if stage == 'incremental_policy':
        if saved:
            expected.add('request_sha256')
        _need(payload.get('policy') == 'incremental-review-v1' and payload.get('mode') in {'observe', 'enforce'} and
              _hash(payload.get('expected_tail_sha256')), 'stage_gate_invalid_incremental_policy')
        if saved:
            _need(_hash(payload.get('request_sha256')), 'stage_gate_invalid_request_digest')
    treatment = payload.get('migration_treatment')
    if 'migration_treatment' in payload:
        _need(stage == 'options' and treatment in {'preserve', 'redesign'}, 'stage_gate_invalid_migration_treatment')
        expected.add('migration_treatment')
        if treatment == 'preserve':
            expected.remove('options')
        if saved:
            expected.add('baseline_sha256')
            _need(_hash(payload.get('baseline_sha256')), 'stage_gate_migration_baseline_required')
            if 'source_dashboard_ids' in payload:
                expected.add('source_dashboard_ids')
                ids = payload['source_dashboard_ids']
                _need(treatment == 'preserve' and type(ids) is list and 0 < len(ids) <= 1024 and
                      all(_text(i, 1024) for i in ids) and ids == sorted(set(ids)), 'stage_gate_dashboard_scope_invalid')
            if 'visual_sources' in payload:
                expected.add('visual_sources')
                visual = payload['visual_sources']
                _need(treatment == 'preserve' and type(visual) is dict and 0 < len(visual) <= 1024,
                      'stage_gate_invalid_dashboard_visual_scope')
                for identity, item in visual.items():
                    _need(_text(identity, 1024) and type(item) is dict and _hash(item.get('capture_sha256'))
                          and type(item.get('element_ids')) is list and item['element_ids']
                          and all(_text(key) for key in item['element_ids'])
                          and item['element_ids'] == sorted(set(item['element_ids'])),
                          'stage_gate_invalid_dashboard_visual_scope')
    qa = stage == 'review' and payload.get('scope') == 'qa'
    if saved and 'migration_parity' in payload:
        expected.add('migration_parity')
        if 'dashboard_delivery' in payload:
            expected.add('dashboard_delivery')
            delivery = payload['dashboard_delivery']
            _need(type(delivery) is list and all(k in ('png', 'pdf', 'scheduled_png', 'scheduled_pdf')
                                                 for k in delivery) and delivery == sorted(set(delivery)),
                  'stage_gate_invalid_dashboard_delivery')
        _need(qa and payload['migration_parity'] in {'matched', 'partial'}, 'stage_gate_invalid_migration_parity')
    if saved and (treatment or 'migration_parity' in payload):
        expected.add('migration_dependencies')
        pins = payload.get('migration_dependencies')
        _need(type(pins) is list and 0 < len(pins) <= 1024, 'stage_gate_migration_evidence_required')
        for pin in pins:
            _pin_shape(pin)
        _need(len({pin['path'] for pin in pins}) == len(pins), 'stage_gate_duplicate_migration_dependency')
    discovery = stage == 'brief' and 'discovery_version' in payload
    if discovery:
        expected.add('discovery_version')
        if saved:
            expected.add('discovery_dependencies')
    if saved and 'data_refresh_version' in payload:
        expected.add('data_refresh_version')
        _need(discovery and type(payload['data_refresh_version']) is int
              and payload['data_refresh_version'] == 1, 'stage_gate_invalid_data_refresh_version')
    if saved and 'experience_intent_version' in payload:
        expected.add('experience_intent_version')
        _need(discovery and type(payload['experience_intent_version']) is int
              and payload['experience_intent_version'] == 1, 'stage_gate_invalid_experience_intent_version')
    conversation = stage == 'choice' and payload.get('basis') == 'conversation_evidence'
    if conversation:
        expected = {'basis', 'option_id', 'expected_binding', 'evidence'}
    elif saved and stage == 'choice':
        expected.add('subject')
    if saved and stage == 'design':
        expected.add('selected_intent')
    if saved and stage == 'candidate':
        expected.update({'prior_iteration_sha256', 'prior_reviews_sha256', 'candidate_sha256'})
        if 'native_create_preflight' in payload:
            expected.add('native_create_preflight')
            receipt = payload['native_create_preflight']
            if receipt is not None:
                _need(type(receipt) is dict and set(receipt) == {'html', 'spec', 'request_sha256'}
                      and _hash(receipt['request_sha256']), 'stage_gate_invalid_native_preflight')
                _relative(receipt['html'])
                _relative(receipt['spec'])
    if stage == 'candidate' and 'review_manifest' in payload:
        expected.add('review_manifest')
        if saved:
            expected.update({'review_dependencies', 'review_context'})
            _pin_shape(payload['review_manifest'])
            _need(type(payload['review_context']) is dict, 'stage_gate_invalid_review_context')
            _incremental().validate_dependencies(payload['review_dependencies'],
                type('Shape', (), {'_ident': staticmethod(_ident), '_pin_shape': staticmethod(_pin_shape)}))
        else:
            _relative(payload['review_manifest'])
    if saved and 'workflow_quality_policy' in payload:
        expected.update({'workflow_quality_policy', 'workflow_context'})
        _need(stage not in {'selection_policy', 'incremental_policy'} and payload['workflow_quality_policy'] == QUALITY_POLICY and
              type(payload.get('workflow_context')) is dict and bool(payload['workflow_context']),
              'stage_gate_invalid_workflow_context')
    if saved and 'experience_dependencies' in payload:
        expected.add('experience_dependencies')
        dependencies = payload['experience_dependencies']
        _need(stage in {'options', 'design', 'review'} and payload.get('workflow_quality_policy') == QUALITY_POLICY and
              type(dependencies) is list and 0 < len(dependencies) <= 256,
              'stage_gate_invalid_experience_dependencies')
        for pin in dependencies:
            _pin_shape(pin)
        _need([p['path'] for p in dependencies] == sorted({p['path'] for p in dependencies}),
              'stage_gate_duplicate_experience_dependencies')
    if saved and 'app_release_policy' in payload:
        expected.add('app_release_policy')
        _need(payload['app_release_policy'] == 'candidate-release-v1' and
              stage in set(STAGES) | {'candidate', 'review', 'review_carry_forward'},
              'stage_gate_invalid_app_release_policy')
    _need(type(payload) is dict and set(payload) == expected, 'stage_gate_invalid_' + stage + '_fields')
    if discovery:
        _need(type(payload['discovery_version']) is int and payload['discovery_version'] == 1,
              'stage_gate_unknown_discovery_version')
        if saved:
            dependencies = payload['discovery_dependencies']
            _need(type(dependencies) is list and 0 < len(dependencies) <= 33,
                  'stage_gate_discovery_dependencies_required')
            for pin in dependencies:
                _pin_shape(pin)
            paths = [p['path'] for p in dependencies]
            _need(paths == sorted(set(paths)), 'stage_gate_duplicate_discovery_dependency')
    if stage == 'selection_policy':
        _need(payload['selection_policy'] == CHAT_SELECTION and _hash(payload['expected_tail_sha256']),
              'stage_gate_invalid_selection_policy')
    if conversation:
        _need(type(payload['evidence']) is dict and set(payload['evidence']) == {'user_response'},
              'stage_gate_user_response_required')
        value = payload['evidence']['user_response']
        _pin_shape(value) if saved else _relative(value)
        _need(type(payload['expected_binding']) is dict, 'stage_gate_expected_choice_binding_required')
    if stage in EVIDENCE:
        evidence = payload['evidence']
        expected_evidence = {'brief', 'intent'} if discovery else EVIDENCE[stage]
        if treatment == 'preserve':
            expected_evidence = {'source_baseline'}
        elif treatment == 'redesign':
            expected_evidence = {'source_baseline', 'comparison'}
        elif qa and type(evidence) is dict and 'migration_observations' in evidence:
            expected_evidence = {'review', 'migration_observations'}
            expected_evidence.update({'sigma_coverage', 'workbook_observations'} & evidence.keys())
        _need(type(evidence) is dict and set(evidence) == expected_evidence, 'stage_gate_' + stage + '_evidence_required')
        for value in evidence.values():
            _pin_shape(value) if saved else _relative(value)
    for key in {'source_scope', 'user_identity', 'analyst', 'bi_engineer', 'storyteller',
                'receipt_ref', 'subject', 'reviewer'} & set(payload):
        _need(_text(payload[key]), 'stage_gate_invalid_' + key)
    if stage == 'options' and treatment != 'preserve':
        options = payload['options']
        _need(type(options) is list and len(options) == 3, 'stage_gate_exactly_three_options_required')
        for option in options:
            _need(type(option) is dict and set(option) == {'id', 'thesis', 'evidence'} and
                  _ident(option['id']) and _text(option['thesis']), 'stage_gate_invalid_option')
            _pin_shape(option['evidence']) if saved else _relative(option['evidence'])
        _need(len({o['id'] for o in options}) == 3 and
              len({' '.join(o['thesis'].casefold().split()) for o in options}) == 3,
              'stage_gate_distinct_options_required')
        if saved:
            _need(len({o['evidence']['sha256'] for o in options}) == 3,
                  'stage_gate_distinct_option_evidence_required')
    if stage == 'choice':
        _need(_ident(payload['option_id']), 'stage_gate_invalid_option_id')
    if stage == 'design':
        _need(payload['resolved'] is True, 'stage_gate_detailed_design_unresolved')
        if saved and payload['selected_intent'] is not None:
            _pin_shape(payload['selected_intent'])
    if stage == 'candidate':
        _need(_ident(payload['iteration_id']) and type(payload['builders']) is list and
              0 < len(payload['builders']) <= 16 and all(_text(b, 256) for b in payload['builders']) and
              len(set(payload['builders'])) == len(payload['builders']), 'stage_gate_invalid_candidate')
        artifacts = payload['artifacts']
        _need(type(artifacts) is list and 0 < len(artifacts) <= 64, 'stage_gate_candidate_artifacts_required')
        for artifact in artifacts:
            _pin_shape(artifact) if saved else _relative(artifact)
        paths = [p['path'] for p in artifacts] if saved else artifacts
        _need(len(set(paths)) == len(paths), 'stage_gate_duplicate_artifact')
        if saved:
            _need(_hash(payload['candidate_sha256']) and all(payload[k] is None or _hash(payload[k]) for k in
                      ('prior_iteration_sha256', 'prior_reviews_sha256')), 'stage_gate_invalid_prior_iteration')
    if stage == 'review':
        _need(all(_text(payload[k], 32) for k in ('scope', 'outcome', 'basis')) and
              payload['scope'] in REVIEW_SCOPES and payload['outcome'] in REVIEW_OUTCOMES and
              payload['basis'] in REVIEW_BASES, 'stage_gate_invalid_review')
        _need(_hash(payload['iteration_sha256']) and _hash(payload['candidate_sha256']),
              'stage_gate_review_candidate_required')


def _complete(reviews):
    # An unobserved lane is a recorded consultation gap, never a resolved outcome.
    return set(reviews) == set(REVIEW_SCOPES)


def _review_followup(previous, payload):
    """An evidence repair cannot mask an actual change request or relabel old evidence."""
    if previous and previous['outcome'] == 'changes_requested':
        _need(payload['outcome'] == 'changes_requested', 'stage_gate_candidate_revision_required')
    if previous and previous['outcome'] == 'unobserved' and payload['outcome'] != 'changes_requested':
        _need(previous['basis'] == 'source' or payload['basis'] == previous['basis'],
              'stage_gate_observation_basis_changed')
        _need(payload['outcome'] == 'unobserved' or
              previous['evidence']['review']['sha256'] != payload['evidence']['review']['sha256'],
              'stage_gate_new_observation_required')


def _candidate_hash(artifacts, P):
    return P.digest(P.canonical({p['path']: p['sha256'] for p in artifacts}))


def _reviews_hash(reviews, P):
    return P.digest(P.canonical({s: e['sha256'] for s, e in sorted(reviews.items())}))


def _replay(root, project, journal, P):
    _need(type(journal) is dict and set(journal) ==
          {'schema_version', 'kind', 'project_id', 'engagement', 'events'} and
          type(journal['schema_version']) is int and journal['schema_version'] == 1 and
          journal['kind'] == KIND and journal['project_id'] == project['id'] and
          journal['engagement'] == str(root), 'stage_gate_invalid_journal')
    events = journal['events']
    _need(type(events) is list and len(events) <= MAX_EVENTS, 'stage_gate_history_limit')
    current, reviews, last_reviews, iterations = {}, {}, {}, set()
    iteration_dependencies, requalifications, requalified_contexts = [], [], {}
    candidate = last_candidate = selection_policy = previous_candidate = None
    previous_reviews, incremental_policies = {}, []
    choice_seen = quality_seen = app_release_seen = False
    previous = P.digest(P.canonical({'project_id': project['id'], 'engagement': str(root), 'policy': POLICY}))
    for sequence, event in enumerate(events, 1):
        _need(type(event) is dict and set(event) == {'sequence', 'stage', 'previous_sha256',
              'predecessor_sha256', 'recorded_at', 'payload', 'sha256'} and
              type(event['sequence']) is int and event['sequence'] == sequence and
              event['stage'] in EXTRA and event['previous_sha256'] == previous,
              'stage_gate_invalid_event_chain')
        body = {k: v for k, v in event.items() if k != 'sha256'}
        _need(event['sha256'] == P.digest(P.canonical(body)), 'stage_gate_event_digest_mismatch')
        _need(_text(event['recorded_at'], 40), 'stage_gate_invalid_timestamp')
        try:
            stamp = datetime.fromisoformat(event['recorded_at'])
            _need(stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc), 'stage_gate_future_timestamp')
        except (TypeError, ValueError) as exc:
            raise ValueError('stage_gate_invalid_timestamp') from exc
        stage, payload = event['stage'], event['payload']
        _payload_shape(stage, payload)
        if stage == 'options' and payload.get('migration_treatment') is not None:
            _need(payload['migration_treatment'] == project.get('migration_treatment'),
                  'stage_gate_recorded_migration_treatment_changed')
        if 'app_release_policy' in payload:
            _need(project.get('app_release_policy') == 'candidate-release-v1', 'stage_gate_app_release_policy_removed')
            app_release_seen = True
        elif app_release_seen and stage in set(STAGES) | {'candidate', 'review', 'review_carry_forward'}:
            _need(False, 'stage_gate_app_release_adoption_removed')
        if 'workflow_quality_policy' in payload:
            _need(project.get('workflow_quality_policy') == QUALITY_POLICY,
                  'stage_gate_quality_policy_removed')
            quality_seen = True
        elif quality_seen and stage not in {'selection_policy', 'incremental_policy'}:
            _need(False, 'stage_gate_quality_adoption_removed')
        if stage == 'incremental_policy':
            _need(payload['expected_tail_sha256'] == previous and
                  (last_candidate is None or _complete(last_reviews)), 'stage_gate_incremental_adoption_predecessors')
            _need(not incremental_policies or incremental_policies[-1]['payload']['mode'] == 'observe' and
                  payload['mode'] == 'enforce', 'stage_gate_incremental_policy_already_adopted')
            predecessor = previous
            incremental_policies.append(event)
        elif stage == 'selection_policy':
            _need(selection_policy is None and not choice_seen and last_candidate is None,
                  'stage_gate_selection_policy_already_fixed')
            _need(payload['expected_tail_sha256'] == previous, 'stage_gate_selection_policy_tail_mismatch')
            predecessor = previous
            selection_policy = event
        elif stage == 'workflow_requalification':
            _need(_stage_prefix(current) and set(payload['phase_contexts']) == set(current) and
                  (last_candidate is None or _complete(last_reviews)), 'stage_gate_requalification_predecessors_required')
            _need(payload['expected_tail_sha256'] == previous, 'stage_gate_requalification_tail_mismatch')
            for name, value in payload['phase_contexts'].items():
                _need(value['event_sha256'] == current[name]['sha256'] and
                      current[name]['payload'].get('workflow_quality_policy') == QUALITY_POLICY,
                      'stage_gate_requalification_stage_binding_mismatch')
                requalified_contexts[value['event_sha256']] = value['workflow_context']
            predecessor = previous
            requalifications.append(event)
            # Preserve earlier iteration bytes while requiring a fresh F iteration.
            candidate, reviews = None, {}
        elif stage in STAGES:
            i = STAGES.index(stage)
            _need(all(s in current for s in STAGES[:i]), 'stage_gate_skipped_predecessor')
            _need(candidate is None or _complete(reviews), 'stage_gate_iteration_reviews_required')
            predecessor = current[STAGES[i - 1]]['sha256'] if i else None
            if stage == 'choice':
                choice_seen = True
                _need(payload['option_id'] in _offered_ids(current['options']['payload']),
                      'stage_gate_choice_not_current_option')
                _need((payload.get('basis') == 'conversation_evidence') == (selection_policy is not None),
                      'stage_gate_choice_policy_mismatch')
                if selection_policy is not None:
                    _need(payload['expected_binding'] == _binding(root, project, current['options'],
                          payload['option_id'], selection_policy), 'stage_gate_choice_binding_mismatch')
            for later in STAGES[i:]:
                current.pop(later, None)
            current[stage] = event
            candidate, reviews = None, {}
        elif stage == 'candidate':
            _need(all(s in current for s in STAGES), 'stage_gate_skipped_predecessor')
            _need(last_candidate is None or _complete(last_reviews), 'stage_gate_iteration_reviews_required')
            _need(payload['iteration_id'] not in iterations and
                  payload['candidate_sha256'] == _candidate_hash(payload['artifacts'], P) and
                  payload['prior_iteration_sha256'] == (last_candidate['sha256'] if last_candidate else None) and
                  payload['prior_reviews_sha256'] == (_reviews_hash(last_reviews, P) if last_candidate else None),
                  'stage_gate_prior_iteration_mismatch')
            iterations.add(payload['iteration_id'])
            if last_candidate:
                iteration_dependencies.extend([last_candidate, *last_reviews.values()])
            previous_candidate, previous_reviews = last_candidate, dict(last_reviews)
            if 'review_manifest' in payload:
                _need(bool(incremental_policies), 'stage_gate_incremental_policy_required')
                expected_context = {s: current[s]['sha256'] for s in STAGES}
                _need(payload['review_context']['stages'] == expected_context,
                      'stage_gate_review_stage_context_mismatch')
            predecessor = current['design']['sha256']
            candidate = last_candidate = event
            reviews = last_reviews = {}
        else:
            _need(candidate is not None, 'stage_gate_candidate_required')
            predecessor = candidate['sha256']
            _need(payload['iteration_sha256'] == candidate['sha256'] and
                  payload['candidate_sha256'] == candidate['payload']['candidate_sha256'],
                  'stage_gate_review_candidate_mismatch')
            independent = payload['scope'] in {'ui_ux', 'qa'} or (payload['scope'] == 'product_owner' and
                                                                 'experience_dependencies' in payload)
            _need(not independent or
                  payload['reviewer'] not in candidate['payload']['builders'], 'stage_gate_independent_reviewer_required')
            if stage == 'review_carry_forward':
                _need(not project.get('migration_treatment') or payload['scope'] != 'qa',
                      'stage_gate_fresh_migration_qa_required')
                _need(payload['expected_tail_sha256'] == previous, 'stage_gate_carry_tail_mismatch')
                _need(payload['scope'] not in reviews, 'stage_gate_review_already_recorded')
                P.routing_helper('incremental_review').validate_carry(
                    {'candidate': candidate, 'previous_candidate': previous_candidate,
                     'previous_reviews': previous_reviews, 'incremental_policies': incremental_policies},
                    payload, datetime.fromisoformat(event['recorded_at']))
            reviews[payload['scope']] = event
            last_reviews = reviews
        _need(event['predecessor_sha256'] == predecessor, 'stage_gate_predecessor_mismatch')
        previous = event['sha256']
    return {'current': current, 'candidate': candidate, 'reviews': reviews,
            'last_candidate': last_candidate, 'last_reviews': last_reviews,
            'previous_candidate': previous_candidate, 'previous_reviews': previous_reviews,
            'incremental_policies': incremental_policies,
            'iteration_dependencies': iteration_dependencies, 'tail': previous,
            'selection_policy': selection_policy, 'choice_seen': choice_seen,
            'requalifications': requalifications, 'requalified_contexts': requalified_contexts}


def _binding(root, project, options, option_id, selection_policy=None):
    binding = {'policy': POLICY, 'project_id': project['id'], 'engagement': str(root),
            'options_sha256': options['sha256'], 'predecessor_sha256': options['predecessor_sha256'],
            'option_id': option_id}
    if selection_policy is not None:
        binding.update(selection_policy=CHAT_SELECTION, selection_policy_sha256=selection_policy['sha256'])
    return binding


def _conversation_response(fd, payload, P):
    """Check provenance shape and exact binding, never authenticate a transcript."""
    raw = _read(fd, payload['evidence']['user_response']['path'], 64 * 1024)
    value = _json(raw, P)
    _need(type(value) is dict and set(value) == {'schema_version', 'kind', 'source', 'response_text',
          'selected_option_id', 'expected_binding', 'recorded_by', 'assurance'}, 'stage_gate_invalid_conversation_evidence')
    _need(type(value['schema_version']) is int and value['schema_version'] == 1 and
          value['kind'] == 'oaa_conversation_choice' and
          value['assurance'] == 'agent_attested_not_independently_authenticated' and
          _text(value['recorded_by'], 256), 'stage_gate_invalid_conversation_evidence')
    source = value['source']
    _need(type(source) is dict and set(source) == {'host', 'conversation_ref', 'question_ref', 'response_ref', 'role'} and
          source['role'] == 'user' and all(_text(source[k], 1024) for k in ('host', 'conversation_ref', 'question_ref')) and
          (source['response_ref'] is None or _text(source['response_ref'], 1024)), 'stage_gate_user_response_provenance_required')
    answer = value['response_text']
    _need(type(answer) is str and 0 < len(answer.strip()) <= 16384 and
          not any(ord(c) < 32 and c not in '\n\r\t' for c in answer), 'stage_gate_user_response_text_required')
    _need(value['selected_option_id'] == payload['option_id'] and
          value['expected_binding'] == payload['expected_binding'], 'stage_gate_response_binding_mismatch')
    return value


def _subject(provider, binding, receipt_ref):
    if provider is None:
        return None
    try:
        subject = provider.verify_choice(dict(binding), receipt_ref)
    except Exception:
        return None  # Keep host secrets private and withhold approval on provider errors.
    return subject if _text(subject, 256) else None


def _report(root, fd, project, required, state, P, provider, *, changed_candidates=()):
    report = {'required': required, 'policy': POLICY if required else None,
              'status': 'not_applicable', 'next_stage': None, 'completed_stages': [], 'stage_bindings': {},
              'findings': [], 'choice_bindings': {}, 'candidate': None, 'candidate_sha256': None, 'reviews': {},
              'release_ready': False, 'claims_authenticated': False,
              'selection_policy': CHAT_SELECTION if state['selection_policy'] else HOST_SELECTION,
              'selection_policy_event_sha256': state['selection_policy']['sha256'] if state['selection_policy'] else None,
              'tail_sha256': state['tail'], 'choice_assurance': None, 'choice_authenticated': False,
              'external_mutations_authorized': False, 'limits': list(LIMITS),
              'visual_discovery': {'status': 'not_assessed', 'version': None},
              'data_refresh': {'status': 'not_assessed', 'version': None},
              'app_refresh_required': 'app' in project['surfaces'],
              'workflow_quality_policy': project.get('workflow_quality_policy'),
              'startup_required': project.get('workflow_quality_policy') == QUALITY_POLICY and not project.get('execution_start'),
              'historical_selected_continuation': (project.get('workflow_quality_policy') is None and
                                                    project.get('design_intent') is not None),
              'experience_quality': {'status': 'not_assessed'},
              'experience_intent': {'status': 'not_assessed'},
              'workflow_requalification': {'event_sha256': None, 'stage_bindings': {}},
              'review_assurance': {'status': 'not_assessed', 'resolved_scopes_by_basis': {},
                                   'native_acceptance': False, 'human_acceptance': False}}
    report['incremental_review'] = P.routing_helper('incremental_review').impact_state(state)
    report['incremental_review']['policy_event_sha256'] = (
        state['incremental_policies'][-1]['sha256'] if state['incremental_policies'] else None)
    if 'migration_treatment' in project:
        report.update(migration_treatment=project['migration_treatment'], migration_parity='not_assessed',
                      migration_parity_basis=None)
        if P.is_preserve_dashboard(project):
            report['dashboard_preservation'] = True
        # Source observations establish parity for one frozen candidate only.
        qa_impact = report['incremental_review']['scopes']['qa']
        qa_impact.update(eligible=False, action='fresh_review')
        qa_impact['reasons'].append('candidate_bound_migration_observations_required')
    if not required:
        return report
    if any(not _fresh(fd, event, P) for event in state['incremental_policies']):
        report.update(status='blocked', next_stage='repair_state')
        report['findings'].append('stale_incremental_policy_evidence')
        return report
    if state['selection_policy'] is not None and not _fresh(fd, state['selection_policy'], P):
        report.update(status='blocked', next_stage='repair_selection_policy')
        report['findings'].append('stale_evidence:selection_policy')
        return report
    current = state['current']
    if any(not _fresh(fd, event, P) for event in state['requalifications']):
        report.update(status='blocked', next_stage='repair_state')
        report['findings'].append('stale_requalification_evidence')
        return report
    if state['requalifications']:
        last_requalification = state['requalifications'][-1]
        report['workflow_requalification'] = {'event_sha256': last_requalification['sha256'],
            'stage_bindings': {s: e['sha256'] for s, e in current.items()
                               if e['sha256'] in state['requalified_contexts']}}
    workflow = P.routing_helper('delivery_workflow')
    snapshot = None
    if project.get('workflow_quality_policy') == QUALITY_POLICY:
        try:
            snapshot = workflow.phase_snapshot(root)
        except (ValueError, OSError, KeyError, TypeError):
            # phase_check re-derives the failure; no cross-request cache/fallback.
            pass
    for stage in STAGES:
        if stage == 'options' and project.get('migration_treatment') == 'pending':
            report['findings'].append('migration_treatment_selection_required')
            report['next_stage'] = stage
            break
        if stage == 'design' and changed_candidates:
            break
        event = current.get(stage)
        if event is None:
            report['findings'].append('missing_stage:' + stage)
            report['next_stage'] = stage
            break
        if stage == 'options' and event['payload'].get('migration_treatment') != project.get('migration_treatment'):
            report['findings'].append('migration_treatment_changed_reopen_options')
            report['next_stage'] = stage
            break
        if stage in {'options', 'choice', 'design'} and project.get('app_release_policy') == 'candidate-release-v1' and \
                event['payload'].get('app_release_policy') != 'candidate-release-v1':
            report['findings'].append('app_release_checkpoint_required:' + stage)
            report['next_stage'] = stage
            break
        if not _fresh(fd, event, P):
            report['findings'].append('stale_evidence:' + stage)
            report['next_stage'] = stage
            break
        if not _workflow_fresh(root, event, P, contexts=state['requalified_contexts'],
                               workflow=workflow, snapshot=snapshot,
                               incremental=report['incremental_review']['mode'] == 'enforce',
                               candidate_drift=changed_candidates):
            report['findings'].append('stale_workflow_context:' + stage)
            report['next_stage'] = stage
            break
        if stage in ('access','analysis') and P.routing_helper('dma_topics').managed(project, root):
            try:
                P.routing_helper('dma_topics').check_stage(root, project, stage, event['payload'], P, current.get('access'))
            except (ValueError, KeyError, TypeError, OSError) as error:
                report['findings'].append(str(error) if isinstance(error, ValueError) else 'dma_topics.invalid_stage_evidence')
                report['next_stage'] = stage
                break
        if stage == 'brief':
            if event['payload'].get('discovery_version') == 1:
                try:
                    discovery, _ = _discovery_snapshot(fd, project, event['payload'], P)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    report['findings'].append(str(exc) if isinstance(exc, ValueError) else 'stage_gate_invalid_discovery')
                    report['next_stage'] = 'brief'
                    break
                report['visual_discovery'] = dict(discovery, version=1)
                helper = P.routing_helper('product_intent')
                live = _current_spec(fd, project, P)
                if event['payload'].get('experience_intent_version') == 1:
                    report['experience_intent'] = helper.experience_report(live)
                elif helper.experience_context(live) is not None:
                    report['findings'].append('experience_intent_checkpoint_required')
                    report['next_stage'] = 'brief'
                    break
                if event['payload'].get('data_refresh_version') == 1:
                    refresh = helper.refresh_report(live)
                    report['data_refresh'] = dict(refresh, version=1)
                    if refresh['status'] not in {'ready', 'not_applicable'}:
                        report['completed_stages'].append(stage)
                        report['stage_bindings'][stage] = event['sha256']
                        report['findings'].append('data_refresh_interview_unresolved')
                        report['next_stage'] = 'brief'
                        break
                elif helper.refresh_context(live) is not None:
                    report['findings'].append('data_refresh_checkpoint_required')
                    report['next_stage'] = 'brief'
                    break
                if project.get('workflow_quality_policy') == QUALITY_POLICY:
                    report['experience_quality'] = P.routing_helper('product_intent').quality_check(
                        _current_spec(fd, project, P))
                if discovery['status'] != 'ready':
                    report['completed_stages'].append(stage)
                    report['stage_bindings'][stage] = event['sha256']
                    report['findings'].append('visual_discovery_unresolved')
                    report['next_stage'] = 'brief'
                    break
            elif P.routing_helper('product_intent').visual_context(_current_spec(fd, project, P)) is not None:
                report['findings'].append('visual_discovery_checkpoint_required')
                report['next_stage'] = 'brief'
                break
        if stage == 'options' and event['payload'].get('migration_treatment') != 'preserve':
            helper = P.routing_helper('product_intent')
            spec = _current_spec(fd, project, P)
            if helper.experience_context(spec) is not None:
                try:
                    for option in event['payload']['options']:
                        concept = _json(_read(fd, option['evidence']['path'], P.MAX_BYTES), P)
                        helper.validate_experience_direction(concept, spec, P)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    report['findings'].append(str(exc) if isinstance(exc, ValueError) else 'stage_gate_invalid_concept_direction')
                    report['next_stage'] = 'options'
                    break
        if stage == 'design' and event['payload']['selected_intent'] != project.get('design_intent'):
            report['findings'].append('selected_intent_changed')
            report['next_stage'] = stage
            break
        if stage == 'design':
            try:
                _refresh_handoff(fd, project, event['payload'], P)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                report['findings'].append(str(exc) if isinstance(exc, ValueError) else 'stage_gate_invalid_refresh_handoff')
                report['next_stage'] = stage
                break
        if stage == 'choice':
            if state['selection_policy'] is not None:
                _conversation_response(fd, event['payload'], P)
                report['choice_assurance'] = 'conversation_evidence'
            else:
                subject = _subject(provider, _binding(root, project, current['options'],
                                   event['payload']['option_id']), event['payload']['receipt_ref'])
                if subject is None or subject != event['payload']['subject']:
                    report['findings'].append('trusted_choice_unverified')
                    report['next_stage'] = 'choice'
                    break
                report.update(choice_assurance='host_verified', choice_authenticated=True)
        report['completed_stages'].append(stage)
        report['stage_bindings'][stage] = event['sha256']
    if 'options' in report['completed_stages']:
        offer = current['options']['payload']
        report['choice_bindings'] = {ident: _binding(root, project, current['options'], ident, state['selection_policy'])
                                     for ident in _offered_ids(offer)}
        if 'baseline_sha256' in offer:
            report['migration_baseline'] = dict(offer['evidence']['source_baseline'],
                                                baseline_sha256=offer['baseline_sha256'])
            if 'source_dashboard_ids' in offer:
                report['migration_baseline']['dashboard_ids'] = offer['source_dashboard_ids']
            if 'visual_sources' in offer:
                report['migration_baseline']['render_required_for_dashboards'] = sorted(offer['visual_sources'])
    if 'choice' in report['completed_stages']:
        report['selected_option_id'] = current['choice']['payload']['option_id']
    # A new startup may make a retained prefix stale. Offer its existing journal
    # operation only after checking its source, evidence and phase bindings.
    if (not changed_candidates and len(current) < len(STAGES) and snapshot and
            report['findings'] == ['stale_workflow_context:access'] and
            snapshot['run'].get('previous_start') and state['last_candidate'] is None):
        request = {'expected_tail_sha256': state['tail'], 'previous_start': snapshot['run']['previous_start']}
        try:
            _requalification(root, fd, project, request, state, P, provider)
        except (ValueError, KeyError, TypeError, OSError):
            pass  # The recorded access action still needs attention.
        else:
            report['next_stage'] = 'workflow_requalification'
            report['resume_request'] = dict(request, stage='workflow_requalification')
    if changed_candidates:
        return report  # inspection reports recovery; design and F have no current binding
    last = state['last_candidate']
    if last:
        dependencies = [last, *state['last_reviews'].values(), *state['iteration_dependencies']]
        # Historical iteration evidence remains byte-bound, but its former run
        # and owners are not required to equal a deliberately resumed run.
        if any(not _fresh(fd, e, P) for e in dependencies):
            report['findings'].append('stale_iteration_evidence')
        if state['candidate'] is not None and any(not _workflow_fresh(root, e, P, workflow=workflow, snapshot=snapshot)
                for e in [state['candidate'], *state['reviews'].values()]):
            report['findings'].append('stale_candidate_workflow_context')
        report['prior_reviews_complete'] = _complete(state['last_reviews'])
    else:
        report['prior_reviews_complete'] = True
    if len(report['completed_stages']) == len(STAGES):
        candidate = state['candidate']
        if candidate is None:
            report['next_stage'] = 'candidate'
        else:
            report['candidate'] = dict(candidate['payload'], event_sha256=candidate['sha256'])
            report['findings'].extend(P.routing_helper('incremental_review').freshness_findings(candidate))
            report['candidate_sha256'] = candidate['payload']['candidate_sha256']
            report['reviews'] = {scope: dict(e['payload'], event_sha256=e['sha256'])
                                 for scope, e in state['reviews'].items()}
            qa = state['reviews'].get('qa')
            if 'migration_treatment' in project and qa:
                report['migration_parity'] = qa['payload'].get('migration_parity', 'not_assessed')
                if 'migration_parity' in qa['payload']:
                    report['migration_parity_basis'] = 'supplied_observations_only'
                if qa['payload'].get('dashboard_delivery') != P.migration_export_channels(root, project):
                    report['migration_parity'] = 'stale'
                    report['findings'].append('dashboard_delivery_review_required')
                if 'stale_iteration_evidence' in report['findings'] and not _fresh(fd, qa, P):
                    report['migration_parity'] = 'stale'
            by_basis = {}
            for scope, review in state['reviews'].items():
                if review['payload']['outcome'] == 'resolved':
                    by_basis.setdefault(review['payload']['basis'], []).append(scope)
            report['review_assurance'] = {
                'status': ('source_only' if set(by_basis) == {'source'} else
                           'mixed_recorded_evidence' if by_basis else 'not_assessed'),
                'resolved_scopes_by_basis': {k: sorted(v) for k, v in sorted(by_basis.items())},
                'native_acceptance': False, 'human_acceptance': False}
            report['next_stage'] = 'review'
            # Consultation completeness allows a genuine revision. A missing
            # observation alone calls for evidence on the same frozen bytes.
            if project['mode'] == 'net-new' and not any(
                    row['outcome'] == 'changes_requested' for row in report['reviews'].values()):
                report['review_gaps'] = [scope for scope in REVIEW_SCOPES
                                         if report['reviews'].get(scope, {}).get('outcome') == 'unobserved']
            if _complete(state['reviews']):
                report['next_stage'] = 'review' if report.get('review_gaps') else 'candidate'
                if all(e['payload']['outcome'] == 'resolved' for e in state['reviews'].values()):
                    report['next_stage'] = None
                    topics = P.routing_helper('dma_topics')
                    if topics.managed(project, root) and not topics.bound(project, root):
                        try:
                            P.routing_helper('semantic_lane').release_check(
                                root, project, topics.small_pin(current['access']['payload']['evidence']['data']),
                                topics.small_pin(current['analysis']['payload']['evidence']['queries']),
                                report['candidate_sha256'], P, topics)
                        except (ValueError, KeyError, TypeError, OSError):
                            report['findings'].append('standalone_topic_delivery_access_pending')
                            report['next_stage'] = 'review'
                    if project.get('migration_treatment') and report['migration_parity'] != 'matched':
                        report['findings'].append('migration_parity_evidence_required')
                        report['next_stage'] = 'review'
                    report['release_ready'] = not report['findings']
    report['status'] = ('ready_for_release' if report['release_ready'] else
                        'blocked' if any(not x.startswith('missing_stage:') for x in report['findings']) else 'incomplete')
    return report


def _host_checkpoint(report):
    """Replace a host's cached checklist from this read of the journal."""
    next_stage = report.get('next_stage')
    actions = {'options': 'prepare_three_options', 'design': 'detail_selected_design',
               'candidate': 'prepare_candidate', 'review': 'complete_candidate_reviews',
               'workflow_requalification': 'verify_recorded_prefix',
               'repair_selected_candidate': 'repair_selected_candidate', 'repair_state': 'repair_evidence'}
    preserve = report.get('migration_treatment') == 'preserve'
    if preserve:
        actions['options'] = 'prepare_source_baseline'
    dashboard_preservation = report.get('dashboard_preservation') is True
    if dashboard_preservation:
        actions['design'] = 'map_source_dashboard_bindings'
    waiting = (next_stage == 'choice' and report.get('findings') == ['missing_stage:choice']
               and len(report.get('choice_bindings', {})) == (1 if preserve else 3))
    if waiting:
        action = 'confirm_source_baseline' if preserve else 'request_design_choice'
    elif 'migration_treatment_selection_required' in report.get('findings', ()):
        action = 'select_migration_treatment'
    elif report.get('startup_required') and next_stage == 'access':
        action = 'record_startup'
    elif next_stage == 'candidate' and report.get('candidate') and report.get('status') != 'blocked':
        action = 'revise_candidate'
    elif report.get('release_ready'):
        action = 'check_release_authority'
    elif not report.get('required'):
        action = 'use_existing_engagement'
    elif report.get('status') == 'blocked' and next_stage not in ('workflow_requalification', 'repair_selected_candidate'):
        action = 'resolve_stage_findings'
    else:
        action = actions.get(next_stage, 'complete_stage')
    candidate = report.get('candidate') or {}
    checkpoint = {'action': action, 'next_stage': next_stage, 'tail_sha256': report.get('tail_sha256'),
            'completed_stages': list(report.get('completed_stages', ())),
            'selected_option_id': report.get('selected_option_id'),
            'pending_human_decision': (('source_baseline_confirmation' if preserve else 'design_choice') if waiting else
                                       'migration_treatment' if action == 'select_migration_treatment' else None),
            'iteration_id': candidate.get('iteration_id'), 'candidate_sha256': report.get('candidate_sha256'),
            'pending_review_scopes': [scope for scope in REVIEW_SCOPES
                                      if candidate and (scope not in report.get('reviews', {})
                                                        or scope in report.get('review_gaps', ()))]}
    if action == 'complete_candidate_reviews' and report.get('review_gaps'):
        checkpoint['action'] = 'obtain_review_evidence'
        checkpoint['guidance'] = ('Keep this version. Obtain missing observations for the listed scopes '
                                  'and record new evidence against the same candidate.')
        checkpoint['observation_scopes'] = report['review_gaps']
    if dashboard_preservation:
        checkpoint['migration_treatment'] = 'preserve'
        messages = {
            'prepare_source_baseline': 'Pin the latest requested source dashboard IDs, filter states and expected results in one source specification.',
            'confirm_source_baseline': 'Confirm the exact source dashboards and deviations shown. Keep one target per selected source dashboard.',
            'map_source_dashboard_bindings': 'Use the confirmed layout and map its tiles, query keys, controls and destinations. Carry the existing source design forward.',
            'prepare_candidate': 'Prepare one local candidate per selected source dashboard. For a native draft, resolve its designated parent and draft authorization.',
        }
        if action in messages:
            checkpoint['guidance'] = messages[action]
        if 'dashboard_ids' in report.get('migration_baseline', {}):
            checkpoint['source_dashboard_ids'] = report['migration_baseline']['dashboard_ids']
    return checkpoint


def inspect(root, *, P=None, provider=None):
    """Read current integrity/readiness; invalid or missing state never means ready."""
    P = _helpers(P)
    try:
        with _root_fd(root, P) as (root, fd):
            changed = []
            project, required, journal = _context(root, fd, P, changed_candidates=changed)
            state = _replay(root, project, journal, P)
            report = _report(root, fd, project, required, state, P, provider, changed_candidates=changed)
            if changed:
                choice = state['current'].get('choice')
                report.update(status='blocked', next_stage='repair_selected_candidate',
                              recovery={'changed_paths': changed, 'journal_events': len(journal['events']),
                                        'recorded_option_id': choice['payload']['option_id'] if choice else None})
                report['findings'].append('stage_gate_selected_candidate_changed')
            report['host_checkpoint'] = _host_checkpoint(report)
            return report
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        report = {'required': True, 'policy': POLICY, 'status': 'invalid', 'next_stage': 'repair_state',
                'completed_stages': [], 'stage_bindings': {}, 'findings': ['stage_gate_invalid_state'], 'choice_bindings': {},
                'candidate': None, 'candidate_sha256': None, 'reviews': {}, 'release_ready': False, 'claims_authenticated': False,
                'selection_policy': None, 'selection_policy_event_sha256': None, 'tail_sha256': None,
                'choice_assurance': None, 'choice_authenticated': False,
                'external_mutations_authorized': False, 'limits': list(LIMITS)}
        report['host_checkpoint'] = _host_checkpoint(report)
        return report


def candidate_commit_status(root, iteration_id, *, P=None):
    """Recovery observation only: True committed, False absent, None uncertain.

    Does not consult choice providers, confer readiness or authorize any action.
    A caller must preserve bytes when commit status cannot be established.
    """
    P = _helpers(P)
    try:
        _need(_ident(iteration_id), 'stage_gate_invalid_iteration')
        with _root_fd(root, P) as (root, fd):
            project, _, journal = _context(root, fd, P)
            _replay(root, project, journal, P)
            return any(e['stage'] == 'candidate' and e['payload']['iteration_id'] == iteration_id
                       for e in journal['events'])
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def _require(report, action, provider):
    _need(action in {*STAGES, 'incremental_policy', 'review_carry_forward', 'selection_policy', 'workflow_requalification',
                    'choose', 'build', 'candidate', 'review', 'release'}, 'stage_gate_unknown_action')
    if not report['required']:
        return
    _need(report['status'] != 'invalid', 'stage_gate_invalid_state')
    _need('stage_gate_selected_candidate_changed' not in report['findings'], 'stage_gate_selected_candidate_changed')
    _need('stale_evidence:selection_policy' not in report['findings'], 'stage_gate_stale_selection_policy')
    _need('stale_incremental_policy_evidence' not in report['findings'], 'stage_gate_stale_incremental_policy')
    if action == 'incremental_policy':
        _need(report.get('prior_reviews_complete', True), 'stage_gate_iteration_reviews_required')
        return
    if action == 'selection_policy':
        _need(report['selection_policy'] == HOST_SELECTION, 'stage_gate_selection_policy_already_fixed')
        return
    if action == 'workflow_requalification':
        _need(report.get('workflow_quality_policy') == QUALITY_POLICY, 'stage_gate_requalification_requires_quality_policy')
        _need(report.get('prior_reviews_complete', True), 'stage_gate_iteration_reviews_required')
        _need(not {'stale_iteration_evidence', 'stale_requalification_evidence'} & set(report['findings']),
              'stage_gate_requalification_evidence_changed')
        return
    stage = {'choose': 'choice', 'build': 'candidate', 'review_carry_forward': 'review'}.get(action, action)
    if stage in {'brief', 'options'}:
        _need(report.get('workflow_quality_policy') == QUALITY_POLICY or
              report.get('historical_selected_continuation') is True,
              'stage_gate_adopt_experience_quality_policy_before_discovery')
    needed = STAGES[:STAGES.index(stage)] if stage in STAGES else STAGES
    _need(set(needed) <= set(report['completed_stages']), 'stage_gate_predecessor_incomplete:' + action)
    if stage in {'options', 'choice'}:
        _need(report.get('migration_treatment') != 'pending', 'migration_treatment_selection_required')
        discovery = report.get('visual_discovery', {})
        _need(discovery.get('version') == 1, 'stage_gate_upgrade_visual_discovery_before_options')
        _need(discovery.get('status') == 'ready', 'stage_gate_visual_discovery_unresolved')
        if report.get('app_refresh_required'):
            refresh = report.get('data_refresh', {})
            _need(refresh.get('version') == 1, 'stage_gate_upgrade_data_refresh_interview_before_options')
            _need(refresh.get('status') in {'ready', 'not_applicable'}, 'stage_gate_data_refresh_interview_unresolved')
    if stage in {'choice', 'design', 'candidate', 'review', 'release'} and report['selection_policy'] == HOST_SELECTION:
        _need(provider is not None and callable(getattr(provider, 'verify_choice', None)),
              'stage_gate_trusted_provider_required')
    if stage not in {'review', 'release'}:
        _need(report.get('prior_reviews_complete', True), 'stage_gate_iteration_reviews_required')
    _need('stale_iteration_evidence' not in report['findings'], 'stage_gate_stale_iteration_evidence')
    if stage in {'candidate', 'review', 'release'}:
        # An opt-in correction may replace a fully consulted candidate after
        # staffing changes. The new candidate records current full assignments;
        # old review/release routes remain blocked and impact becomes broad.
        correction = (stage == 'candidate' and report.get('incremental_review', {}).get('mode') == 'enforce'
                      and report.get('prior_reviews_complete') is True)
        _need('stale_candidate_workflow_context' not in report['findings'] or correction,
              'stage_gate_stale_candidate_workflow_context')
    if stage in {'review', 'release'}:
        _need(report['candidate'] is not None, 'stage_gate_candidate_required')
    if stage == 'release':
        _need(report['release_ready'], 'stage_gate_resolved_reviews_required')


def require_action(root, action, *, P=None, provider=None):
    """Cooperating host guard. It does not execute or authorize the action."""
    P = _helpers(P)
    if action in ('build', 'candidate', 'release') and (os.path.lexists(Path(root) / 'contracts/migration-route.json')
                                                     or os.path.lexists(Path(root) / 'evidence/migration-successor.json')):
        directory, project = P.load_project(root)
        _check_owner(directory, project, P)
    if action not in {'selection_policy', 'workflow_requalification', 'incremental_policy'}:
        P.routing_helper('delivery_workflow').require_phase(root, 'review' if action == 'review_carry_forward' else action)
    report = inspect(root, P=P, provider=provider)
    _require(report, action, provider)
    return report


@contextmanager
def _locked(fd):
    if os.name == 'nt':
        with ExitStack() as stack:
            try:
                stack.enter_context(_windows().locked(fd, LOCK))
            except BlockingIOError as exc:
                raise ValueError('stage_gate_busy') from exc
            yield
        return
    handle = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
    try:
        _need(stat.S_ISREG(os.fstat(handle).st_mode), 'stage_gate_invalid_lock')
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('stage_gate_busy') from exc
        yield
    finally:
        os.close(handle)


def _atomic(fd, value, P):
    data = P.canonical(value) + b'\n'
    _need(len(data) <= MAX_JOURNAL_BYTES, 'stage_gate_journal_too_large')
    if os.name == 'nt':
        return _windows().atomic_write(fd, JOURNAL, data, replace=True)
    temporary = '.stage-gates-' + secrets.token_hex(16)
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, JOURNAL, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


def _check_owner(root, project, P):
    route = project.get('migration_route', {})
    guard = P.routing_helper('migration_route')
    guard.active(root, project, route.get('method', 'accelerator'))
    guard.check_scope(root, project)
    if route.get('method') == 'accelerator':
        _need(not route.get('gap_ids'), 'migration.verify_returned_binding_first')


def record(root, request, *, P=None, provider=None):
    """Append one observed checkpoint; reject unbounded fields and skipped stages.

    Common requests: {stage, evidence: {required_name: relative_path}, ...}.
    EXTRA/EVIDENCE document the complete schema. review.basis defaults to source.
    Strict choice uses option_id and receipt_ref authenticated by the provider.
    Explicit conversational choice uses a pinned response and caller-supplied
    exact binding; it is not an approval grant. Review requests name iteration_sha256
    and candidate_sha256; they are checked, never silently restamped. Generated
    event/subject fields cannot be supplied. No host adapter or approval-minting
    command is included.
    """
    P = _helpers(P)
    _need(type(request) is dict and _text(request.get('stage'), 32) and request['stage'] in EXTRA,
          'stage_gate_invalid_request')
    _need(len(P.canonical(request)) <= 64 * 1024, 'stage_gate_request_too_large')
    stage = request['stage']
    payload = {k: v for k, v in request.items() if k != 'stage'}
    if stage == 'candidate' and 'artifact' in payload and 'artifacts' not in payload:
        payload['artifacts'] = [payload.pop('artifact')]
    if stage == 'review':
        payload.setdefault('basis', 'source')
    _payload_shape(stage, payload, saved=False)
    with _root_fd(root, P) as (root, fd), _locked(fd):
        project, required, journal = _context(root, fd, P)
        if stage == 'candidate' and (project.get('migration_route') or os.path.lexists(root / 'evidence/migration-successor.json')):
            _check_owner(root, project, P)
        _need(required, 'stage_gate_not_new_product')
        if stage == 'options':
            _need(project.get('migration_treatment') != 'pending', 'migration_treatment_selection_required')
            _need(payload.get('migration_treatment') == project.get('migration_treatment'),
                  'stage_gate_options_must_match_migration_treatment')
        if stage == 'review_carry_forward' and project.get('migration_treatment'):
            _need(payload['scope'] != 'qa', 'stage_gate_fresh_migration_qa_required')
        state = _replay(root, project, journal, P)
        before = _report(root, fd, project, required, state, P, provider)
        request_sha = P.digest(P.canonical(request))
        if stage in {'incremental_policy', 'review_carry_forward'}:
            existing = next((e for e in journal['events'] if e['stage'] == stage and
                             e['payload'].get('request_sha256') == request_sha), None)
            if existing is not None:
                if stage == 'review_carry_forward':
                    _require(before, stage, provider)
                    _need(state['candidate']['sha256'] == payload['iteration_sha256'] and
                          state['reviews'].get(payload['scope'], {}).get('sha256') == existing['sha256'],
                          'stage_gate_review_candidate_mismatch')
                before['recorded'] = {'stage': stage, 'sequence': existing['sequence'],
                                      'sha256': existing['sha256'], 'reused': True}
                before['host_checkpoint'] = _host_checkpoint(before)
                return before
        if stage not in {'selection_policy', 'workflow_requalification', 'incremental_policy'}:
            phase = P.routing_helper('delivery_workflow').require_phase(root, 'review' if stage == 'review_carry_forward' else stage)
            if project.get('workflow_quality_policy') == QUALITY_POLICY:
                _need(phase['status'] == 'ready', 'stage_gate_phase_readiness_required')
                payload['workflow_quality_policy'] = QUALITY_POLICY
                payload['workflow_context'] = phase['context']
        # A retried design during review may only rediscover the same current
        # event. Keep the review gate and reject any actual upstream revision.
        pending_design = (project['mode'] == 'net-new' and stage == 'design'
                          and before['status'] == 'incomplete' and before['next_stage'] == 'review'
                          and not before['prior_reviews_complete'])
        _require(before, 'review' if pending_design else stage, provider)
        if stage in {'incremental_policy', 'review_carry_forward'}:
            _need(payload['expected_tail_sha256'] == before['tail_sha256'], 'stage_gate_incremental_tail_mismatch')
            if stage == 'review_carry_forward':
                _need(payload['iteration_sha256'] == state['candidate']['sha256'] and
                      payload['candidate_sha256'] == state['candidate']['payload']['candidate_sha256'],
                      'stage_gate_review_candidate_mismatch')
                payload = _incremental().carry_payload(state, payload)
            payload['request_sha256'] = request_sha
        if stage == 'workflow_requalification':
            payload = _requalification(root, fd, project, payload, state, P, provider)
        if stage == 'brief':
            _need(payload.get('discovery_version') == 1, 'stage_gate_visual_discovery_required')
            if (project.get('experience_intent_policy') == EXPERIENCE_POLICY or
                    P.routing_helper('product_intent').experience_context(_current_spec(fd, project, P)) is not None):
                _need(project.get('workflow_quality_policy') == QUALITY_POLICY,
                      'stage_gate_experience_requires_quality_adoption')
                payload['experience_intent_version'] = 1
            if 'app' in project['surfaces']:
                payload['data_refresh_version'] = 1
        if stage == 'selection_policy':
            _need(not state['choice_seen'] and state['last_candidate'] is None,
                  'stage_gate_selection_policy_already_fixed')
            _need(payload['expected_tail_sha256'] == before['tail_sha256'],
                  'stage_gate_selection_policy_tail_mismatch')
        if stage == 'review':
            _need(payload['iteration_sha256'] == state['candidate']['sha256'] and
                  payload['candidate_sha256'] == state['candidate']['payload']['candidate_sha256'],
                  'stage_gate_review_candidate_mismatch')
        if stage in EVIDENCE:
            payload['evidence'] = {k: _pin(fd, v, P) for k, v in payload['evidence'].items()}
        if stage in ('access','analysis') and P.routing_helper('dma_topics').managed(project, root):
            P.routing_helper('dma_topics').check_stage(root, project, stage, payload, P, state['current'].get('access'))
        if stage == 'brief':
            _, paths = _discovery_snapshot(fd, project, payload, P)
            payload['discovery_dependencies'] = [_pin(fd, p, P) for p in paths]
            # Adoption can precede a selected intent. Keep prior D requirements
            # accountable even after an upstream checkpoint invalidates current D.
            prior = next((e for e in reversed(journal['events']) if e['stage'] == 'brief'
                          and e['payload'].get('discovery_version') == 1), None)
            if prior:
                pin = prior['payload']['evidence']['intent']
                _need(_pin(fd, pin['path'], P) == pin, 'stage_gate_prior_discovery_snapshot_changed')
                old_spec = _json(_read(fd, pin['path'], P.MAX_BYTES), P)
                new_spec = _json(_read(fd, payload['evidence']['intent']['path'], P.MAX_BYTES), P)
                P.routing_helper('product_intent').validate_visual_transition(old_spec, new_spec)
                P.routing_helper('product_intent').validate_refresh_transition(old_spec, new_spec)
                P.routing_helper('product_intent').validate_experience_transition(old_spec, new_spec)
                if project.get('workflow_quality_policy') == QUALITY_POLICY:
                    P.routing_helper('product_intent').validate_quality_transition(old_spec, new_spec)
        if stage == 'options':
            if (project.get('experience_intent_policy') == EXPERIENCE_POLICY or
                    P.routing_helper('product_intent').experience_context(_current_spec(fd, project, P)) is not None):
                _need(state['current']['brief']['payload'].get('experience_intent_version') == 1,
                      'stage_gate_experience_intent_checkpoint_required')
            baseline = None
            if project.get('migration_treatment'):
                baseline = _migration_baseline(root, fd, project, payload, P)
                if 'dashboard_ids' not in baseline and any(
                        event['stage'] == 'options' and 'source_dashboard_ids' in event['payload']
                        for event in journal['events']):
                    raise ValueError('stage_gate_retained_dashboard_scope_required')
                if project.get('migration_route', {}).get('express'):
                    express = P.routing_helper('sigma_express')
                    approved = _json(_read(fd, payload['evidence']['source_baseline']['path'], P.MAX_BYTES), P)
                    source = _json(_read(fd, express.SOURCE, P.MAX_BYTES), P)
                    pilot = project['migration_route'].get('pilot_review') == 'sigma-tabs-v1'
                    _need(express.matches_source(root, project, approved, source, pilot=pilot), 'sigma.baseline_changed')
                payload['baseline_sha256'] = baseline['baseline_sha256']
                payload['migration_dependencies'] = baseline['pins']
                if 'dashboard_ids' in baseline:
                    _need(P.is_preserve_dashboard(project), 'stage_gate_dashboard_scope_requires_dashboard_preservation')
                    payload['source_dashboard_ids'] = baseline['dashboard_ids']
                if P.is_preserve_dashboard(project):
                    visual = baseline.get('visual_sources', {})
                    for source in project['sources']:
                        captured = P.routing_helper('migration_fidelity').looker_source(fd, source['path'])
                        if captured and ('dashboard_ids' not in baseline or captured[0] in baseline['dashboard_ids']):
                            _need(captured[0] in visual, 'stage_gate_include_scoped_looker_capture_in_source_baseline')
                    if visual:
                        payload['visual_sources'] = visual
            if payload.get('migration_treatment') != 'preserve':
                payload['options'] = [dict(o, evidence=_pin(fd, o['evidence'], P)) for o in payload['options']]
                if project.get('workflow_quality_policy') == QUALITY_POLICY:
                    payload['experience_dependencies'] = _experience_options(root, fd, project, payload, P, source_baseline=baseline)
        if stage == 'choice':
            _need(payload['option_id'] in before['choice_bindings'], 'stage_gate_choice_not_current_option')
            if before['selection_policy'] == CHAT_SELECTION:
                _need(payload.get('basis') == 'conversation_evidence', 'stage_gate_conversation_evidence_required')
                _need(payload['expected_binding'] == before['choice_bindings'][payload['option_id']],
                      'stage_gate_choice_binding_mismatch')
                payload['evidence'] = {k: _pin(fd, v, P) for k, v in payload['evidence'].items()}
                _conversation_response(fd, payload, P)
            else:
                _need('basis' not in payload, 'stage_gate_choice_policy_mismatch')
                payload['subject'] = _subject(provider, before['choice_bindings'][payload['option_id']], payload['receipt_ref'])
                _need(payload['subject'] is not None, 'stage_gate_trusted_choice_unverified')
        if stage == 'design':
            payload['selected_intent'] = project.get('design_intent')
            if project.get('workflow_quality_policy') == QUALITY_POLICY:
                payload['experience_dependencies'] = _experience_handoff(root, fd, project, payload, state, P)
            # Resolve the selected design before checking its refresh details.
            _refresh_handoff(fd, project, payload, P)
        if stage == 'candidate':
            payload['artifacts'] = [_pin(fd, p, P) for p in payload['artifacts']]
            envelope = 'evidence/candidate-history/' + payload['iteration_id'] + '/candidate.json'
            paths = {p['path']: p['sha256'] for p in payload['artifacts']}
            if project['surfaces'] == ['workbook']:
                plan = P.routing_helper('analytical_workbook').validate_candidate(root, project, paths)
                _need(plan['baseline_sha256'] == before['migration_baseline']['baseline_sha256'],
                      'migration.workbook_baseline_changed')
            if 'app' in project['surfaces'] and envelope not in paths:
                payload['native_create_preflight'] = P.routing_helper('delivery_workflow').preflight_new_app(
                    root, project, paths)
            payload['candidate_sha256'] = _candidate_hash(payload['artifacts'], P)
            last = state['last_candidate']
            payload['prior_iteration_sha256'] = last['sha256'] if last else None
            payload['prior_reviews_sha256'] = _reviews_hash(state['last_reviews'], P) if last else None
            if 'review_manifest' in payload:
                _need(bool(state['incremental_policies']), 'stage_gate_incremental_policy_required')
                payload['review_manifest'], payload['review_dependencies'] = _incremental().manifest(
                    fd, payload['review_manifest'], payload['artifacts'], P.routing_helper('stage_gates'), P)
                payload['review_context'] = {'stages': {s: state['current'][s]['sha256'] for s in STAGES},
                                             'workflow': payload.get('workflow_context')}
                payload['review_context'].update(_incremental().freeze_context(
                    fd, payload['iteration_id'], payload['review_dependencies'], P.routing_helper('stage_gates'), P))
        if stage == 'review' and payload['scope'] == 'qa':
            if project.get('migration_route', {}).get('pilot_review') == 'sigma-tabs-v1':
                _check_owner(root, project, P)
            observations = payload['evidence'].get('migration_observations')
            extra = set(payload['evidence']) - {'review', 'migration_observations'}
            expected = set()
            if project.get('migration_route', {}).get('express'):
                expected.add('sigma_coverage')
                if project['surfaces'] == ['workbook']:
                    expected.add('workbook_observations')
            _need(extra <= expected and (payload['outcome'] != 'resolved' or extra == expected),
                  'stage_gate_required_sigma_coverage')
            if observations:
                _need(project.get('migration_treatment') in {'preserve', 'redesign'}, 'stage_gate_unexpected_migration_qa')
                offer = state['current']['options']['payload']
                parity = P.routing_helper('migration_fidelity').parity(
                    root, offer['evidence']['source_baseline']['path'], observations['path'], payload['candidate_sha256'],
                    dashboard_visuals=offer.get('visual_sources', {}),
                    frozen_artifacts=state['candidate']['payload']['artifacts'],
                    iteration_sha256=payload['iteration_sha256'], qa_reviewer=payload['reviewer'])
                _need(parity['baseline_sha256'] == offer['baseline_sha256'] and
                      parity['candidate_sha256'] == payload['candidate_sha256'] and observations in parity['pins'] and
                      all(_pin(fd, pin['path'], P) == pin for pin in parity['pins']), 'stage_gate_migration_qa_changed')
                payload['migration_parity'] = parity['status']
                if 'dashboard_exports' in parity:
                    payload['dashboard_delivery'] = parity['dashboard_exports']['channels']
                    if payload['outcome'] == 'resolved':
                        _need(not parity['dashboard_exports']['findings'], 'stage_gate_dashboard_exports_unresolved')
                payload['migration_dependencies'] = parity['pins']
                if expected and payload['outcome'] == 'resolved':
                    dependencies = P.routing_helper('sigma_express').review(
                        root, project, payload['evidence'], state['candidate']['payload']['artifacts'],
                        offer['evidence']['source_baseline']['path'])
                    merged = {p['path']: p for p in parity['pins']}
                    for path, digest in dependencies.items():
                        pin = _pin(fd, path, P)
                        _need(pin['sha256'] == digest and merged.get(path, pin) == pin, 'sigma.evidence_changed')
                        merged[path] = pin
                    payload['migration_dependencies'] = list(merged.values())
            if project.get('migration_treatment') and payload['outcome'] == 'resolved':
                _need(payload.get('migration_parity') == 'matched', 'stage_gate_required_control_parity_unresolved')
        if stage == 'review' and P.routing_helper('product_intent').experience_context(_current_spec(fd, project, P)) is not None:
            dependencies = P.routing_helper('experience_review').fit(root, payload['evidence']['review']['path'],
                _current_spec(fd, project, P), state['candidate']['payload'], payload, P)
            if dependencies:
                payload['experience_dependencies'] = dependencies
        if project.get('app_release_policy') == 'candidate-release-v1' and stage in set(STAGES) | {'candidate', 'review', 'review_carry_forward'}:
            payload['app_release_policy'] = 'candidate-release-v1'
        _payload_shape(stage, payload)
        if project['mode'] == 'net-new' and (stage in STAGES or stage == 'review'):
            # Compare the complete, freshly validated payload under the journal lock,
            # including evidence bytes, selected intent and effective workflow context.
            current = (state['reviews'].get(payload['scope']) if stage == 'review'
                       else state['current'].get(stage))
            if stage == 'review':
                _review_followup(before['reviews'].get(payload['scope']), payload)
            if (current and current['stage'] == stage and before['status'] != 'blocked'
                    and (stage == 'review' or stage in before['completed_stages'])
                    and P.canonical(current['payload']) == P.canonical(payload) and _fresh(fd, current, P)):
                before['recorded'] = {'stage': stage, 'sequence': current['sequence'],
                                      'sha256': current['sha256'], 'reused': True}
                before['host_checkpoint'] = _host_checkpoint(before)
                return before
        _need(not pending_design, 'stage_gate_iteration_reviews_required')
        _need(len(journal['events']) < MAX_EVENTS, 'stage_gate_history_limit')
        predecessor = (state['tail'] if stage in {'selection_policy', 'workflow_requalification', 'incremental_policy'} else
                       state['current'][STAGES[STAGES.index(stage) - 1]]['sha256']
                       if stage in STAGES and stage != 'access' else
                       state['current']['design']['sha256'] if stage == 'candidate' else
                       state['candidate']['sha256'] if stage in {'review', 'review_carry_forward'} else None)
        event = {'sequence': len(journal['events']) + 1, 'stage': stage,
                 'previous_sha256': state['tail'], 'predecessor_sha256': predecessor,
                 'recorded_at': datetime.now(timezone.utc).isoformat(), 'payload': payload}
        event['sha256'] = P.digest(P.canonical(event))
        journal['events'].append(event)
        updated = _replay(root, project, journal, P)
        report = _report(root, fd, project, True, updated, P, provider)
        _need((report['workflow_requalification']['event_sha256'] == event['sha256'] and
               report['completed_stages'] == list(STAGES[:len(payload['phase_contexts'])]) and report['candidate'] is None)
              if stage == 'workflow_requalification' else
              report['incremental_review']['policy_event_sha256'] == event['sha256'] if stage == 'incremental_policy' else
              report['selection_policy_event_sha256'] == event['sha256'] if stage == 'selection_policy' else
              stage in report['completed_stages'] if stage in STAGES else
              report['candidate'] is not None, 'stage_gate_evidence_changed_during_record')
        _need('stale_iteration_evidence' not in report['findings'], 'stage_gate_evidence_changed_during_record')
        _need('stale_evidence:selection_policy' not in report['findings'], 'stage_gate_evidence_changed_during_record')
        _need('stale_incremental_policy_evidence' not in report['findings'], 'stage_gate_evidence_changed_during_record')
        if stage == 'review_carry_forward':
            _need(not _incremental().freshness_findings(updated['candidate']), 'stage_gate_evidence_changed_during_record')
        _atomic(fd, journal, P)
        report['recorded'] = {'stage': stage, 'sequence': event['sequence'], 'sha256': event['sha256']}
        report['host_checkpoint'] = _host_checkpoint(report)
        return report
