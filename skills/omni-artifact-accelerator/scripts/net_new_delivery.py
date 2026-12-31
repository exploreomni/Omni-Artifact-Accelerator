"""Bounded net-new handoffs. Derived state is never a grant or a write adapter."""
import os
import re
from pathlib import Path

WAITS = {
    'approval_pending': 'Keep the existing request open. Wait for a decision on this action.',
    'declined': 'Leave this action paused until the user asks to continue.',
    'observer_needed': 'Keep this version. Resume the outstanding check when an authorized observer is available.',
    'app_checker_pending': 'Keep the generated App. Resume with a qualified syntax and navigation checker.',
    'app_syntax_invalid': 'Repair the generated script and check the same build again.',
    'app_navigation_unreviewed': 'Remove or review changed navigation before freezing this build.',
    'app_markup_invalid': 'Repair the generated markup before freezing this build.',
    'app_markup_incomplete': 'Finish the incomplete markup or script before review.',
}
ACTIONS = ('build', 'freeze', 'review-brief', 'record', 'stage', 'publish', 'verify', 'rollback')
START = '<!-- omni-delivery-v1 -->'
END = '<!-- /omni-delivery-v1 -->'
HEX = re.compile('[0-9a-f]{64}')
STEPS = {
    'record_startup': 'Check this workspace and the saved work version. Keep the existing brief.',
    'access': 'Verify the intended audience and access to current sources. Resolve only conflicting or missing source decisions.',
    'analysis': 'Confirm grain, freshness, units, totals, known caveats and the comparison period before making claims.',
    'narrative': 'Connect the verified findings to the decision and carry forward any refresh choice.',
    'brief': 'Reuse recorded answers. Ask only about an unresolved choice that changes the result.',
    'prepare_three_options': 'Use one verified fact sheet for three lightweight concepts. Build only the selected direction.',
    'request_design_choice': 'Choose one of the three reviewed directions to develop.',
    'detail_selected_design': 'Complete the selected design using the recorded choices and data.',
    'prepare_candidate': 'Build the selected output at its bound path and freeze the checked version.',
    'complete_candidate_reviews': 'Collect the remaining independent reviews against the current frozen version.',
    'obtain_review_evidence': 'Obtain the missing observations for this version. Keep the existing build and other reviews.',
    'revise_candidate': 'Address the requested changes together and review the revised version.',
    'repair_selected_candidate': 'Restore the selected artifact or record the affected change before continuing.',
    'verify_recorded_prefix': 'Verify the saved work against the selected package before continuing.',
    'repair_evidence': 'Check the saved evidence with the project owner. Keep earlier records intact.',
    'resolve_stage_findings': 'Resolve the current evidence gap without restarting the interview.',
    'local_review_complete': 'Local reviews are complete. Check the requested destination and its access before any delivery action.',
    'check_release_authority': 'Confirm the exact destination and current access before proposing a write.',
    'prepare_report_handoff': 'Prepare the report definition and flag any outstanding page, parameter, total or export checks.',
    'reconcile_readback': 'Check the existing attempt against its destination. Do not send the write again.',
    'refresh_state': 'The work changed during the check. Wait for the change to finish before resuming.',
    'reconcile_decisions': 'Reconcile the saved decision summary with this project before using earlier answers.',
    'locate_attempt': 'Locate the reserved or running worker and resume its existing task. Do not dispatch a second copy.',
    'refresh_task_evidence': 'Check the changed task inputs and outputs. Retain the current brief and revalidate affected work.',
    'restore_task': 'Inspect the interrupted task and recover its saved outputs before continuing.',
    'confirm_delivery': 'Check the recorded readback and remaining acceptance evidence before declaring completion.',
    'readback_pending': 'Verify the existing submission at its destination before continuing.',
}

