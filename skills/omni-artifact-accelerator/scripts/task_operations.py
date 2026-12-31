"""Local OAA task reservations, evidence checkpoints and offline status.

No worker launch, liveness inference, billing, native validation or publication.
"""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import copy
import html
import importlib.util
import os
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location('operations_project', Path(__file__).with_name('analyst_project.py'))
ap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ap)
rules = ap.routing_helper()


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def locked(root):
    ap.validation_helper().before_mutation()
    root, project = ap.load_project(root)
    lock = ap.no_links(root / '.task-operations.lock')
    with ap.local_file_lock(lock, wait=True):
        path = ap.no_links(root / 'task-operations.json')
        state = ap.read_json(path)[0] if path.exists() else {
            'schema_version': 1, 'project_id': project['id'], 'max_workers': 2, 'attempts': [], 'reuse_count': 0}
        ap.need(state.get('schema_version') == 1 and state.get('project_id') == project['id'], 'Invalid task ledger')
        before = copy.deepcopy(state)
        yield root, project, state
        if state != before:
            state['updated_at'] = now()
            # The first ledger write must also be atomic while holding the lock.
            import tempfile
            import json
            payload = json.dumps(state, indent=2, allow_nan=False).encode()
            ap.need(len(payload) <= ap.MAX_BYTES, 'Task ledger exceeds the readable size limit; retain it and start a linked scope')
            if os.name == 'nt':
                ap.private_write(path, payload, replace=path.exists())
                return
            fd_tmp, temp = tempfile.mkstemp(prefix='.operations-', dir=root)
            try:
                with os.fdopen(fd_tmp, 'wb') as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, path)
                directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)


def capture(root, paths):
    rules.strings(paths, nonempty=True)
    return {path: ap.digest(ap.read_bytes(ap.relative_file(root, path))) for path in paths}


def read_packet(root, project, path):
    packet, raw = ap.read_json(ap.relative_file(root, path))
    ap.need(packet.get('kind') == 'analyst_task_packet' and packet.get('project_id') == project['id'], 'Wrong project packet')
    assignment = rules.bind_assignment(packet.get('assignment'), task_id=packet['task_id'], role=packet['role'])
    ap.need(packet.get('assignment_sha256') == rules.fingerprint(assignment), 'Assignment fingerprint differs')
    inputs = {r['path']: r['sha256'] for r in packet['inputs']}
    ap.need(len(inputs) == len(packet['inputs']) and assignment['input_bindings'] == inputs, 'Packet input bindings differ')
    size = 0
    for record in packet['inputs']:
        source = ap.relative_file(root, record['path'])
        raw_input = ap.read_bytes(source)
        size += len(raw_input)
        ap.need(size <= ap.PACKET_BYTES, 'Packet input budget exceeded')
        ap.need(ap.digest(raw_input) == record['sha256'], 'Packet inputs changed; prepare a revised assignment')
        ap.need(type(record['bytes']) is int and record['bytes'] == len(raw_input), 'Packet input size differs')
    ap.need(packet.get('input_bytes') == size, 'Packet total input size differs')
    for record in project['sources'] + project['artifacts']:
        if record['path'] in inputs:
            ap.need(record['sha256'] == inputs[record['path']], 'Registered source changed')
    if project.get('dma_import') and project['dma_import'].get('catalog_path') in inputs:
        upstream = project['dma_import']
        _, original = ap.read_json(upstream['original_path'])
        ap.need(ap.digest(original) == upstream['original_sha256'], 'Selected DMA handoff changed')
    ap.need(set(assignment['dependencies'].values()) <= set(inputs.values()), 'Unbound dependency version')
    ap.need(not rules.outputs_overlap(assignment['outputs'], list(inputs)) and
            not any(p.casefold().startswith(('inputs/', 'contracts/', 'tasks/', 'evidence/')) for p in assignment['outputs']), 'Outputs overlap retained evidence')
    ap.need(not rules.outputs_overlap(assignment['outputs'], [r['path'] for r in project['sources']]), 'Outputs overlap registered source evidence')
    report = ap.packet_check(root, path)
    ap.need(report["status"] == "consistent",
            "Task packet changed or context changed; prepare a revised assignment: " + str(report["findings"]))
    return assignment, ap.digest(raw)


def attempt(state, identity):
    rules.text(identity)
    result = next((a for a in state['attempts'] if a['attempt_id'] == identity), None)
    ap.need(result is not None, 'Unknown task attempt')
    return result


