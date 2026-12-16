"""Opt-in BI Importer handoff. CLI is local-only, mutating calls require a qualified host."""
import argparse
import base64
import copy
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets

_spec = importlib.util.spec_from_file_location("bi_import_project", Path(__file__).with_name("analyst_project.py"))
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

RECEIPT = 'evidence/bi-import.json'
CONTENT, MODEL = 'import-bi-content', 'import-bi-model'
STATUS, MAPPING = 'get-bi-import', 'get-bi-import-mapping'
FORMATS = {
    'sigma': {'.json'}, 'looker': {'.lkml', '.zip'}, 'powerbi': {'.pbix', '.pbit'},
    'tableau': {'.twb', '.tds', '.twbx', '.tdsx'},
}
BINARY = {'.zip', '.pbix', '.pbit', '.twbx', '.tdsx'}
TERMINAL = {'failed', 'rejected', 'cancelled', 'released', 'not_submitted'}
REMOTE = {'READY_FOR_REVIEW': 'review_required', 'COMPLETE': 'review_required',
          'FAILED': 'failed', 'REJECTED': 'rejected', 'CANCELLED': 'cancelled',
          'BUILDING_DASHBOARD': 'started', 'TRANSLATING': 'started'}
RISKS = {'ai_reconstruction', 'missing_objects', 'access_gaps'}
RUN_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,255}\Z')


def need(ok, code):
    if not ok:
        raise ValueError('bi_import.' + code)


def digest(value):
    return P.digest(P.canonical(value))


def text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.strip() == value and value.isprintable()


def valid_id(value):
    return type(value) is str and RUN_ID.fullmatch(value)


def _context(root):
    root, project = P.load_project(root)
    route = project.get('migration_route')
    need(project['mode'] == 'migration' and type(route) is dict and route.get('method') == 'importer'
         and route.get('coordinator') == 'oaa', 'explicit_importer_decision_required')
    return root, project, route


def _files(root, platform, pins):
    """Retain the checked bytes for submission. Never follow paths or extract archives."""
    need(type(pins) is list and 1 <= len(pins) <= 100, 'export_pins_required')
    names, files, total = set(), [], 0
    for pin in pins:
        need(type(pin) is dict and set(pin) == {'path', 'sha256'} and text(pin['path'])
             and pin['path'].startswith('inputs/'), 'export_pin_required')
        path = P.relative_file(root, pin['path'])
        ext = path.suffix.casefold()
        need(path.name.casefold() not in names and ext in FORMATS[platform], 'unsupported_or_duplicate_export')
        names.add(path.name.casefold())
        raw = P.read_bytes(path)
        total += len(raw)
        need(raw and total <= P.MAX_BYTES and pin['sha256'] == P.digest(raw), 'export_changed_or_too_large')
        file = {'name': path.name}
        if ext in BINARY:
            need(raw.startswith(b'PK\x03\x04'), 'invalid_binary_export')
            file['content_base64'] = base64.b64encode(raw).decode('ascii')
        else:
            try:
                value = raw.decode('utf-8-sig')
                if ext == '.json':
                    spec = json.loads(value, object_pairs_hook=P.reject_duplicate)
                    P.canonical(spec)
                    need(type(spec) is dict and spec, 'sigma_definition_required')
                else:
                    need(value.strip(), 'empty_export')
            except (ValueError, RecursionError):
                raise ValueError('bi_import.invalid_text_export') from None
            P.routing_helper('context_packets').scan(raw)
            file['text'] = value
        files.append(file)
    return files