# Native stores remain authoritative for their own operations. This index can
# request reconciliation, never establish success, authenticate a user or authorize.
def _inventory(root, P):
    items = []
    for name, surface in (('.native-write-gate', 'app'), ('.omni-app-native/executions', 'app'),
                          ('.omni-native/executions', 'dashboard')):
        directory = P.no_links(root / name)
        if not directory.exists():
            continue
        P.need(directory.is_dir(), 'invalid_delivery_store')
        for entry in directory.iterdir():
            if name == '.native-write-gate':
                if entry.suffix != '.json':
                    continue
                P.need(HEX.fullmatch(entry.stem), 'invalid_delivery_attempt')
                items.append((surface, entry.relative_to(root).as_posix(), None))
            elif HEX.fullmatch(entry.name):
                parent = P.no_links(entry)
                if os.path.lexists(parent / 'intent.json'):
                    result = next((n for n in ('reconciliation.json', 'receipt.json')
                                   if os.path.lexists(parent / n)), None)
                    items.append((surface, (entry / 'intent.json').relative_to(root).as_posix(), result))
            P.need(len(items) <= 256, 'delivery_inventory_limit')
    return sorted(items)


def _receipts(root, P, candidate):
    scope = P.validation_helper().active()
    inventory = (scope.inventory(('delivery-attempts', str(root)), lambda: _inventory(root, P))
                 if scope else _inventory(root, P))
    unresolved, supplied, staged, bindings = set(), set(), set(), []
    for surface, path, result in inventory:
        intent, raw = P.read_json(P.relative_file(root, path))
        P.need(isinstance(intent, dict), 'invalid_delivery_attempt')
        identity = P.digest(raw)
        bindings.append(identity)
        if result:
            receipt, raw = P.read_json(P.relative_file(root, (Path(path).parent / result).as_posix()))
            bindings.append(P.digest(raw))
            if (isinstance(receipt, dict) and receipt.get('status') == 'readback_matched'
                    and receipt.get('candidate_sha256') == intent.get('candidate_sha256') == Path(path).parent.name
                    and receipt.get('target') == intent.get('target') and isinstance(intent.get('target'), dict)
                    and receipt.get('started_at') == intent.get('started_at') and intent.get('started_at')):
                candidate_path = Path(path).parents[2] / 'candidates' / (Path(path).parent.name + '.json')
                saved = P.read_json(P.relative_file(root, candidate_path.as_posix()))[0]
                if candidate and saved.get('engagement', {}).get('candidate_sha256') == candidate:
                    staged.add(surface)
                continue
        elif path.startswith('.native-write-gate/'):
            binding = intent.get('binding') or {}
            P.need(isinstance(binding, dict) and intent.get('operation_key') == Path(path).stem,
                   'invalid_delivery_attempt')
            proof = P.no_links(root / '.native-readback' / Path(path).name)
            raw = scope.optional(proof, 16384) if scope else (P.read_bytes(proof, 16384) if proof.exists() else None)
            if raw:
                record = P.read_json(proof)[0]
                bindings.append(P.digest(raw))
                if (isinstance(record, dict) and record.get('intent_sha256') == identity
                        and record.get('result') == 'supplied_match' and record.get('action') == binding.get('action')):
                    if candidate and binding.get('engagement', {}).get('candidate_sha256') == candidate:
                        (staged if binding['action'] == 'draft_preview' else supplied).add(surface)
                    continue
        unresolved.add(surface)
    return sorted(unresolved), sorted(supplied), sorted(staged), P.digest(P.canonical(bindings))


