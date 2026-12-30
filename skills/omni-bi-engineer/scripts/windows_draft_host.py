"""Windows draft delivery inside an independently approved desktop session.

Use the built-in Windows verification path for a selected private API connection,
or the existing qualified CLI integration. Neither accepts project plugins,
caller-provided consent, fallback transports or publication.
"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
import hashlib
import importlib.util
from pathlib import Path
import secrets
import time


def _load(file):
    spec = importlib.util.spec_from_file_location(file.stem, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
opener = _load(HERE / 'omni_draft_open.py')
transport = _load(HERE / 'windows_draft_transport.py')
native, project_files = opener.native, opener.P
digest = native.digest


class DraftHold(ValueError):
    pass


def require(ok, reason='unavailable'):
    if not ok:
        raise DraftHold(reason)


def _permission(permissions, principal):
    # Stored ability toggles do not establish this user's edit role.
    permits = permissions.get('permits')
    require(type(permits) is list and 0 < len(permits) <= 1024, 'permission')
    rows = [p for p in permits if p.get('type') == 'user' and p.get('id') == principal]
    require(len(rows) == 1, 'permission')
    require(any(type(part) is dict and (part.get('isOwner') is True or
                part.get('role') in ('EDITOR', 'MANAGER'))
                for part in (rows[0].get('direct'), rows[0].get('folder'))), 'permission')


def begin(entry, *, authority, executable, executable_sha256, private_parent, target,
          project=None, resume_sha256=None):
    """Trusted Start Omni callback after read consent. Keep the session object in the desktop process."""
    start = _load(HERE.parents[1] / 'omni-artifact-accelerator/scripts/accelerator_start.py')
    session = None
    step = entry.get('draft_step', {})
    action = step.get('action')
    if entry.get('next_action') == 'check_draft_access' and step.get('route') == 'cli':
        try:
            session = WindowsDraftSession(authority=authority, executable=executable,
                executable_sha256=executable_sha256, private_parent=private_parent, target=target,
                surface=step['surface'], project=project)
        except (Exception, KeyboardInterrupt):
            pass  # Return only the same bounded recovery choices. No alternative connection is tried.
    result = start.draft_access_step(entry, session, action=action, resume_sha256=resume_sha256)
    if result.get('reason') == 'recovered' and session and session.recovered_draft_id:
        result['draft_id'] = session.recovered_draft_id
    return result, session if result['status'] == 'review_draft' else None


class WindowsDraftSession:
    """Bind one target to a reviewed CLI and its fixed Omni HTTP operations.

    The external authority verifies the loaded release, signed-in profile,
    effective permissions, current project, stage choices and explicit user
    decisions. It must own atomic consumption outside agent-writable state.
    """
    def __init__(self, *, authority, executable, executable_sha256, private_parent,
                 target, surface, project=None):
        require(surface in ('app', 'dashboard') and type(target) is dict)
        self.authority = authority
        self.project = project
        self.surface = surface
        self.action = 'update' if 'draft_id' in target else 'create'
        base = {'base_url', 'profile', 'document_id', 'model_id', 'principal_id', 'branch_id'}
        require(set(target) == (base | {'draft_id'} if self.action == 'update' else base)
                and (self.action == 'update' or target['branch_id'] is None))
        for key in target.keys() - {'base_url', 'branch_id'}:
            native.require_id(target[key], key)
        self.target = asdict(native.TargetConfig(**target)) if self.action == 'update' else deepcopy(target)
        self.use_draft_api = type(authority) is project_files.routing_helper('windows_draft_local').Authority
        if self.use_draft_api:
            self.wire = transport.WindowsApiTransport(private_parent=private_parent,
                origin=target['base_url'], credential=authority.credential)
            self.image = transport.api_pin()
        else:
            self.wire = transport.WindowsDraftTransport(executable=executable, executable_sha256=executable_sha256,
                private_parent=private_parent, origin=target['base_url'], credential=authority.credential)
            self.image = executable_sha256
        self.pending = self.checked = self.access = None

    def _checkpoint(self):
        if self.project is None:
            return None
        root, project = project_files.load_project(self.project)
        require(self.surface in project['surfaces'], 'changed')
        with project_files.trusted_stage_provider(self.authority):
            state = project_files.stage_status(root)
        require(state.get('status') != 'invalid', 'changed')
        checkpoint = dict(project_id=project['id'], mode=project['mode'], journal=state.get('tail_sha256'),
                          candidate=state.get('candidate_sha256'), selection=state.get('selected_option_id'))
        if state.get('selection_policy') == 'conversation-evidence-v1':
            require(self.use_draft_api, 'review')
            if checkpoint['selection']:
                checkpoint['selection_pin'] = project_files.routing_helper('windows_draft_local').selection_pin(state)
        return checkpoint

    def _identity(self):
        return dict(surface=self.surface, action=self.action, target=deepcopy(self.target),
                    project=self._checkpoint(), executable_sha256=self.image)

    def _verify(self):
        require(self.access and self.access['expires_at'] > time.time() and self.wire.qualify() == self.image)
        request = dict(self.access, nonce=secrets.token_hex(32))
        verdict = self.authority.verify_access(deepcopy(request))
        require(verdict == dict(current=True, revoked=False, binding_sha256=digest(request))
                and verdict['current'] is True and verdict['revoked'] is False, 'permission')

    def verify_choice(self, *args, **kwargs):
        return self.authority.verify_choice(*args, **kwargs)

    def qualify_execution(self, policy):
        self._verify()
        scope = policy['scope']
        require(policy['protocol'] == 'oaa-managed-v1' and policy['tool'] == 'omni'
                and scope['target'] == self.target and scope['surface'] == self.surface
                and scope['operation'] == ('named_draft' if self.action == 'update' else 'open_draft')
                and self.target == self._bound['target'] and self.surface == self._bound['surface']
                and self.action == self._bound['action'] and 'api_profile' not in scope
                and self.access['identity_sha256'] == digest(self._bound))
        return dict(qualified=True, executable_sha256=self.image, binding_sha256=digest(policy))

    def _executor(self):
        scope = dict(operation='named_draft' if self.action == 'update' else 'open_draft',
                     target=self.target, surface=self.surface)
        return native.CLI_PROCESS.ManagedExecutor(self, 'omni', scope)

    def _get(self, path):
        status, _, raw = self._executor().request('GET', path, None, max_bytes=native.MAX_JSON)
        require(status == 200, 'permission' if status in (401, 403) else 'unavailable')
        return native.decode(raw)

    def _access_check(self):
        target = self.target
        principal, doc = target['principal_id'], target['document_id']
        identity = self._get('/api/v1/whoami?modelId=' + target['model_id'])
        require(identity.get('keyScope') == 'user' and identity['user']['membershipId'] == principal, 'permission')
        _permission(self._get('/api/v1/documents/' + doc + '/permissions?userId=' + principal), principal)
        parent = self._get('/api/v2/documents/' + doc)
        require('draftOf' not in parent and parent.get('identifier', doc) == doc
                and parent.get('modelId') == target['model_id'] and parent.get('workbookModelId'), 'changed')
        drafts = self._get('/api/v1/documents/' + doc + '/drafts')
        require(type(drafts) is list, 'conflict')
        if self.action == 'create':
            if self.project is not None and self.checked is None:
                slot = 'open-' + digest([target['base_url'], doc])
                folder = project_files.no_links(Path(self.project) / 'evidence')
                if any(project_files.no_links(folder / (slot + suffix)).exists()
                       for suffix in ('.json', '.receipt.json')):
                    # A previous attempt is readback-only. Never retry a send even if the list is empty.
                    return self._previous_open(parent)
            require(not drafts, 'conflict')
            require(opener.compatible_parent(parent, self.surface, '/api/v2/documents/' + doc), 'changed')
        else:
            selected = [d for d in drafts if d.get('identifier') == target['draft_id']]
            require(len(selected) == 1, 'conflict')
            draft = selected[0]
            require(draft['identifier'] == target['draft_id'] and draft['publishedIdentifier'] == doc
                    and draft['draftOutOfDate'] is False and draft['status'] == 'active'
                    and (draft['branch'] is None if target['branch_id'] is None else
                         draft['branch']['id'] == target['branch_id']), 'conflict')
            state = self._get('/api/v2/documents/' + doc + '/draft/' + target['draft_id'])
            require(state['modelId'] == target['model_id'] and state['workbookModelId'] == draft['workbookModelId']
                    and state.get('draftOf', {}).get('identifier') == doc, 'conflict')
            named = '/api/v2/documents/' + doc + '/draft/' + target['draft_id']
            require(opener.compatible_parent(state, self.surface, named), 'changed')
            self.wire.bind_workbook(state['workbookModelId'])
            # Revalidate the reviewed state immediately before consuming write approval.
            body = self._get(named + '/app') if self.surface == 'app' and 'app' in state else None
            return digest([parent, draft, state, body])
        return digest(parent)

    def _previous_open(self, parent):
        candidate = self._bound['project']['candidate']
        if candidate:
            result = opener.open_draft(self.project, self.target, self.surface, self,
                expected_parent_sha256=digest(parent), candidate_sha256=candidate, reconcile_only=True)
            if result['status'] == 'recovered':
                self.recovered_draft_id = result['draft_id']
                raise DraftHold('recovered')
            if result['status'] == 'conflict':
                raise DraftHold('conflict')
        raise DraftHold('unknown')

    def check_draft_access(self, request):
        """Perform only consented metadata reads. Retain no grant on failure."""
        self.checked = self.access = self.pending = self.recovered_draft_id = None
        answer = dict(binding_sha256=digest(request))
        try:
            require(native.HASH.fullmatch(request['nonce']) and request['host'] in ('claude_code', 'codex', 'cursor')
                    and request['route'] == ('api' if self.use_draft_api else 'cli') and request['surface'] == self.surface
                    and request['action'] == self.action and native.HASH.fullmatch(request['release_sha256']))
            require(all(callable(getattr(self.authority, key, None)) for key in
                        ('verify_choice', 'credential', 'authorize_access', 'verify_access', 'authorize', 'consume')))
            self._bound = self._identity()
            ticket = dict(self._bound, host=request['host'], release_sha256=request['release_sha256'], route=request['route'])
            answer['resume_sha256'] = digest(ticket)
            require(request['resume_sha256'] in (None, answer['resume_sha256']), 'changed')
            check = dict(ticket, nonce=request['nonce'], operation='check_draft_access', read_only=True)
            auth = self.authority.authorize_access(deepcopy(check))
            require(auth['binding_sha256'] == digest(check) and auth['approved'] is True
                    and type(auth['expires_at']) is int and time.time() < auth['expires_at'] <= time.time() + 900
                    and native.HASH.fullmatch(auth['grant_sha256']), 'permission')
            self.access = dict(grant_sha256=auth['grant_sha256'], scope_sha256=digest(check),
                               identity_sha256=digest(self._bound), expires_at=auth['expires_at'])
            parent = self._access_check()
            self._verify()
            require(self._bound == self._identity(), 'changed')
            self.checked = dict(parent=parent, resume=answer['resume_sha256'])
            return dict(answer, status='checked')
        except (Exception, KeyboardInterrupt) as exc:
            self.checked = self.access = None
            reason = self.authority.reason if self.use_draft_api else None
            return dict(answer, status=str(exc) if type(exc) is DraftHold else reason or 'unavailable')

    def _ready(self):
        self._verify()
        require(self.checked and self.project is not None and self._bound == self._identity(), 'changed')

    def authorize(self, binding):
        self.pending = None
        self._ready()
        valid = {'open_draft'} if self.action == 'create' else (
            {'app_draft_patch', 'app_initial_put'} if self.surface == 'app' else {'dashboard_draft_patch'})
        require(binding['action'] in valid and binding['target'] == self.target
                and native.HASH.fullmatch(binding['candidate_sha256'])
                and binding['executable_sha256'] == self.image)
        require(self._access_check() == self.checked['parent'], 'changed')
        request = dict(binding=deepcopy(binding), access=self.access['scope_sha256'],
                       resume_sha256=self.checked['resume'], nonce=secrets.token_hex(32))
        answer = self.authority.authorize(deepcopy(request))
        require(answer['authorized'] is True and answer['binding_sha256'] == digest(request)
                and native.HASH.fullmatch(answer['approval_sha256'])
                and answer['approval_sha256'] != self.access['grant_sha256']
                and type(answer['expires_at']) is int and time.time() < answer['expires_at'] <= self.access['expires_at'],
                'permission')
        self.pending = (request, deepcopy(answer))
        return dict(authorized=True, reference=answer['approval_sha256'], binding_sha256=digest(binding))

    def execute_bounded(self, binding, payload):
        self.qualify_execution(binding)
        approval = binding['approval']
        if approval is not None:
            self._ready()
            require(self.pending is not None)
            request, answer = self.pending
            self.pending = None
            original = request['binding']
            require(approval['reference'] == answer['approval_sha256']
                    and approval['binding_sha256'] == digest(original)
                    and binding['input_sha256'] == original['input_sha256'] == hashlib.sha256(payload).hexdigest()
                    and original['method'] == binding.get('method', 'CLI')
                    and original['path'] == binding.get('url', binding.get('argv'))
                    and self._access_check() == self.checked['parent'], 'changed')
            self._ready()
            require(answer['expires_at'] > time.time(), 'permission')
            consume = dict(request=request, approval=answer, dispatch_sha256=digest(binding))
            result = self.authority.consume(deepcopy(consume))
            require(result['consumed'] is True and result['binding_sha256'] == digest(consume)
                    and answer['expires_at'] > time.time(), 'permission')
        else:
            require(payload is None and binding.get('method', 'GET') == 'GET')
        return self.wire.dispatch(binding, payload)

    def open_draft(self, candidate_sha256):
        self._ready()
        require(self.action == 'create')
        return opener.open_draft(self.project, self.target, self.surface, self,
                                 expected_parent_sha256=self.checked['parent'], candidate_sha256=candidate_sha256)

    @contextmanager
    def named_draft(self):
        """Use the native adapter's own prepare, execute and reconcile methods."""
        self._ready()
        require(self.action == 'update')
        if self.surface == 'app':
            app = _load(HERE.parents[1] / 'omni-app-engineer/scripts/omni_app_native.py')
            engine, adapter = app.n, app.AppNativeAdapter
        else:
            engine, adapter = native, native.NativeAdapter
        with engine.WORKFLOW.ap.trusted_stage_provider(self.authority):
            yield adapter(self.project, engine.TargetConfig(**self.target), managed_host=self)


