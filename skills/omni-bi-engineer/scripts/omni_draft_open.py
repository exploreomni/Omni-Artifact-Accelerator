"""Open one unchanged main draft on an existing published parent through the qualified host.

The host owns effective access, runtime isolation and single-use authority. No
document creation, publication, content update or automatic retry is available.
"""
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import re
import sys


_spec = importlib.util.spec_from_file_location('oaa_open_native', Path(__file__).with_name('omni_native.py'))
native = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = native
_spec.loader.exec_module(native)
P = native.WORKFLOW.ap
need, digest = P.need, native.digest


def _stage(root, scope, host, *, readback=False):
    _, project = P.load_project(root)
    need(scope['surface'] in project['surfaces'], 'surface_changed')
    if project['mode'] == 'migration':
        route = P.routing_helper('migration_route')
        route.active(root, project, 'accelerator')
        route.check_scope(root, project)
        if project.get('migration_route'):
            pinned = project['migration_route']['target']
            need(pinned['tenant'] == scope['target']['base_url']
                 and pinned['model'] == scope['target']['model_id'], 'migration_target_changed')
    # No candidate content is sent. The named-draft adapter separately enforces
    # its normal stage and content checks before any subsequent edit.
    gate = P.stage_require(root, 'review')
    verified = (gate['choice_authenticated'] is True
                and gate['selection_policy'] == P.routing_helper('stage_gates').HOST_SELECTION)
    if not verified and getattr(host, 'use_draft_api', False) is True:
        verified = P.routing_helper('windows_draft_local').verified_choice(root, gate, host, readback=readback)
    need(gate['required'] is True and verified and not gate['findings']
         and gate['candidate_sha256'] == scope['candidate_sha256']
         and 'security' in gate['reviews'] and all(r['outcome'] == 'resolved'
             and r['reviewer'] not in gate['candidate']['builders'] for r in gate['reviews'].values()),
         'current_review_required')
    return dict(project_id=project['id'], mode=project['mode'], stage_sha256=gate['tail_sha256'])


def _get(executor, route):
    status, _, raw = executor.request('GET', route, None, max_bytes=native.MAX_JSON)
    need(status == 200, 'inspection_required')
    return native.decode(raw)


def compatible_parent(doc, surface, path):
    if (type(doc.get('queryPresentations', {}).get('data')) is not dict
            or type(doc['queryPresentations'].get('order')) is not list):
        return False
    if surface == 'dashboard':
        return 'app' not in doc and isinstance(doc.get('containers'), (list, dict))
    # A workbook without an App can receive an unchanged draft. The initial
    # content still needs the named adapter's independent absence check and PUT.
    return (surface == 'app' and not any(k in doc for k in ('containers', 'controls', 'settings'))
            and ('app' not in doc or doc['app'] == {'url': path + '/app'}))


def _parent(executor, scope, path):
    target = scope['target']
    who = _get(executor, '/api/v1/whoami?modelId=' + target['model_id'])
    need(who['keyScope'] == 'user' and who['user']['membershipId'] == target['principal_id'],
         'principal_changed')
    doc = _get(executor, path)
    need(digest(doc) == scope['expected_parent_sha256'] and doc['modelId'] == target['model_id']
         and 'draftOf' not in doc and doc.get('identifier', target['document_id']) == target['document_id']
         and compatible_parent(doc, scope['surface'], path),
         'published_parent_changed')
    native.require_id(doc['workbookModelId'], 'workbook')
    app = None
    if 'app' in doc:
        body = _get(executor, path + '/app')
        need(type(body['html']) is str and body['html'].strip() and type(body['settings']) is dict,
             'app_body_required')
        app = digest(body)
    return doc, app


def _verify(executor, scope, path, listing, draft_id, app_sha256):
    target = scope['target']
    native.require_id(draft_id, 'draft')
    need(draft_id != target['document_id'], 'different_draft_required')
    doc, app = _parent(executor, scope, path)
    need(app == app_sha256, 'published_app_changed')
    rows = _get(executor, listing)
    need(type(rows) is list and len(rows) == 1, 'reconcile_drafts')
    meta = rows[0]
    need(meta['identifier'] == draft_id and meta['publishedIdentifier'] == target['document_id']
         and meta['status'] == 'active' and meta['draftOutOfDate'] is False and meta['branch'] is None,
         'active_main_draft_required')
    native.require_id(meta['workbookModelId'], 'draft workbook')
    named = path + '/draft/' + draft_id
    actual = _get(executor, named)
    expected = dict(doc, draftOf={'identifier': target['document_id']}, workbookModelId=meta['workbookModelId'])
    if app is not None:
        expected['app'] = {'url': named + '/app'}
        need(digest(_get(executor, named + '/app')) == app, 'draft_app_changed')
    need(digest(actual) == digest(expected), 'draft_content_changed')