def _decide(gate, tasks, surfaces, unresolved, supplied, decisions_current):
    cp = gate['host_checkpoint']
    action = cp['action']
    if tasks.get('incomplete'):
        return 'blocked', 'refresh_state', 'host'
    if unresolved:
        return 'reconcile', 'reconcile_readback', 'native_verifier'
    if not decisions_current:
        return 'blocked', 'reconcile_decisions', 'coordinator'
    if gate.get('status') in {'blocked', 'invalid'}:
        return 'blocked', action, 'coordinator'
    if cp.get('pending_human_decision'):
        return 'awaiting_decision', action, 'user'
    states = {task.get('status') for task in tasks.get('tasks', [])}
    if states & {'active', 'reserved'}:
        return 'waiting_for_worker', 'locate_attempt', 'host'
    if 'interrupted' in states:
        return 'blocked', 'restore_task', 'host'
    if 'stale' in states or any(row.get('review_status') == 'stale' for row in tasks.get('tasks', [])):
        return 'blocked', 'refresh_task_evidence', 'host'
    if action == 'obtain_review_evidence':
        return 'evidence_needed', action, 'reviewer'
    if action == 'revise_candidate':
        return 'revision_needed', action, 'builder'
    if action == 'complete_candidate_reviews':
        return 'evidence_needed', action, 'reviewer'
    if gate.get('release_ready'):
        if supplied and set(supplied) == set(surfaces):
            return 'evidence_needed', 'confirm_delivery', 'native_verifier'
        if surfaces == ['report']:
            return 'ready', 'prepare_report_handoff', 'report_builder'
        return 'complete', 'local_review_complete', 'coordinator'
    if action == 'complete_stage' and gate.get('next_stage') in STEPS:
        action = gate['next_stage']
    return 'ready', action, 'coordinator'


def checkpoint(root, P, gate, tasks, *, since=None):
    root, project = P.load_project(root)
    P.need(project['mode'] == 'net-new' and project.get('stage_gate_policy') == 'data-first-v1',
           'net_new_gated_project_required')
    P.need(since is None or type(since) is str and HEX.fullmatch(since), 'delivery_revision_required')
    cp = gate['host_checkpoint']
    try:
        P.interview_context(root, project)
        decisions_current = True
    except (ValueError, OSError, KeyError, TypeError):
        decisions_current = False
    try:
        unresolved, supplied, staged, receipts = _receipts(root, P, gate.get('candidate_sha256'))
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        unresolved, supplied, staged, receipts = list(project['surfaces']), [], [], None
    state, action, owner = _decide(gate, tasks, project['surfaces'], unresolved, supplied, decisions_current)
    generation = tasks.get('snapshot_generation')
    revision = P.digest(P.canonical({'project': project, 'stage': gate.get('tail_sha256'),
        'findings': gate.get('findings'), 'tasks': generation, 'receipts': receipts,
        'candidate': gate.get('candidate_sha256'), 'choices': gate.get('choice_bindings', {}),
        'review_scopes': cp.get('pending_review_scopes', []),
        'action': action, 'state': state, 'decisions_current': decisions_current}))
    pending = cp.get('pending_review_scopes', [])
    path = P.no_links(root / 'contracts/delivery-wait.json')
    scope = P.validation_helper().active()
    raw = scope.optional(path, 2048) if scope else (P.read_bytes(path, 2048) if path.exists() else None)
    reason = None
    base_revision = revision
    if raw and state not in ('reconcile', 'blocked'):
        wait = P.read_json(path)[0]
        P.need(type(wait) is dict and wait.get('reason') in (*WAITS, 'resume_requested'),
               'delivery_hold_invalid')
        if wait.get('state_digest') == revision and wait['reason'] != 'resume_requested':
            reason = wait['reason']
            state, action, owner = 'paused', reason, 'host'
            revision = P.digest(P.canonical([base_revision, reason]))
    message = WAITS.get(action) or STEPS.get(action, STEPS['resolve_stage_findings'])
    if action in ('complete_candidate_reviews', 'obtain_review_evidence') and pending:
        message += ' Open reviews include ' + ', '.join(pending) + '.'
    previous = since == revision
    refs = ['project.json']
    if 'interview_log' in project and decisions_current:
        refs.append('decisions.md')
    if gate.get('tail_sha256'):
        refs.append('stage-gates.json')
    if project.get('design_intent'):
        refs.append('intent-check')
    if generation and generation.get('ledger_sha256'):
        refs.append('task-operations.json')
    return {'kind': 'net_new_delivery', 'schema_version': 1,
            'base_revision': base_revision, 'work_id': project['id'], 'surfaces': project['surfaces'], 'state_digest': revision,
            'state': state, 'completion_scope': 'local_reviews' if state == 'complete' else None, 'next_action': action, 'owner': owner, 'message': message,
            'reason_code': action, 'stage': gate.get('next_stage'), 'iteration_id': cp.get('iteration_id'),
            'candidate_sha256': gate.get('candidate_sha256'), 'selected_option_id': cp.get('selected_option_id'),
            'valid_refs': refs, 'pending_review_scopes': pending, 'unresolved_attempts': unresolved,
            'draft_readback': staged, 'supplied_readback': supplied, 'unchanged_since': previous, 'retry_automatically': False,
            'approval_scope': 'exact_host_action_required' if state == 'awaiting_authorization' else None,
            'operation_key': P.digest(P.canonical([project['id'], revision, action])),
            'prompt_again': False if previous or reason else None,
            'external_mutations_authorized': False, 'publication_authorized': False,
            'native_verified': False, 'source_payload_included': False}