def current(root, record):
    try:
        return bool(record['outputs']) and capture(root, list(record['outputs'])) == record['outputs']
    except (ValueError, OSError):
        return False


def context_receipt(root, project, packet, receipt=None):
    if receipt is None:
        ap.need(project.get('context_policy') != 'bounded-context-v1',
                'Bounded context receipt required before managed dispatch')
        return None
    report = ap.routing_helper('context_packets').check(root, receipt, packet)
    ap.need(report['status'] == 'consistent', 'Context receipt or pinned inputs changed; rebuild the bounded context')
    return dict(report, receipt_sha256=ap.digest(ap.read_bytes(ap.relative_file(root, report['receipt_path']))))


def check_context(root, project, record):
    saved = record.get('context')
    current_context = context_receipt(root, project, record['packet'], saved['receipt_path'] if saved else None)
    ap.need(saved == current_context, 'Reserved bounded context changed; retain the old attempt and prepare a new one')
    return current_context


def claim(root, request):
    ap.need(set(request) <= {'attempt_id', 'packet', 'execution_mode', 'context_receipt'} and {'attempt_id', 'packet'} <= set(request), 'Invalid claim fields')
    rules.text(request['attempt_id'])
    mode = request.get('execution_mode', 'specialist')
    ap.need(mode in {'inline', 'specialist'}, 'Invalid execution mode')
    with locked(root) as (root, project, state):
        assignment, packet_sha = read_packet(root, project, request['packet'])
        revision = rules.fingerprint(assignment)
        active = [a for a in state['attempts'] if a['status'] == 'active']
        for record in active:
            if record['task_id'] == assignment['task_id']:
                ap.need(record['revision'] == revision and record['packet_sha256'] == packet_sha,
                        'Checkpoint the active attempt before revising scope or context')
                saved_context = check_context(root, project, record)
                if request.get('context_receipt'):
                    proposed = context_receipt(root, project, request['packet'], request['context_receipt'])
                    ap.need(saved_context and saved_context['task_sha256'] == proposed['task_sha256'],
                            'Checkpoint the active attempt before revising context')
                return {'action': 'already_active', 'attempt_id': record['attempt_id'],
                        'qualification': 'Reuse the known host worker; unknown liveness is not permission to replace it'}
            ap.need(not rules.outputs_overlap(assignment['outputs'], record['assignment']['outputs']), 'Output already owned by active work')
        for record in reversed(state['attempts']):
            if record['task_id'] == assignment['task_id'] and record['revision'] == revision and record['status'] == 'outputs_recorded' and current(root, record):
                try:
                    saved_assignment, saved_pin = read_packet(root, project, record['packet'])
                    ap.need(saved_assignment == assignment and saved_pin == packet_sha == record['packet_sha256'], 'Previous packet context differs')
                    saved_context = check_context(root, project, record)
                    if request.get('context_receipt'):
                        proposed = context_receipt(root, project, request['packet'], request['context_receipt'])
                        ap.need(saved_context and saved_context['task_sha256'] == proposed['task_sha256'], 'Previous task context differs')
                except (ValueError, OSError, KeyError):
                    continue
                state['reuse_count'] += 1
                return {'action': 'reuse', 'attempt_id': record['attempt_id'], 'outputs': record['outputs'],
                        'qualification': 'Current files reused; prior validation status is unchanged'}
        ap.need(mode == 'inline' or sum(a['execution_mode'] == 'specialist' for a in active) < state['max_workers'], 'Specialist concurrency limit reached')
        ap.need(all(a['attempt_id'] != request['attempt_id'] for a in state['attempts']), 'Attempt ID already used')
        ap.need(len(state['attempts']) < 20000, 'Task history limit reached')
        context = context_receipt(root, project, request['packet'], request.get('context_receipt'))
        previous = next((a['attempt_id'] for a in reversed(state['attempts']) if a['task_id'] == assignment['task_id'] and a['revision'] == revision and a['status'] == 'interrupted'), None)
        record = {'attempt_id': request['attempt_id'], 'task_id': assignment['task_id'], 'revision': revision,
                  'assignment': assignment, 'packet': request['packet'], 'packet_sha256': packet_sha,
                  'status': 'active', 'execution_mode': mode, 'started_at': now(), 'outputs': {},
                  'resumes_attempt_id': previous, 'dispatch': None}
        if context:
            record['context'] = context
        ap.routing_helper('execution_efficiency').require_no_loop(root, state, record)
        state['attempts'].append(record)
        return {'action': 'dispatch', 'attempt_id': record['attempt_id'], 'revision': revision,
                'resumes_attempt_id': previous, 'qualification': 'Reservation only; the host must invoke a bounded worker'}


