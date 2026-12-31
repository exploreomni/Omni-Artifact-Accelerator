"""Start Omni's private Windows App publication task for one existing main draft.

No dynamic drivers, supplied approval, user-directed URLs or fallback writes.
Only the native write gate can consume the interactive publication decision.
"""
from copy import deepcopy
import importlib.util
from pathlib import Path
import re
import secrets
import time
from urllib.parse import quote


HERE = Path(__file__).resolve().parent


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = _load(HERE / 'native_write_gate.py')
draft = _load(HERE.parents[1] / 'omni-bi-engineer/scripts/windows_draft_host.py')
A = gate.A
P = A.project_helper()
local = P.routing_helper('windows_draft_local')
require = draft.require
PUBLISH = 'native_app_publish_request'
HOLD = 'Keep the draft. Check the selected account, App and current main draft, or publish manually in Omni.'
RECONCILE = 'Check the saved attempt against the live App and drafts. Do not send it again.'


def _result(status, message, **details):
    return dict(status=status, message=message, authorizes_read=False, authorizes_write=False,
                retry_allowed=False, native_verified=False, **details)


def _validate(entry, request):
    setup = entry['setup']
    task = setup['task']
    require(entry['next_action'] == 'check_app_publish_access'
            and entry['authorizes_read'] is False and entry['authorizes_write'] is False
            and setup['oaa']['status'] == 'ready' and setup.get('pair') != 'entry_mismatch'
            and task['platform'] == 'win32' and task['holds'] == [] and not task.get('first_hold')
            and entry['publish_step'] == dict(surface='app', action='publish', route='api', available=True,
                                              delivery='artifact_accelerator')
            and task['operations'] == {'publish': dict(route='api', status='requires_verification',
                                                       local_app_publish=True)})
    operation, target = request['operation'], request['target']
    require(operation in ('check', 'capture', 'prepare', 'publish', 'reconcile') and type(target) is dict)
    fields = {'operation', 'target'}
    keys = {'base_url', 'document_id', 'model_id', 'branch_id', 'profile', 'principal_id'}
    if operation != 'check' or 'draft_id' in target:
        keys.add('draft_id')
    if operation != 'check' or 'project' in request:
        fields.add('project')
    if operation != 'check':
        fields.add('snapshot')
        require(re.fullmatch(r'contracts/draft-snapshot(?:-[a-zA-Z0-9_-]{1,64})?\.json', request['snapshot']))
    if operation in ('prepare', 'publish', 'reconcile'):
        fields.add('html')
        require(type(request['html']) is str)
    if operation in ('publish', 'reconcile'):
        fields.add('prepared_sha256')
        require(re.fullmatch('[a-f0-9]{64}', request['prepared_sha256']))
    require(set(request) == fields and set(target) == keys and target['branch_id'] is None)
    for key in keys - {'base_url', 'branch_id'}:
        draft.native.require_id(target[key], key)
    require(target.get('draft_id') != target['document_id'])
    root = draft._private_project(entry, request.get('project'))
    require(root is not None or operation == 'check')
    if root is not None:
        require('app' in P.load_project(root)[1]['surfaces'])
    return root