def plan(root, P, snapshot, request):
    """Resolve a single delivery operation without any authority or dispatch."""
    action = request['action']
    P.need(action in ACTIONS, 'unknown_delivery_action')
    surfaces = snapshot['surfaces']
    surface = request.get('surface')
    if surface is None and len(surfaces) == 1:
        surface = surfaces[0]
    P.need(surface is None or surface in surfaces, 'delivery_surface_mismatch')
    response = dict(snapshot, requested_action=action, surface=surface, planning_only=True,
                    operation_available=False, requires_fresh_preflight=True)
    response['operation_key'] = P.digest(P.canonical([snapshot['state_digest'], action, surface]))
    if request.get('since') is not None and request['since'] != snapshot['state_digest']:
        return dict(response, state='blocked', next_action='refresh_state', message=STEPS['refresh_state'])
    if snapshot['state'] in ('awaiting_decision', 'blocked', 'waiting_for_worker', 'paused'):
        return response
    if action in ('stage', 'publish', 'verify', 'rollback') and not surface:
        return dict(response, state='awaiting_decision', next_action='select_destination',
                    message='Select the output to check. Each destination has its own delivery record.')
    if snapshot['state'] == 'reconcile' and (action != 'verify' or surface not in snapshot['unresolved_attempts']):
        return response
    if action == 'verify' and surface in snapshot['unresolved_attempts']:
        return dict(response, operation_available=True, operation='reconcile',
                    message=STEPS['reconcile_readback'])
    if action in ('review-brief', 'record'):
        if not snapshot['candidate_sha256'] or not snapshot['pending_review_scopes'] or snapshot['state'] != 'evidence_needed':
            return response
        op = 'requests' if action == 'review-brief' else 'preflight'
        return dict(response, operation_available=True, tool='execution_review', operation=op)
    if action in ('build', 'freeze'):
        if snapshot['next_action'] not in ('prepare_candidate', 'revise_candidate'):
            return response
        return dict(response, operation_available=True, tool='execution_assembly' if action == 'build'
                    else 'execution_lifecycle', operation=action)
    if action == 'rollback':
        directory = 'evidence/candidate-history/'
        head_path = P.no_links(root / directory / 'head.json')
        if not head_path.exists():
            return dict(response, state='blocked', next_action='locate_prior_version',
                        message='No frozen version is available. Keep the current destination unchanged.')
        head = P.read_json(head_path)[0]
        depth = P.routing_helper('delivery_workflow').history_check(root, snapshot['work_id'], head)
        candidate = P.read_json(P.relative_file(root, head['path']))[0]
        if depth < 2 or not candidate.get('previous'):
            return dict(response, state='blocked', next_action='locate_prior_version',
                        message='No prior frozen version is available. Keep the current destination unchanged.')
        return dict(response, next_action='compare_prior_version', previous=candidate['previous'],
                    message='Compare the previous frozen output, query bindings and settings. Confirm the actual prior live version before preparing a new reviewed restoration. Separate authorization is required.')
    if surface == 'report':
        if snapshot['next_action'] != 'prepare_report_handoff' and snapshot['state'] not in ('complete', 'awaiting_authorization'):
            return dict(response, supported_native_write=False)
        return dict(response, next_action='prepare_report_handoff', message=STEPS['prepare_report_handoff'],
                    operation='report_preparation', supported_native_write=False)
    if ((surface in snapshot['draft_readback'] and action == 'stage') or
            (surface in snapshot['supplied_readback'] and action in ('stage', 'publish'))):
        return dict(response, state='evidence_needed', next_action='confirm_delivery', message=STEPS['confirm_delivery'])
    if snapshot['state'] not in ('awaiting_authorization', 'complete') and action != 'verify':
        return response
    if action == 'verify':
        if not snapshot['candidate_sha256']:
            return response
        return dict(response, operation_available=True, operation='check_native_evidence',
                    message='Compare the exact output and audience with the destination. Verify requested formats and interactions separately.')
    if action == 'publish' and surface == 'dashboard':
        return dict(response, next_action='verify_publish_capability',
                    message='Confirm a supported dashboard publish path and current approval. A draft update does not publish.')
    operation = ('app-publish' if action == 'publish' else
                 'app-draft' if surface == 'app' else 'dashboard-draft')
    message = ('Recheck the entire current main draft, including queries and controls, before requesting publication.'
               if action == 'publish' else
               'Check for an existing draft and confirm its owner and destination. Update only an authorized matching draft. Direct creation can publish immediately.')
    if os.name == 'nt' and operation == 'app-publish':
        message = ('Check App publishing separately in Start Omni. For the selected API connection, verify '
                   'the reviewed main draft and confirm publication with Windows Hello. '
                   'If unavailable, keep the draft or publish it manually in Omni.')
    return dict(response, operation_available=True, state='awaiting_authorization', owner='host',
                next_action='check_release_authority', operation=operation, message=message,
                approval_scope='exact_host_action_required')