def prepare_dispatch(root, request):
    ap.need(set(request) == {'attempt_id'}, 'Invalid dispatch preflight fields')
    # Observation only: reserve/launch still recheck under the unchanged writer lock.
    with ap.validation_operation(root):
        root, project, state, _ = read_state(root)
        record = attempt(state, request['attempt_id'])
        ap.need(record['status'] == 'active', 'Dispatch needs an active reservation')
        assignment, pin = read_packet(root, project, record['packet'])
        ap.need(assignment == record['assignment'] and pin == record['packet_sha256'], 'Reserved packet changed')
        context = check_context(root, project, record)
        ap.routing_helper('execution_efficiency').require_no_loop(root, state, record)
        result = {'status': 'ready', 'attempt_id': record['attempt_id'], 'agents_dispatched': False,
                  'context': context, 'context_mode_requested': 'fresh' if context else 'unknown'}
    return result


def record_dispatch(root, request):
    ap.need(set(request) == {'attempt_id', 'host_run_reference', 'observed_model', 'observed_effort', 'requested_model',
                            'requested_effort', 'execution_mode', 'fallback_reason'}, 'Invalid dispatch fields')
    with locked(root) as (root, project, state):
        record = attempt(state, request['attempt_id'])
        ap.need(record['status'] == 'active', 'Dispatch needs an active reservation')
        ap.need(not record.get('host_launch'), 'Managed launch observations must use host reconciliation')
        assignment, packet_sha = read_packet(root, project, record['packet'])
        ap.need(assignment == record['assignment'] and packet_sha == record['packet_sha256'], 'Reserved packet changed')
        check_context(root, project, record)
        ap.routing_helper('execution_efficiency').require_no_loop(root, state, record)
        ap.need(request['execution_mode'] == record['execution_mode'], 'Execution mode differs')
        rules.text(request['host_run_reference'])
        for key in ('observed_model', 'observed_effort', 'requested_model', 'requested_effort', 'fallback_reason'):
            if request[key] is not None:
                rules.text(request[key])
        if request['execution_mode'] == 'inline':
            rules.text(request['fallback_reason'])
        receipt = {**copy.deepcopy(request), 'assurance': 'host_reported', 'execution_verified': False}
        ap.need(record['dispatch'] is None or record['dispatch'] == receipt, 'Dispatch receipt is immutable')
        record['dispatch'] = receipt
        return receipt


def observe_command(root, request):
    """Register an owned command before launch and attach a terminal host observation on return."""
    keys = {'attempt_id', 'command_ref', 'state'}
    ap.need(isinstance(request, dict) and keys <= request.keys() <= keys | {'evidence_path'},
            'Invalid command observation')
    ref, state_label = request['command_ref'], request['state']
    rules.text(ref)
    ap.need(len(ref) <= 256 and state_label in {'running', 'completed', 'failed', 'cancelled'},
            'Invalid command identity or state')
    with locked(root) as (root, project, ledger):
        record = attempt(ledger, request['attempt_id'])
        ap.need(record['status'] == 'active', 'Background work must belong to an active attempt')
        commands = record.setdefault('commands', {})
        prior = commands.get(ref)
        if state_label == 'running':
            ap.need('evidence_path' not in request and (prior is None or prior['state'] == 'running'),
                    'Terminal command identity cannot be reused')
            ap.need(prior or len(commands) < 256, 'Too many commands in one assignment')
            if not prior:
                commands[ref] = {'state': 'running', 'observed_at': now()}
        else:
            ap.need(prior and 'evidence_path' in request, 'Register the command and retain its terminal observation')
            pins = capture(root, [request['evidence_path']])
            ap.need(prior['state'] == 'running' or (prior['state'] == state_label and prior['evidence'] == pins),
                    'Terminal command observation differs')
            if prior['state'] == 'running':
                commands[ref] = {'state': state_label, 'evidence': pins, 'observed_at': now()}
        return {'command_ref': ref, 'state': commands[ref]['state'], 'assurance': 'host_reported'}


def reconcile_commands(root, record, require_success):
    for command in record.get('commands', {}).values():
        ap.need(command['state'] != 'running', 'An owned command is still running; wait or reconcile cancellation')
        ap.need(not require_success or command['state'] == 'completed',
                'Failed commands require an interrupted checkpoint before a new attempt')
        ap.need(capture(root, list(command['evidence'])) == command['evidence'], 'Terminal command evidence changed')