def _plan(root, project, route, request):
    fields = {'schema_version', 'operation', 'files', 'objects'}
    need(type(request) is dict and fields <= set(request) <= fields | {'mapping_run_id'}
         and type(request['schema_version']) is int and request['schema_version'] == 1, 'invalid_request')
    operation, objects = request['operation'], request['objects']
    need(operation in (MODEL, CONTENT), 'unsupported_operation')
    R = P.routing_helper('migration_route')
    R.require_operation(root, 'import_content' if operation == CONTENT else 'import_model', 'omni', operation)
    need(operation == MODEL or route['destination'] == 'dashboard', 'content_requires_dashboard')
    platform = route['source_platform'].casefold().replace('_', '').replace('-', '')
    need(platform in FORMATS, 'unsupported_source')
    need(type(objects) is dict and objects and set(objects) == set(route['source_ids'])
         and all(text(name) for name in objects.values())
         and len(set(objects.values())) == len(objects), 'selected_source_names_required')
    if 'mapping_run_id' in request:
        need(operation == CONTENT and valid_id(request['mapping_run_id']), 'invalid_mapping_run')
    target = route['target']
    need(all(text(target.get(key)) for key in ('tenant', 'model', 'connection')), 'target_required')
    request = copy.deepcopy(request)
    P.routing_helper('context_packets').scan(P.canonical(request))
    files = _files(root, platform, request['files'])
    names = [request['objects'][key] for key in route['source_ids']]
    params = {'model_id': target['model']}
    if operation == MODEL:
        params['topics'] = names
    else:
        params['dashboards'] = names
        if 'mapping_run_id' in request:
            params['mapping_run_id'] = request['mapping_run_id']
    plan = {
        'schema_version': 1, 'project_id': project['id'], 'route_id': route['route_id'],
        'route_sha256': digest(route), 'source_platform': platform, 'revision': route['revision'],
        'wave_sha256': R.check_scope(root, project), 'target': target, 'operation': operation,
        'target_revision': route['target_revision'], 'model_fit': route['model_fit'], 'gap_ids': route['gap_ids'],
        'destination': route['destination'], 'files': request['files'], 'objects': request['objects'],
        'parameters': params, 'transfer': 'Send only the listed exports to the selected Omni tenant.',
        'writes': ('New review branch for the listed topics. No dashboards.' if operation == MODEL else
                   'Build the listed dashboards. Review possible branch additions and AI reconstruction.'),
        'review': 'Inspect fidelity, mapping, exclusions, access, saved queries and filter states before any acceptance.',
    }
    return plan, dict(params, files=files)


def _attest(host, method, binding):
    """Only a startup-supplied host can provide grants. Never accept a receipt as authority."""
    challenge = dict(binding, challenge=secrets.token_hex(24))
    try:
        answer = getattr(host, method)(copy.deepcopy(challenge))
    except Exception:
        raise ValueError('bi_import.host_verification_unavailable') from None
    need(type(answer) is dict and answer.get('binding_sha256') == digest(challenge),
         'host_binding_mismatch')
    return answer


def _check(host, plan):
    report = _attest(host, 'inspect_import', plan)
    required = {'export_definition', 'target_access', 'selected_scope', 'single_writer'}
    if plan['operation'] == CONTENT:
        required.add('mapping_run' if 'mapping_run_id' in plan['parameters'] else 'shared_model_bindings')
    else:
        required.add('branch_creation')
    need(type(report.get('operations')) is list and all(
        op in report['operations'] for op in (plan['operation'], STATUS, MAPPING)), 'operations_unavailable')
    need(type(report.get('checks')) is list and all(k in report['checks'] for k in required),
         'verify_definition_scope_access_and_mapping')
    risks = report.get('risks')
    need(type(risks) is list and all(type(x) is str and x in RISKS for x in risks), 'risk_review_required')
    need(plan['operation'] != CONTENT or 'access' not in plan['gap_ids'] or 'access_gaps' in risks,
         'access_gap_decision_required')
    return dict(plan, risks=sorted(set(risks)))


def preflight(root, request, host=None):
    """No upload. A local result can never grant authority or prove adapter compatibility."""
    root, project, route = _context(root)
    plan, _ = _plan(root, project, route, request)
    if host is not None:
        plan = _check(host, plan)
    return {'status': 'needs_host_verification' if host is None else 'needs_operation_approval',
            'plan': plan, 'plan_sha256': digest(plan), 'transfer_authorized': False}