def pause(root, P, request):
    # A hold records only a wait. Clearing it never confers authority to act.
    root, project = P.load_project(root)
    reason = request['reason']
    P.need(project['mode'] == 'net-new' and project.get('delivery_policy') == 'net-new-v1'
           and reason in (*WAITS, 'resume_requested'), 'delivery_hold_reason_required')
    path = P.no_links(root / 'contracts/delivery-wait.json')
    with P.local_file_lock(P.no_links(root / '.delivery-wait.lock'), single_link=True):
        with P.validation_operation(root):
            snapshot = P.routing_helper('execution_bridge').status(root, {'view': 'delivery'})
            P.need(snapshot['state_digest'] == request['state_digest'] and snapshot['state'] not in
                   ('blocked', 'reconcile'), 'delivery_hold_stale')
        # An unrelated event or new wait must not silently clear a refusal.
        P.need(snapshot['state'] != 'paused' or reason in (snapshot['reason_code'], 'resume_requested'),
               'delivery_already_paused')
        value = {'state_digest': snapshot['base_revision'], 'reason': reason}
        if not path.exists() or P.read_json(path)[0] != value:
            P.write_json(path, value, replace=path.exists())
    return {'status': 'refresh_required' if reason == 'resume_requested' else 'paused',
            'retry_automatically': False, 'external_mutations_authorized': False, 'publication_authorized': False}


def render(snapshot):
    # Only fixed guidance and digests go into the managed region. Never render
    # user-provided text, arbitrary paths or a saved authorization as active.
    return '\n'.join((START, '## Resume this build', '', snapshot['message'], '',
                      'Open the current delivery checkpoint before continuing. This note grants no permission.',
                      'Saved state ' + snapshot['state_digest'][:16], END))


def replace_summary(text, block, P):
    P.need(text.count(START) == text.count(END) == 1, 'delivery_summary_markers_required')
    start, finish = text.index(START), text.index(END)
    P.need(start < finish, 'delivery_summary_markers_required')
    return text[:start] + block + text[finish + len(END):]