def _record(path, entry):
    P.write_json(path, entry)
    if os.name != 'nt':
        for item in (path, path.parent):
            descriptor = os.open(item, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)


def _open(root, scope, host, intent, receipt, reconcile_only):
    stage = _stage(root, scope, host, readback=reconcile_only is True)
    executor = native.CLI_PROCESS.ManagedExecutor(host, 'omni', scope)
    target = scope['target']
    path = '/api/v2/documents/' + target['document_id']
    listing = '/api/v1/documents/' + target['document_id'] + '/drafts'
    key = digest([scope, stage])
    if intent.exists() or receipt.exists():
        # Local records can only trigger readback. Never infer an ID from a
        # draft list when a request or its response was interrupted.
        try:
            attempt, _ = P.read_json(intent)
            ack, _ = P.read_json(receipt)
            need(attempt['scope_sha256'] == key and ack['intent_sha256'] == digest(attempt), 'reconcile_attempt')
            if ack.get('conflict') is True:
                return {'status': 'conflict'}
            _verify(executor, scope, path, listing, ack['draft_id'], attempt['app_sha256'])
            return {'status': 'recovered', 'draft_id': ack['draft_id']}
        except (Exception, KeyboardInterrupt):
            return {'status': 'outcome_unknown'}

    need(reconcile_only is False, 'previous_attempt_required')
    parent, app = _parent(executor, scope, path)
    if _get(executor, listing) != []:
        return {'status': 'conflict'}
    body = {'modelId': parent['modelId'], 'workbookModelId': parent['workbookModelId']}
    binding = dict(scope, action='open_draft', engagement=stage, method='PATCH',
                   path=target['base_url'] + path + '/draft', input_sha256=digest(body), app_sha256=app)
    approval = executor.authorize(binding)
    need(_stage(root, scope, host) == stage and _parent(executor, scope, path)[1] == app, 'recheck_required')
    if _get(executor, listing) != []:
        return {'status': 'conflict'}
    attempt = dict(scope_sha256=key, approval_sha256=digest(approval), app_sha256=app)
    _record(intent, attempt)
    try:
        status, _, raw = executor.request('PATCH', path + '/draft', native.encoded(body),
                                          max_bytes=native.MAX_JSON, approval=approval)
        if status == 409:
            _record(receipt, dict(intent_sha256=digest(attempt), conflict=True))
            return {'status': 'conflict'}
        need(status == 200, 'reconcile_response')
        reply = native.decode(raw)
        need(reply['identifier'] == target['document_id'], 'parent_mismatch')
        draft = native.require_id(reply['draftIdentifier'], 'draft')
        need(draft != target['document_id'], 'different_draft_required')
        _record(receipt, dict(intent_sha256=digest(attempt), draft_id=draft))
        _verify(executor, scope, path, listing, draft, app)
        return {'status': 'opened', 'draft_id': draft}
    except (Exception, KeyboardInterrupt):
        return {'status': 'outcome_unknown'}


def open_draft(project, target, surface, managed_host, *, expected_parent_sha256, candidate_sha256, reconcile_only=False):
    """Only the signed-in host invokes this after separately approving the required reads."""
    try:
        need(type(target) is dict and set(target) == {'base_url', 'profile', 'document_id', 'model_id',
                                                     'principal_id', 'branch_id'} and target['branch_id'] is None
             and surface in ('app', 'dashboard') and native.HASH.fullmatch(expected_parent_sha256)
             and native.HASH.fullmatch(candidate_sha256), 'exact_main_target_required')
        target = deepcopy(target)
        for key in ('profile', 'document_id', 'model_id', 'principal_id'):
            native.require_id(target[key], key)
        need(re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::443)?', target['base_url']), 'https_origin_required')
        scope = dict(operation='open_draft', surface=surface, target=target,
                     expected_parent_sha256=expected_parent_sha256, candidate_sha256=candidate_sha256)
        root, state = P.load_project(project)
        if os.name != 'nt':
            need(root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077, 'private_project_required')
        owner = (P.routing_helper('migration_route').writer(root, 'accelerator')
                 if state['mode'] == 'migration' else nullcontext())
        # One durable slot per parent, independent of the current proposed version.
        folder = P.no_links(root / 'evidence')
        slot = 'open-' + digest([target['base_url'], target['document_id']])
        intent = P.no_links(folder / (slot + '.json'))
        receipt = P.no_links(folder / (slot + '.receipt.json'))
        with P.trusted_stage_provider(managed_host), owner, P.local_file_lock(
                P.no_links(folder / '.open-draft.lock'), single_link=True):
            return _open(root, scope, managed_host, intent, receipt, reconcile_only)
    except (Exception, KeyboardInterrupt):
        return {'status': 'blocked'}