def checkpoint(root, request):
    ap.need(set(request) == {'attempt_id', 'status', 'reason', 'outputs'}, 'Invalid checkpoint fields')
    ap.need(request['status'] in {'interrupted', 'outputs_recorded'}, 'Invalid checkpoint status')
    rules.text(request['reason']); rules.strings(request['outputs'])
    with locked(root) as (root, project, state):
        record = attempt(state, request['attempt_id'])
        ap.need(record['status'] == 'active', 'Checkpoint requires active work')
        reconcile_commands(root, record, request['status'] == 'outputs_recorded')
        launch = record.get('host_launch')
        if launch:
            ap.need(launch['status'] in {'completed', 'failed', 'cancelled', 'absent'},
                    'Reconcile host termination before releasing output ownership')
            if request['status'] == 'outputs_recorded':
                ap.need(launch['status'] == 'completed', 'Completed outputs require observed host completion')
        ap.need(set(request['outputs']) <= set(record['assignment']['outputs']), 'Unassigned checkpoint output')
        outputs = capture(root, request['outputs']) if request['outputs'] else {}
        if request['status'] == 'outputs_recorded':
            assignment, pin = read_packet(root, project, record['packet'])
            ap.need(assignment == record['assignment'] and pin == record['packet_sha256'], 'Assignment changed during work')
            check_context(root, project, record)
            ap.need(set(outputs) == set(assignment['outputs']), 'Completed work requires every assigned output')
        record.update(status=request['status'], reason=request['reason'], outputs=outputs, checkpoint_at=now())
        return {'status': record['status'], 'outputs': outputs, 'native_verified': False}


def review_work(root, request):
    ap.need(type(request) is dict and {'attempt_id', 'action'} <= set(request)
            <= {'attempt_id', 'action', 'changes', 'dependency_state', 'result', 'correction_attempt_id'}, 'Invalid review request')
    with locked(root) as (root, project, state):
        record = attempt(state, request['attempt_id'])
        ap.need(record.get('assignment'), 'Review requires an explicit assignment')
        action = request['action']
        if action != 'status':
            reconcile_commands(root, record, require_success=action != 'correct')
        paths = record['assignment']['outputs']
        artifacts = capture(root, paths)
        assignment, pin = read_packet(root, project, record['packet'])
        ap.need(assignment == record['assignment'] and pin == record['packet_sha256'], 'Review assignment changed')
        if action == 'start':
            ap.need(record['status'] != 'outputs_recorded' or artifacts == record['outputs'], 'Review candidate differs from recorded checkpoint')
            ap.need('review' not in record, 'Review already started; use its existing result or revise')
            record['review'] = rules.start_review(assignment, artifacts, request.get('changes'), request.get('dependency_state', 'known'),
                                                 (record['dispatch'] or {}).get('host_run_reference'))
        elif action == 'record':
            ap.need(artifacts == record['review']['artifacts'], 'Candidate changed before review recording')
            record['review'] = rules.record_review(record['review'], request['result'])
        elif action == 'revise':
            ap.need(record['status'] == 'active' and record.get('corrects_attempt_id'), 'Reserve the correction attempt before revising')
            builder = (record['dispatch'] or {}).get('host_run_reference')
            ap.need(builder, 'Record the correction worker before revising the review')
            record['review'] = rules.revise_review(record['review'], artifacts, builder)
        elif action == 'correct':
            identity = request.get('correction_attempt_id')
            rules.text(identity)
            decision = rules.review_decision(record['review'], artifacts)
            ap.need(decision['action'] == 'correct', 'Collect all reviews before reserving correction')
            ap.need(not record.get('corrected_by_attempt_id'), 'Correction already reserved; reuse its recorded attempt')
            ap.need(not any(a['attempt_id'] == identity for a in state['attempts']), 'Correction attempt ID already used')
            active = [a for a in state['attempts'] if a['status'] == 'active' and a is not record]
            ap.need(all(not rules.outputs_overlap(assignment['outputs'], a['assignment']['outputs']) for a in active), 'Correction outputs already owned')
            ap.need(record['execution_mode'] == 'inline' or sum(a['execution_mode'] == 'specialist' for a in active) < state['max_workers'], 'Specialist concurrency limit reached')
            ap.need(len(state['attempts']) < 20000, 'Task history limit reached')
            successor = copy.deepcopy(record)
            successor.update(attempt_id=identity, status='active', outputs={}, started_at=now(), dispatch=None,
                             corrects_attempt_id=record['attempt_id'])
            for key in ('checkpoint_at', 'reason', 'review_decision', 'corrected_by_attempt_id'):
                successor.pop(key, None)
            successor.pop('usage_observation', None)
            successor.pop('host_launch', None)
            successor.pop('commands', None)
            ap.need(not record.get('host_launch') or record['host_launch']['status'] in {'completed', 'failed', 'cancelled', 'absent'},
                    'Reconcile host termination before reserving a correction')
            if record['status'] == 'active':
                record.update(status='interrupted', reason='Correction moved to a separately reserved attempt', checkpoint_at=now())
            record['corrected_by_attempt_id'] = identity
            state['attempts'].append(successor)
            return {'action': 'dispatch', 'attempt_id': identity, 'findings': decision['findings'], 'agents_dispatched': False}
        else:
            ap.need(action == 'status', 'Unknown review action')
        decision = rules.review_decision(record['review'], artifacts)
        record['review_decision'] = decision
        return {'review': record['review'], 'decision': decision}