def refresh(root, P, *, gate=None, hold=None):
    """Update only the managed section. Never obscure a completed action on error."""
    try:
        root, project = P.load_project(root)
        if project['mode'] != 'net-new':
            return 'not_applicable'
        path = P.relative_file(root, 'START_HERE.md')
        with P.local_file_lock(P.no_links(root / '.delivery-summary.lock'), single_link=True):
            content = P.read_bytes(path)
            text = content.decode('utf-8')
            if START not in text:
                return 'unmanaged'
            with P.validation_operation(root):
                if gate is None or not {'host_checkpoint', 'findings', 'tail_sha256', 'release_ready'} <= gate.keys():
                    gate = P.stage_status(root)
                else:
                    journal = P.no_links(root / 'stage-gates.json')
                    if journal.exists():
                        events = P.read_json(journal)[0]['events']
                        if events and events[-1]['sha256'] != gate.get('tail_sha256'):
                            gate = P.stage_status(root)
                tasks = P.routing_helper('task_operations')
                _, current, state, generation = tasks.read_state(root)
                rows = tasks._status_rows(root, current, state)['tasks'] if state['attempts'] else []
                snapshot = checkpoint(root, P, gate, {'snapshot_generation': generation, 'tasks': rows})
            if (hold == 'app_checker_pending' and project.get('delivery_policy') == 'net-new-v1'
                    and snapshot['state'] in ('ready', 'revision_needed')):
                # A missing host capability survives a chat change. Revalidate
                # the revision before writing and never replace another wait.
                pause(root, P, {'state_digest': snapshot['state_digest'], 'reason': hold})
                with P.validation_operation(root):
                    snapshot = P.routing_helper('execution_bridge').status(root, {'view': 'delivery'})
            elif hold in WAITS and snapshot['state'] in ('ready', 'revision_needed'):
                snapshot['message'] = WAITS[hold]
            updated = replace_summary(text, render(snapshot), P).encode('utf-8')
            if updated != content:
                P.need(P.read_bytes(path) == content, 'delivery_summary_changed')
                P.private_write(path, updated, replace=True)
        return 'current'
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError):
        return 'refresh_required'


def retain_readback(root, P, prepared, result, gate):
    """Link a checked capture to one exact submitted App request. No live claims."""
    root, project = P.load_project(root)
    if project.get('delivery_policy') != 'net-new-v1' or project['mode'] != 'net-new':
        return
    kinds = {'native_app_publish_request': ('publish_main_draft', 'exact_publication_readback'),
             'native_app_create_request': ('create_publication', 'exact_create_readback'),
             'native_app_enhancement_request': ('draft_preview', 'exact_draft_readback')}
    expected = kinds.get(prepared.get('kind'))
    if not expected or result.get('status') != expected[1] or result.get('findings'):
        return
    request = dict(prepared['request'])
    request['base_url'] = prepared.get('base_url') or prepared['target']['base_url']
    key = gate.operation_key(prepared, request)
    attempt = P.no_links(root / '.native-write-gate' / (key + '.json'))
    if not attempt.is_file():
        return
    entry, raw = P.read_json(attempt)
    binding = entry['binding']
    P.need(entry.get('operation_key') == key and binding['action'] == expected[0]
           and binding['prepared_sha256'] == gate.A.digest(prepared)
           and binding['request_sha256'] == gate.A.digest(request)
           and binding['engagement']['project_id'] == project['id'], 'delivery_attempt_changed')
    record = {'schema_version': 1, 'intent_sha256': P.digest(raw), 'action': expected[0],
              'result': 'supplied_match', 'native_verified': False, 'approval_granted': False}
    directory = P.no_links(root / '.native-readback')
    if os.name == 'nt':
        win = P.routing_helper('windows_files')
        if not directory.exists():
            win.mkdir_private(directory)
        win.check_private_project(directory)
    else:
        directory.mkdir(mode=0o700, exist_ok=True)
    output = P.no_links(directory / attempt.name)
    if not output.exists():
        P.write_json(output, record)
    P.need(P.read_json(output)[0] == record, 'delivery_readback_conflict')
    return refresh(root, P)