def _read(root, project, route):
    if not os.path.lexists(root / RECEIPT):
        return None
    saved = P.read_json(P.relative_file(root, RECEIPT))[0]
    need(type(saved) is dict and type(saved.get('receipt')) is dict
         and digest(saved['receipt']) == saved.get('sha256'), 'receipt_changed')
    record = saved['receipt']
    need(record.get('schema_version') == 1 and record.get('project_id') == project['id']
         and record.get('route_sha256') == digest(route) and record.get('operation') in (CONTENT, MODEL)
         and record.get('status') in (*TERMINAL, 'started', 'submitting', 'uncertain', 'review_required')
         and (record['status'] in ('submitting', 'uncertain', 'not_submitted') or valid_id(record.get('run_id'))),
         'receipt_mismatch')
    return record


def _summary(record):
    if record is None:
        return {'status': 'not_started', 'pending': False}
    return {**record, 'pending': record['status'] not in TERMINAL,
            'verified_delivery': False, 'acceptance_authorized': False}


def _save(root, record, *, new=False):
    record['updated_at'] = datetime.now(timezone.utc).isoformat()
    P.write_json(root / RECEIPT, {'receipt': record, 'sha256': digest(record)}, replace=not new)
    return _summary(record)


def status(root):
    """Read the last local observation without contacting Omni or opening an export."""
    return _summary(_read(*_context(root)))


def _invoke(host, operation, payload, binding):
    # The host must enforce the exact authenticated tenant, run and operation.
    # Never log a raw tool response, transport exception, or source values.
    try:
        reply = host.invoke_import(operation, copy.deepcopy(payload), copy.deepcopy(binding))
        if type(reply) is dict:
            return reply
    except Exception:
        pass
    return {}


def start(root, request, host):
    """Submit at most once for this route, even if the process dies mid-call."""
    root, _, _ = _context(root)
    R = P.routing_helper('migration_route')
    with R.writer(root, 'importer'):
        root, project, route = _context(root)
        prior = _read(root, project, route)
        if prior is not None:
            need(digest(request) == prior['request_sha256'], 'existing_run_reconcile_first')
            return _summary(prior)
        request = copy.deepcopy(request)
        plan, payload = _plan(root, project, route, request)
        if plan['operation'] == CONTENT:
            plan['stage_tail_sha256'] = P.stage_require(root, 'build')['tail_sha256']
        plan = _check(host, plan)
        authorization = _attest(host, 'authorize_import', plan)
        need(text(authorization.get('approval_reference')) and authorization.get('approved_risks') == plan['risks'],
             'operation_and_risk_approval_required')
        record = {'schema_version': 1, 'project_id': project['id'], 'route_sha256': digest(route),
                  'request_sha256': digest(request), 'plan_sha256': digest(plan), 'operation': plan['operation'],
                  'approval_sha256': digest(authorization['approval_reference']), 'run_id': None, 'status': 'submitting'}
        # Recheck the engagement after authorization. The bytes sent are exactly those pinned above.
        need(_context(root)[2] == route and R.check_scope(root, project) == plan['wave_sha256'], 'scope_changed')
        if plan['operation'] == CONTENT:
            need(P.stage_require(root, 'build')['tail_sha256'] == plan['stage_tail_sha256'], 'stage_changed')
        _save(root, record, new=True)
        reply = _invoke(host, record['operation'], payload, record)
        if reply.get('status') == 'started' and valid_id(reply.get('run_id')):
            record.update(status='started', run_id=reply['run_id'])
        else:
            # Refusals can also carry an unstarted ID. Never assume that ID is an active run.
            record.update(status='uncertain')
            if valid_id(reply.get('run_id')):
                record['reported_run_id'] = reply['run_id']
        return _save(root, record)