@contextmanager
def _read_lock(root):
    """Only ledger/project capture uses this shared lock; no expensive validators."""
    root = ap.no_links(root)
    path = ap.no_links(root / '.task-operations.lock')
    started = time.perf_counter()
    with ap.local_file_lock(path, shared=True, wait=True):
        ap.validation_helper().lock_wait(time.perf_counter() - started)
        yield root


def _generation(root):
    helper = ap.validation_helper()
    project = helper.fresh_read(root / 'project.json', ap.MAX_BYTES)
    try:
        ledger = helper.fresh_read(root / 'task-operations.json', ap.MAX_BYTES)
    except FileNotFoundError:
        ledger = None
    return {'project_sha256': ap.digest(project),
            'ledger_sha256': ap.digest(ledger) if ledger is not None else None}


def read_state(root):
    """Read-only ledger snapshot. Callers must not use it to reserve or launch."""
    with _read_lock(root) as root:
        root, project = ap.load_project(root)
        path = root / 'task-operations.json'
        scope = ap.validation_helper().active()
        raw = scope.optional(path, ap.MAX_BYTES) if scope is not None else (
            ap.read_bytes(path) if path.exists() else None)
        state = ap.read_json(path)[0] if raw is not None else {
            'schema_version': 1, 'project_id': project['id'], 'max_workers': 2, 'attempts': [], 'reuse_count': 0}
        ap.need(state.get('schema_version') == 1 and state.get('project_id') == project['id'], 'Invalid task ledger')
        generation = {'project_sha256': ap.digest(ap.read_bytes(root / 'project.json')),
                      'ledger_sha256': ap.digest(raw) if raw is not None else None}
    return root, project, state, generation


def _status_rows(root, project, state):
    latest = {a['task_id']: a for a in state['attempts']}
    rows = []
    for record in latest.values():
        assignment = record['assignment']
        stale = False
        try:
            value, pin = read_packet(root, project, record['packet'])
            stale = value != assignment or pin != record['packet_sha256']
        except (ValueError, OSError):
            stale = True
        observed_outputs = None
        if record['status'] == 'outputs_recorded' or record.get('review'):
            try:
                observed_outputs = capture(root, assignment['outputs'])
            except (ValueError, OSError):
                if record['status'] == 'outputs_recorded':
                    stale = True
        if record['status'] == 'outputs_recorded' and observed_outputs != record['outputs']:
            stale = True
        state_label = 'stale' if stale else ('reserved' if record['status'] == 'active' and not record['dispatch'] else record['status'])
        review = {'action': 'unverified'}
        if record.get('review') and not stale:
            if observed_outputs is None:
                review = {'action': 'stale'}
            else:
                try:
                    review = rules.review_decision(record['review'], observed_outputs)
                except (ValueError, OSError):
                    review = {'action': 'stale'}
        rows.append({'task_id': record['task_id'], 'domain_id': assignment['domain_id'], 'stage': assignment['stage'],
                     'role': assignment['role'], 'status': state_label, 'authoring_mode': assignment['authoring_mode'],
                     'running_command_refs': [ref for ref, command in record.get('commands', {}).items() if command['state'] == 'running'],
                     'outputs': list(record['outputs']), 'unknowns': assignment['unknowns'], 'review_status': review['action'],
                     'next_action': 'Refresh changed evidence' if stale else review.get('reason') or
                        ('Invoke or locate the reserved host worker' if state_label == 'reserved' else
                         'Resume from checkpoint' if state_label == 'interrupted' else 'Review candidate outputs and outstanding decisions')})
    result = {'snapshot_at': now(), 'tasks': rows, 'reuse_count': state['reuse_count'], 'execution_verified': False,
              'qualification': 'Offline snapshot. Reserved work is not execution; recorded outputs are not native validation or approval.'}
    return result