def _private_project(entry, name):
    if name is None:
        return None
    require(type(name) is str and name not in ('', '.', '..') and Path(name).name == name
            and not any(ch in name for ch in ('/', '\\', ':')) and name == name.rstrip(' .'))
    parent = Path(entry['setup']['task']['work_parent'])
    root = project_files.no_links(parent / name)
    require(root.parent == parent and parent.is_absolute())
    return project_files.load_project(root)[0]


def _step_request(entry, request):
    require(type(request) is dict)
    step = entry['draft_step']
    operation = request['operation']
    require(operation in ('check', 'open', 'baseline', 'prepare', 'update', 'reconcile'))
    fields = {'operation', 'target'}
    if operation != 'check' or 'project' in request:
        fields.add('project')
    if operation != 'check':
        require((operation == 'open') == (step['action'] == 'create'))
        fields.add('resume_sha256')
        require(native.HASH.fullmatch(request['resume_sha256']))
    if operation in ('open', 'update', 'reconcile'):
        fields.add('candidate_sha256')
        require(native.HASH.fullmatch(request['candidate_sha256']))
    if operation in ('open', 'update'):
        fields.add('state_sha256')
        require(native.HASH.fullmatch(request['state_sha256']))
    if 'initial' in request:
        fields.add('initial')
        require(step['surface'] == 'app' and step['action'] == 'update'
                and operation != 'check' and type(request['initial']) is bool)
    if operation in ('baseline', 'prepare'):
        fields.add('options')
        options = request['options']
        required, extra = {'spec_path'}, set()
        if operation == 'baseline':
            required.add('output_relative')
        elif step['surface'] == 'dashboard':
            required = {'payload_path', 'source_files', 'semantic_file', 'ownership_path', 'review_ref'}
            extra = {'visual_build', 'chart_bindings'}
        require(type(options) is dict and required <= set(options) <= required | extra)
        for key, value in options.items():
            if key == 'source_files':
                require(type(value) is list and all(type(item) is str for item in value))
            else:
                require(type(value) is str and value.strip())
    require(set(request) == fields and type(request['target']) is dict)
    root = _private_project(entry, request.get('project'))
    require(operation == 'check' or root is not None)
    return root, operation