def reconcile(root, host):
    """Recover only an independently verified submission. No start, retry or external adoption."""
    root, _, _ = _context(root)
    with P.routing_helper('migration_route').writer(root, 'importer'):
        root, project, route = _context(root)
        record = _read(root, project, route)
        need(record and record['status'] in ('submitting', 'uncertain'), 'uncertain_submission_required')
        proof = _attest(host, 'reconcile_import', dict(record, target=route['target']))
        run_id = proof.get('run_id')
        if proof.get('status') == 'not_submitted' and run_id is None and text(proof.get('evidence_reference')):
            record.update(status='not_submitted', reconciliation_sha256=digest(proof['evidence_reference']))
            return _save(root, record)
        need(valid_id(run_id) and proof.get('status') == 'started'
             and record.get('reported_run_id', run_id) == run_id, 'matching_started_run_required')
        record.update(status='started', run_id=run_id)
        return _save(root, record)


def release_ownership(root, host):
    """Host confirms the external review and remote disposition before a successor."""
    with P.routing_helper('migration_route').writer(root, 'importer'):
        root, project, route = _context(root)
        record = _read(root, project, route)
        need(record and record['status'] == 'review_required', 'review_required')
        proof = _attest(host, 'verify_import_disposition', dict(record, target=route['target']))
        need(proof.get('run_id') == record['run_id'] and proof.get('status') == 'reviewed_no_pending_writes'
             and text(proof.get('evidence_reference')), 'review_and_remote_disposition_required')
        record.update(status='released', review_sha256=digest(proof['evidence_reference']))
        return _save(root, record)


def compare_import(root, host):
    """Compare independent source/target observations. Keep only digests and affected identities."""
    with P.routing_helper('migration_route').writer(root, 'importer'):
        root, project, route = _context(root)
        record = _read(root, project, route)
        need(record and record['status'] == 'review_required', 'review_required')
        binding = dict(record, target=route['target'], source_ids=route['source_ids'])
        proof = _attest(host, 'observe_import', binding)
        need(proof.get('run_id') == record['run_id'] and text(proof.get('evidence_reference')),
             'review_evidence_required')
        source, target = proof.get('source'), proof.get('target')
        need(type(source) is dict and type(target) is dict and set(source) == set(route['source_ids']),
             'source_observations_required')
        checks = ['mapping', 'access']
        if record['operation'] == CONTENT:
            checks.extend(('queries', 'filters'))
        findings = {}
        for key, expected in source.items():
            observed = target.get(key)
            need(type(expected) is dict and set(expected) == set(checks)
                 and all(type(v) is dict and v for v in expected.values()), 'incomplete_source_observations')
            if 'filters' in expected:
                filters = expected['filters']
                need(set(filters) == {'no_controls_evidence'} or all(
                    type(v) is dict and {'default', 'changed', 'reset'} <= set(v) for v in filters.values()),
                    'control_states_required')
            differences = [k for k in checks if type(observed) is not dict or
                           P.canonical(expected[k]) != P.canonical(observed.get(k))]
            if differences:
                findings[key] = differences
        record['comparison'] = {'source_sha256': digest(source), 'target_sha256': digest(target),
                                'evidence_sha256': digest(proof['evidence_reference']),
                                'differences': findings, 'unexpected_targets': len(set(target) - set(source))}
        return _save(root, record)