def recover_path(root, P, request):
    """Restore a missing selected output from a relocated byte-identical copy.

    Keep the production binding stable. Never change an existing file, project
    history, stage records or the selected target.
    """
    root, project = P.load_project(root)
    P.need(project['mode'] == 'net-new' and project.get('delivery_policy') == 'net-new-v1'
           and set(request) == {'surface', 'source', 'candidate_sha256'}, 'net_new_recovery_required')
    with P.local_file_lock(P.no_links(root / '.candidate-freeze.lock'), single_link=True):
        # Missing selected bytes make full stage inspection fail by design.
        # Replay the journal for identity only. Never use replay as readiness.
        stages = P.routing_helper('stage_gates')
        journal = P.relative_file(root, stages.JOURNAL)
        state, raw_journal = P.read_json(journal)
        current = stages._replay(root, project, state, P)['candidate']
        candidate = current and current['payload']
        P.need(candidate and candidate.get('candidate_sha256') == request['candidate_sha256'],
               'current_candidate_required')
        head = P.read_json(P.relative_file(root, 'evidence/candidate-history/head.json'))[0]
        P.routing_helper('delivery_workflow').history_check(root, project['id'], head)
        P.need(any(pin['path'] == head['path'] and pin['sha256'] == head['sha256']
                   for pin in candidate['artifacts']), 'candidate_history_changed')
        record = P.read_json(P.relative_file(root, head['path']))[0]
        selected = P.intent_helper().load_selected(root)
        P.need(selected and record['selected_intent'] == project['design_intent'], 'selected_intent_changed')
        matches = [row['candidate_path'] for row in selected['spec']['selections'] if row['surface'] == request['surface']]
        P.need(len(matches) == 1 and isinstance(matches[0], str) and matches[0].startswith('deliverables/')
               and record['artifact_roles'].get(matches[0]) == 'primary', 'selected_output_required')
        path = matches[0]
        P.need('..' not in Path(path).parts and Path(path).as_posix() == path and '\\' not in path
               and ':' not in path, 'selected_output_required')
        destination = P.no_links(root / path)
        source = P.relative_file(root, request['source'])
        P.need(request['source'].startswith('deliverables/') and source.suffix == destination.suffix
               and source != destination and not os.path.lexists(destination), 'recovery_target_must_be_absent')
        data = P.read_bytes(source)
        P.need(any(pin['path'] == path and pin['sha256'] == P.digest(data) for pin in selected['pins'])
               and P.digest(data) == record['artifacts'][path] and P.load_project(root)[1] == project
               and P.read_bytes(journal) == raw_journal and P.intent_helper().load_selected(root) == selected,
               'recovery_binding_changed')
        P.private_write(destination, data)
    return {'status': 'restored', 'current': P.stage_status(root)['status'],
            'publication_authorized': False, 'external_mutations_authorized': False}


def select_intent(root, P, request):
    """Version a supplied intent spec locally. A concept choice remains separate."""
    root, project = P.load_project(root)
    P.need(project.get('delivery_policy') == 'net-new-v1' and project['mode'] == 'net-new'
           and set(request) == {'spec'}, 'explicit_intent_output_required')
    with P.local_file_lock(P.no_links(root / '.delivery-selection.lock'), single_link=True):
        root, project = P.load_project(root)
        helper = P.intent_helper()
        source = P.relative_file(root, request['spec'])
        prior = helper.load_selected(root)
        if prior and prior['spec_file']['path'] == request['spec']:
            current = helper.check(root)
            if (P.digest(P.read_bytes(source)) == prior['spec_file']['sha256']
                    and current.get('status') == 'consistent' and not current.get('stale_paths')):
                return {'selection': project['design_intent'], 'reused': True, 'report': current,
                        'publication_authorized': False}
        index = len(project.get('design_intent_history', [])) + 1
        while index <= 2048:
            output = 'contracts/selected-intent-' + str(index) + '.json'
            if not os.path.lexists(root / output):
                return dict(helper.select(root, source, output), reused=False, publication_authorized=False)
            index += 1
        raise ValueError('delivery_selection_limit')