def status(root, output=None, *, include_stage=False):
    helper = ap.validation_helper()
    result = None
    # The bridge already holds a read scope with final gate + file verification.
    # Never reuse observations between retries or across a mutation.
    shared = include_stage and helper.active() is not None
    for retry in range(2):
        try:
            with (nullcontext() if shared else ap.validation_operation(root)):
                root, project, state, generation = read_state(root)
                # Gate/provider/freshness decisions themselves are never cached.
                gates = ap.stage_status(root) if include_stage or project.get('stage_gate_policy') else None
                result = _status_rows(root, project, state)
                if include_stage:
                    result['stage_report'] = gates
                with _read_lock(root):
                    if _generation(root) != generation:
                        raise helper.Changed('validation_task_generation_changed')
                result.update(status='consistent', snapshot_generation=generation,
                              retry_count=retry, incomplete=False)
            break
        except helper.Changed:
            if shared:
                raise
            result = None
    if result is None:
        result = {'status': 'changed', 'snapshot_at': now(), 'tasks': [], 'reuse_count': None,
                  'snapshot_generation': None, 'retry_count': 1, 'incomplete': True,
                  'findings': ['state_changed_during_status'], 'execution_verified': False,
                  'qualification': 'Inputs changed during both bounded reads; no current task status is asserted.',
                  'next_action': 'Retry status after the ongoing change completes; do not infer completion or redispatch.'}
    if output:
        rows = result['tasks']
        rules.output_path(output)
        destination = ap.no_links(root / output)
        ap.need(destination.parent.is_dir() and destination.suffix == '.html', 'Existing status directory and HTML path required')
        if destination.exists():
            ap.need(destination.read_text(encoding='utf-8').startswith('<!doctype html><!-- oaa-task-status-v1 -->'), 'Do not overwrite unrelated HTML')
        esc = lambda value: html.escape(str(value), quote=True)
        from urllib.parse import quote
        def extras(row):
            links = []
            for path in row['outputs']:
                href = quote(os.path.relpath(root / path, destination.parent), safe='/')
                links.append('<a href="' + esc(href) + '">' + esc(path) + '</a>')
            return '<td>' + '<br>'.join(links) + '</td><td>' + '<br>'.join(esc(v) for v in row['unknowns']) + '</td>'
        body = ''.join('<tr>' + ''.join('<td>' + esc(row[key]) + '</td>' for key in ('domain_id', 'task_id', 'stage', 'role', 'status', 'authoring_mode', 'review_status', 'next_action')) + extras(row) + '</tr>' for row in rows)
        page = '<!doctype html><!-- oaa-task-status-v1 --><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'"><title>Task progress</title><style>body{font:18px system-ui;margin:2rem;line-height:1.5}main{max-width:1200px;margin:auto}table{border-collapse:collapse;min-width:800px}th,td{padding:12px;border:1px solid #ccd;text-align:left;vertical-align:top}.scroll{overflow:auto}small{color:#555}</style><main><h1>Task progress</h1><p>' + esc(result['qualification']) + '</p><small>Snapshot ' + esc(result['snapshot_at']) + '</small><div class="scroll"><table><tr>' + ''.join('<th>' + title + '</th>' for title in ('Domain', 'Task', 'Stage', 'Specialist', 'Progress', 'Candidate', 'Review', 'Next action', 'Recorded outputs', 'Open questions')) + '</tr>' + body + '</table></div></main></html>'
        ap.private_write(destination, page.encode('utf-8'), replace=destination.exists())
        entry = ap.relative_file(root, 'START_HERE.md')
        link = '\n- [Task progress and recorded outputs](<' + quote(output, safe='/') + '>)\n'
        with ap.local_file_lock(ap.no_links(root / '.delivery-summary.lock'), single_link=True, wait=True):
            content = ap.read_bytes(entry)
            if link.encode('utf-8') not in content:
                ap.private_write(entry, content + link.encode('utf-8'), replace=True)
        result['html'] = output
    return result