def _review(host, record, binding, reply):
    issues = []
    for key in ('fidelity', 'access_controls_withheld', 'mapping_sha256'):
        record.pop(key, None)
    fidelity = reply.get('fidelity')
    if type(fidelity) is not dict or any(type(fidelity.get(k)) is not int or fidelity[k] < 0
                                         for k in ('clean', 'ai', 'approximated', 'dropped')):
        issues.append('verify_fidelity_counts')
    else:
        record['fidelity'] = {k: fidelity[k] for k in ('clean', 'ai', 'approximated', 'dropped')}
        issues.extend(k for k in ('ai', 'approximated', 'dropped') if fidelity[k])
    withheld = reply.get('access_controls_withheld')
    if type(withheld) is not int or withheld < 0:
        issues.append('verify_access_controls')
    else:
        record['access_controls_withheld'] = withheld
        if withheld:
            issues.append('withheld_access_rules')
    if reply.get('excluded'):
        issues.append('excluded_objects')
    if reply.get('truncated'):
        issues.append('incomplete_object_list')
    if record['operation'] == CONTENT:
        docs = reply.get('documents')
        if type(docs) is not list or len(docs) != len(binding['source_ids']) or any(
                type(row) is not dict or row.get('error') or not text(row.get('url')) for row in docs):
            issues.append('missing_or_failed_documents')
        issues.extend(('verify_saved_tile_queries', 'verify_filter_and_reset_states'))
    elif reply['state'] == 'COMPLETE':
        issues.append('verify_shared_model_or_discard')
    else:
        issues.append('review_model_branch')
    mapping = _invoke(host, MAPPING, {'run_id': record['run_id']}, binding)
    if (mapping.get('final') is True and mapping.get('run_id', record['run_id']) == record['run_id']
            and not mapping.get('truncated')):
        try:
            record['mapping_sha256'] = digest(mapping)
        except (ValueError, TypeError, RecursionError):
            pass
    if record.get('mapping_sha256'):
        issues.append('compare_mapping_with_source')
    else:
        issues.append('final_mapping_unavailable')
    record['review'] = issues + ['verify_effective_access']


def refresh(root, host):
    """One requested poll by saved ID. Return review evidence, never accept or merge."""
    root, _, _ = _context(root)
    with P.routing_helper('migration_route').writer(root, 'importer'):
        root, project, route = _context(root)
        record = _read(root, project, route)
        need(record and record['status'] in ('started', 'review_required'), 'reconcile_or_check_local_status')
        R = P.routing_helper('migration_route')
        R.require_operation(root, 'import_status', 'omni', STATUS)
        R.require_operation(root, 'import_mapping', 'omni', MAPPING)
        binding = dict(record, target=route['target'], source_ids=route['source_ids'])
        proof = _attest(host, 'authorize_import_read', binding)
        need(proof.get('operations') == [STATUS, MAPPING], 'scoped_read_authority_required')
        if record.get('read_failures', 0) >= 2:
            recovery = proof.get('recovery_reference')
            need(text(recovery) and digest(recovery) != record.get('recovery_sha256'),
                 'reconcile_read_transport_before_polling')
            record.update(read_failures=0, recovery_sha256=digest(recovery))
        reply = _invoke(host, STATUS, {'run_id': record['run_id']}, binding)
        state = reply.get('state')
        if (type(state) is not str or state not in REMOTE or reply.get('run_id', record['run_id']) != record['run_id']
                or (record['status'] == 'review_required' and REMOTE[state] == 'started')):
            code = 'wait_for_rate_limit' if reply.get('status_code') == 429 else 'verify_status_by_saved_run_id'
            record.update(read_failures=record.get('read_failures', 0) + 1, recovery_action=code)
            _save(root, record)
            raise ValueError('bi_import.' + code)
        record.pop('recovery_action', None)
        record.pop('read_failures', None)
        record.pop('comparison', None)  # A refreshed run needs a fresh comparison.
        record.update(status=REMOTE[state], remote_state=state)
        if record['status'] == 'review_required':
            _review(host, record, binding, reply)
        return _save(root, record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('preflight', 'status'))
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--request', help='Canonical project-relative preflight request')
    args = parser.parse_args()
    try:
        if args.action == 'preflight':
            root, _, _ = _context(args.project)
            result = preflight(root, P.read_json(P.relative_file(root, args.request))[0])
        else:
            need(args.request is None, 'status_takes_no_request')
            result = status(args.project)
    except (TypeError, ValueError, KeyError, OSError) as exc:
        error = str(exc) if str(exc).startswith('bi_import.') else 'bi_import.invalid_or_unavailable_input'
        parser.exit(2, error + '\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