class _Task(local.DesktopConfirmation):
    """One interactive read scope. A separate single-use decision is required to go live."""

    def __init__(self, entry, target, root):
        setup = entry['setup']
        self.host, self.release = setup['host'], setup['oaa']['identity_sha256']
        self.parent = Path(setup['task']['work_parent'])
        self.root, self.selection = root, deepcopy(target)
        self.connection = ('omni', target['profile'], target['base_url'])
        self.origin, doc = target['base_url'], target['document_id']
        self.document = '/api/v2/documents/' + doc
        self.metadata = '/api/v1/documents/' + doc
        self.destination = (self.origin + ' / ' + doc + (' / ' + target['draft_id'] if 'draft_id' in target else '')
                            + '\nAccount ' + target['profile'] + ' (' + target['principal_id'] + ')')
        self.short = dict(base_url=self.origin, document_id=doc, model_id=target['model_id'],
                          membership_id=target['principal_id'])
        self.target = self.proof = self.prepared = self.pending = self.response = None
        self.submitted = False
        self.recovery = None
        self.post_expiry = None
        self.operation = None
        local._release(self.host, self.release)
        self.user = local._subject()
        local.api.public_profile_reference(*self.connection)
        self.check_wire = self._wire(self.short)
        self.pin = self.check_wire.qualify()
        self._confirm('Check App publishing access and read this App, draft and model in Omni.\n'
                      + self.destination + '\nUp to ten minutes for this task. No changes to Omni.')
        self.profile_pin = local.digest(local.api.credentials(*self.connection))
        self._deadline, self._expires = time.monotonic() + 600, int(time.time()) + 600

    def _credential(self):
        value = self._check_profile()
        if self.post_expiry is not None:
            deadline, expires = self.post_expiry
            require(time.monotonic() < deadline and time.time() < expires)
        return value

    def _wire(self, target):
        return draft.transport.WindowsPublishTransport(private_parent=self.parent, origin=self.origin,
                                                       credential=self._credential, target=target)

    def _bind(self, target):
        A.target_check(target)
        require({k: target[k] for k in self.short} == self.short and target['key_scope'] == 'user'
                and self.selection['draft_id'] == target['draft_id'])
        if self.target is None:
            self.target = deepcopy(target)
            self.wire = self._wire(target)
        require(target == self.target and self.wire.qualify() == self.pin)

    def qualify_execution(self, policy):
        scope = policy['scope']
        require(policy['protocol'] == 'oaa-managed-v1' and policy['tool'] == 'omni')
        if scope == dict(operation='app_publish_check', target=self.short):
            wire = self.check_wire
        else:
            require(self.target and (scope == dict(operation='app_publish_read', target=self.target)
                    or self.prepared and scope == dict(operation=PUBLISH, target=self.target,
                                                       prepared_sha256=A.digest(self.prepared))))
            wire = self.wire
        require(wire.qualify() == self.pin)
        return dict(qualified=True, executable_sha256=self.pin, binding_sha256=A.digest(policy))

    def get(self, path, *, checking=False, shape='object'):
        scope = (dict(operation='app_publish_check', target=self.short) if checking else
                 dict(operation='app_publish_read', target=self.target))
        reader = draft.native.CLI_PROCESS.ManagedExecutor(self, 'omni', scope)
        status, _, raw = reader.request('GET', path, None, max_bytes=A.MAX_JSON)
        require(status == 200)
        return A.decode(raw, shape)

    def inspect(self, *, after=False):
        """Check effective access and the main slot. Never select a different draft implicitly."""
        member = self.short['membership_id']
        identity = self.get('/api/v1/whoami?modelId=' + self.short['model_id'], checking=True)
        require(identity['keyScope'] == 'user' and identity['user']['membershipId'] == member)
        draft.native.require_id(identity['user']['id'], 'user')
        draft._permission(self.get(self.metadata + '/permissions?userId=' + member, checking=True), member)
        parent = self.get(self.document, checking=True)
        require('draftOf' not in parent and parent.get('identifier', self.short['document_id']) == self.short['document_id']
                and parent['modelId'] == self.short['model_id'] and parent['workbookModelId']
                and (parent.get('app') == {'url': self.document + '/app'}
                     or not after and 'app' not in parent
                     and draft.opener.compatible_parent(parent, 'app', self.document)))
        rows = self.get(self.metadata + '/drafts', checking=True, shape='list')
        main = [row for row in rows if row['branch'] is None]
        if self.target:
            require(self.target['user_id'] == identity['user']['id'])
        if after:
            if main or any(row['identifier'] == self.target['draft_id'] for row in rows):
                self.recovery = 'A draft is still present. Compare the live App and the draft with the owner. Do not resend.'
                raise draft.DraftHold('draft_remaining')
            return identity, None, parent
        if not main and 'draft_id' not in self.selection:
            return identity, None, parent
        require(len(main) == 1)
        selected = main[0]
        require(selected['publishedIdentifier'] == self.short['document_id'] and selected['status'] == 'active'
                and selected['draftOutOfDate'] is False and selected['identifier'] != self.short['document_id']
                and sum(row['identifier'] == selected['identifier'] for row in rows) == 1)
        if 'draft_id' in self.selection:
            self._bind(dict(self.short, user_id=identity['user']['id'], key_scope='user',
                            draft_id=selected['identifier'], workbook_model_id=selected['workbookModelId']))
        return identity, selected, parent

    def read_draft(self, target):
        identity, selected, _ = self.inspect()
        target = self.target if target is None else target
        require(self.target and self.target == target)
        route = self.document + '/draft/' + target['draft_id']
        doc = self.get(route)
        require(doc.get('draftOf') == {'identifier': target['document_id']})
        snapshot = dict(target=target, draft=selected, identity=identity, document=doc, app=self.get(route + '/app'))
        A.snapshot_check(snapshot, target)
        self.current = snapshot
        return snapshot

    def read_semantic(self, target):
        """Read the effective model ancestry and every Topic used by a governed draft."""
        require(target == self.target)
        workbook = target['workbook_model_id']
        models = {}
        for model in (target['model_id'], workbook):
            result = self.get('/api/v1/models?modelId=' + model + '&pageSize=2')
            row, = result['records']
            require(result['pageInfo']['hasNextPage'] is False and row['id'] == model and row.get('deletedAt') is None)
            models[model] = row
        tabs = self.current['document']['queryPresentations']['data']
        names = {tab['topicName'] for tab in tabs.values() if tab.get('query') is not None}
        require(0 < len(names) <= 16)
        base = '/api/v1/models/' + workbook + '/topic/'
        topics = {name: self.get(base + quote(name, safe='')) for name in sorted(names)}
        return dict(target=self.selection, identity=self.current['identity'], models=models, topics=topics,
                    draft_context={'workbookModelId': workbook})

    def semantic(self):
        if P.routing_helper('dma_topics').managed(P.load_project(self.root)[1], self.root):
            return self.read_semantic(self.target)
        return None

    def _destination_check(self):
        # A local design gets its first binding through the reviewed whole-draft
        # snapshot. A named design must still point at that same destination.
        selections = P.intent_helper().check(self.root)['selections']
        selected, = [item for item in selections if item['surface'] == 'app']
        target = selected['target']
        if target['state'] != 'local':
            require(target['instance'].rstrip('/') == self.origin
                    and target['document_id'] == self.target['document_id']
                    and target.get('draft_id') in (None, self.target['draft_id']))

    def authorize(self, binding):
        require(self.operation == 'publish' and self.pending is None and not self.submitted)
        reviewed = self.prepared
        request = dict(reviewed['request'], base_url=self.origin)
        require(binding['action'] == 'publish_main_draft' and binding['request_sha256'] == A.digest(request)
                and binding['engagement'] == reviewed['engagement']
                and binding['prepared_sha256'] == A.digest(reviewed) == self.expected
                and binding['base_url'] == self.origin and binding['executable_sha256'] == self.pin
                and binding['input_sha256'] is None and binding['method'] == 'POST'
                and binding['path'] == self.origin + self.document + '/draft/publish')
        local._release(self.host, self.release)
        self._check_profile()
        review = P.stage_status(self.root)
        require(review['release_ready'] and review['tail_sha256'] == reviewed['engagement']['tail_sha256'])
        design = review['selected_option_id']
        require(re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}', design))
        self._confirm('Publish the entire reviewed App draft LIVE, including queries and settings?\n'
                      + self.destination + '\nDesign ' + design + ' / Candidate ' + reviewed['engagement']['candidate_sha256']
                      + '\nDraft ' + reviewed['snapshot_sha256'])
        self._check_profile()
        decision = dict(authorized=True, binding_sha256=A.digest(binding), reference=secrets.token_hex(32))
        grant = {key: binding[key] for key in ('executable_sha256', 'input_sha256', 'method', 'path')}
        self.pending = (dict(grant, binding_sha256=decision['binding_sha256'], reference=decision['reference']),
                        time.monotonic() + 120, time.time() + 120)
        return decision

    def execute_bounded(self, binding, payload):
        if binding['method'] == 'GET':
            wire = self.check_wire if binding['scope']['operation'] == 'app_publish_check' else self.wire
            return wire.dispatch(binding, payload)
        grant, deadline, expires = self.pending
        self.pending = None
        require(binding['approval'] == grant and binding['method'] == grant['method'] and payload is None
                and binding['scope'] == dict(operation=PUBLISH, target=self.target, prepared_sha256=self.expected))
        local._release(self.host, self.release)
        self._intent()
        # The endpoint publishes the current main slot. Recheck that slot after
        # local validation and persistence, as close as possible to dispatch.
        require(A.digest(self.read_draft(self.target)) == self.prepared['snapshot_sha256'])
        self._check_profile()
        require(time.monotonic() < deadline and time.time() < expires)
        self.submitted = True
        self.post_expiry = deadline, expires
        try:
            self.response = self.wire.dispatch(binding, None)
            return self.response
        finally:
            self.post_expiry = None

    def _intent(self):
        attempt, raw = P.read_json(self.intent)
        binding = attempt['binding']
        require(attempt['operation_key'] == self.key and binding['action'] == 'publish_main_draft'
                and binding['prepared_sha256'] == self.expected and binding['executable_sha256'] == self.pin
                and binding['request_sha256'] == A.digest(dict(self.prepared['request'], base_url=self.origin)))
        return P.digest(raw)

    def _capture(self, path, body, method='GET'):
        return dict(base_url=self.origin, method=method, path=path, status=200, body=body)

    def verify(self):
        fingerprint = self._intent()
        receipt = P.no_links(self.root / 'evidence' / ('publish-' + self.key + '.response.json'))
        if self.operation == 'publish':
            require(self.submitted and self.response['status'] == 200)
            result = A.decode(self.response['stdout'], 'object')
            require(set(result) <= {'identifier', 'name', 'description'}
                    and result['identifier'] == self.target['document_id'])
            response = self._capture(self.prepared['request']['path'], result, 'POST')
            P.write_json(receipt, dict(intent_sha256=fingerprint, response=response))
        if not receipt.exists():
            self.recovery = ('The publish response is missing. Check the live App and activity with the owner. '
                             'This attempt stays on hold. Do not resend.')
            raise draft.DraftHold('receipt_missing')
        saved, _ = P.read_json(receipt)
        require(saved['intent_sha256'] == fingerprint)
        identity, _, parent = self.inspect(after=True)
        self.current['identity'] = identity
        app = self.get(self.document + '/app')
        checked = A.verify_publish(self.prepared, saved['response'], self._capture(self.document, parent),
                                   self._capture(self.document + '/app', app), project=self.root,
                                   semantic_snapshot=self.semantic())
        require(checked['status'] == 'exact_publication_readback' and not checked['findings'])
        P.routing_helper('net_new_delivery').retain_readback(self.root, P, self.prepared, checked, gate)
        return _result('exact_publication_readback',
                       'The live App matches the reviewed draft. The main draft is gone. Visual QA is separate.',
                       readback_verified=True)

    def run(self, request):
        self.operation = op = request['operation']
        self._check_profile()
        if op == 'check':
            _, selected, _ = self.inspect()
            if selected is None:
                return _result('draft_needed', 'Editor access confirmed. Save a main App draft before publishing.')
            if self.target is None:
                return _result('select_main_draft', 'Confirm the current main App draft before review.')
            return _result('review_app_publish', 'Editor access confirmed. Review the entire main draft before publishing.')
        if op == 'reconcile':
            self.current = A.read(P.relative_file(self.root, request['snapshot']))
            self._bind(self.current['target'])
            self.inspect(after=True)
        else:
            self.read_draft(self.target)
        if op == 'capture':
            path = P.no_links(self.root / request['snapshot'])
            raw = P.json_bytes(self.current)
            require(len(raw) <= P.MAX_BYTES)
            if not path.exists():
                P.private_write(path, raw)
            require(P.read_bytes(path) == raw)
            return _result('captured', 'Review and freeze this whole draft snapshot with the selected App HTML.',
                           snapshot_file_sha256=P.digest(raw), draft_sha256=A.digest(self.current))
        self._destination_check()
        self.prepared = A.prepare_publish(project=self.root, artifact=request['html'],
            snapshot_artifact=request['snapshot'], current=self.current, semantic_snapshot=self.semantic())
        self.expected = A.digest(self.prepared)
        self.key = gate.operation_key(self.prepared, dict(self.prepared['request'], base_url=self.origin))
        self.intent = P.no_links(self.root / '.native-write-gate' / (self.key + '.json'))
        if op != 'reconcile':
            delivery = P.routing_helper('net_new_delivery')
            unresolved = delivery._receipts(self.root, P, self.prepared['engagement']['candidate_sha256'])[0]
            if 'app' in unresolved or self.intent.exists():
                return _result('reconcile_required', RECONCILE)
        if op == 'prepare':
            return _result('prepared', 'Check the destination and version. Publishing requires a separate confirmation.',
                           prepared_sha256=self.expected, candidate_sha256=self.prepared['engagement']['candidate_sha256'],
                           draft_sha256=self.prepared['snapshot_sha256'])
        require(request['prepared_sha256'] == self.expected)
        if op == 'publish':
            attempt = gate.execute(self.root, deepcopy(self.prepared), host=self)
            if attempt['status'] != 'submitted_readback_required':
                return _result('reconcile_required', RECONCILE)
        return self.verify()