def _perform(session, operation, request):
    candidate = request.get('candidate_sha256')
    if operation == 'open':
        return session.open_draft(candidate)
    initial = request.get('initial', False)
    with session.named_draft() as adapter:
        if operation == 'baseline':
            capture = adapter.capture_initial_baseline if initial else adapter.capture_baseline
            return capture(**request['options'])
        if operation == 'prepare':
            prepare = adapter.prepare_initial if initial else adapter.prepare
            return prepare(**request['options'])
        if operation == 'reconcile':
            reconcile = adapter.reconcile_initial if initial else adapter.reconcile
            return reconcile(candidate)
        require(operation == 'update')
        execute = adapter.execute_initial if initial else adapter.execute
        return execute(candidate, 'desktop-' + secrets.token_hex(16))


class _ReadTask:
    """Lives only inside one foreground call. No file, global cache or caller grant."""
    authority = None
    state = None


def local_session(entry, stream):
    """Read one private JSON line per turn. Require review between preparation and save."""
    task = _ReadTask()
    allowed = ('check',)
    challenge = resume = candidate = initial = None
    try:
        for _ in range(4):
            line = stream.readline(65537)
            require(0 < len(line) <= 65536)
            request = native.decode(line.decode('utf-8-sig'))
            require(type(request) is dict and request['operation'] in allowed and request.get('project'))
            if challenge is not None:
                # A reply must be read before submitting the next turn. The
                # challenge proves ordering only, never permission to read or save.
                require(request.pop('next_step_sha256') == challenge and request['resume_sha256'] == resume)
                if request['operation'] in ('open', 'update'):
                    require(request['state_sha256'] == task.state)
                if request['operation'] == 'update':
                    require(request['candidate_sha256'] == candidate)
                if initial is not None:
                    require(request.get('initial', False) is initial)
            reply = _local_step(entry, request, task)
            status = reply['status']
            if status == 'review_draft':
                resume = reply['resume_sha256']
                allowed = ('open',) if entry['draft_step']['action'] == 'create' else ('baseline', 'prepare', 'reconcile')
            elif status == 'baseline_captured':
                initial = request.get('initial', False)
                allowed = ('prepare',)
            elif status == 'prepared':
                initial = request.get('initial', False)
                candidate = reply['candidate_sha256']
                allowed = ('update',)
            else:
                yield reply
                return
            challenge = secrets.token_hex(32)
            yield dict(reply, next_step_sha256=challenge)
    except (Exception, KeyboardInterrupt):
        yield dict(status='pending', reason='changed', authorizes_read=False, authorizes_write=False,
                   message='Keep the saved work. Recheck this draft before continuing.')
    finally:
        task.authority = None


def local_step(entry, request):
    """Standalone compatibility path. A new invocation always needs fresh consent."""
    return _local_step(entry, request, _ReadTask())


def _local_step(entry, request, task):
    start = _load(HERE.parents[1] / 'omni-artifact-accelerator/scripts/accelerator_start.py')
    local = project_files.routing_helper('windows_draft_local')
    authority = session = None
    step = entry.get('draft_step', {})
    result = {}

    def hold(reason):
        return dict(status='pending', reason=reason, message=start._DRAFT_HELP[reason],
                    choices=['Check again', 'Review connection choices', 'Keep working locally', 'Save and pause'],
                    authorizes_read=False, authorizes_write=False)

    try:
        require(step.get('delivery') == 'artifact_accelerator' and step['route'] == 'api')
        root, operation = _step_request(entry, request)
        authority = task.authority
        if authority is None:
            authority = task.authority = local.Authority(
                entry, request['target'], root, operation, request.get('candidate_sha256'))
        else:
            authority.advance(entry, request['target'], root, operation, request.get('candidate_sha256'))
        session = WindowsDraftSession(authority=authority, executable=None, executable_sha256=None,
            private_parent=root or local.api._directory(), target=request['target'], surface=step['surface'], project=root)
        result = start.draft_access_step(entry, session, action=step['action'], resume_sha256=request.get('resume_sha256'))
        if result['status'] != 'review_draft':
            if result.get('reason') == 'recovered' and session.recovered_draft_id:
                result['draft_id'] = session.recovered_draft_id
            return result
        result['state_sha256'] = session.checked['parent']
        if operation == 'check':
            task.state = result['state_sha256']
            return result
        if task.state is not None and result['state_sha256'] != task.state:
            return hold('changed')
        if operation in ('open', 'update') and result['state_sha256'] != request['state_sha256']:
            return hold('changed')
        receipt = _perform(session, operation, request)
        if authority.reason:
            return hold(authority.reason)
        status = receipt['status']
        if status not in ('baseline_captured', 'prepared', 'opened', 'readback_matched', 'recovered'):
            return hold({'conflict': 'conflict', 'blocked': 'review'}.get(status, 'unknown'))
        public = dict(status=status, authorizes_write=False, authorizes_read=False, published=False)
        if status in ('opened', 'recovered'):
            native.require_id(receipt['draft_id'], 'draft')
            public['draft_id'] = receipt['draft_id']
        if status in ('baseline_captured', 'prepared'):
            key = 'baseline_sha256' if status == 'baseline_captured' else 'candidate_sha256'
            require(native.HASH.fullmatch(receipt[key]))
            public[key] = receipt[key]
        return public
    except (Exception, KeyboardInterrupt):
        if authority and authority.reason:
            return hold(authority.reason)
        return hold('unknown' if result.get('status') == 'review_draft' else 'unavailable')