def _held(task=None):
    if task and (task.submitted or task.operation == 'reconcile'
                 or getattr(task, 'intent', None) and task.intent.exists()):
        return _result('reconcile_required', task.recovery or RECONCILE)
    if task and task.reason == 'profile':
        return _result('pending', 'Recheck the selected private Omni user connection. Keep your draft and work locally.')
    if task and task.reason == 'verification':
        return _result('pending', 'Windows verification did not finish. Keep your work and continue when ready.')
    if task and task.operation in ('prepare', 'publish'):
        return _result('pending', 'Keep your work. Verify the entire current draft, frozen App and reviews together '
                                  'before requesting publication. You can also publish manually in Omni.')
    return _result('pending', HOLD)


def local_step(entry, request):
    """Use only the fixed desktop task. No approval or credential is accepted from a caller."""
    task = None
    try:
        request = deepcopy(request)
        root = _validate(entry, request)
        task = _Task(entry, request['target'], root)
        with P.trusted_stage_provider(task):
            return task.run(request)
    except (Exception, KeyboardInterrupt):
        return _held(task)


def local_session(entry, stream):
    """One bounded foreground check, preparation and optional publication, one turn at a time."""
    task = challenge = None
    try:
        for operation in ('check', 'prepare', 'publish'):
            raw = stream.readline(65537)
            if not raw:
                return
            require(len(raw) <= 65536)
            request = A.decode(raw, 'object')
            require(request['operation'] == operation)
            if challenge:
                require(request.pop('next_step_sha256') == challenge)
            root = _validate(entry, request)
            require(root is not None and 'draft_id' in request['target'])
            if task is None:
                task = _Task(entry, request['target'], root)
            require(task.selection == request['target'] and root == task.root)
            if operation == 'publish':
                require(request['prepared_sha256'] == task.expected)
            local._release(task.host, task.release)
            with P.trusted_stage_provider(task):
                reply = task.run(request)
            if reply['status'] not in ('review_app_publish', 'prepared'):
                yield reply
                return
            challenge = secrets.token_hex(32)
            yield dict(reply, next_step_sha256=challenge)
    except (Exception, KeyboardInterrupt):
        yield _held(task)
