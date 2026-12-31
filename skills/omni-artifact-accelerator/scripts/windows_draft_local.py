"""Short-lived, interactive Windows authority for Start Omni draft operations only."""
from copy import deepcopy
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import secrets
import time


HERE = Path(__file__).resolve().parent


def _load(file):
    spec = importlib.util.spec_from_file_location(file.stem, file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


api = _load(HERE / 'api_setup.py')
setup = _load(HERE / 'accelerator_setup.py')
desktop = _load(HERE.parents[1] / 'omni-bi-engineer/scripts/windows_draft_consent.py')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def require(value):
    if not value:
        raise ValueError('draft_verification_required')


def _subject():
    require(api._active_windows_desktop())
    win = api._win()
    lib, text = win._api(), win.PTR()
    with win._current_sid() as sid:
        require(lib.ConvertSidToStringSidW(sid, ctypes.byref(text)))
        try:
            return 'windows-' + digest(ctypes.wstring_at(text))
        finally:
            lib.LocalFree(text)


def _release(host, expected):
    current = setup.inspect_setup(HERE.parents[1], host=host)['oaa']
    require(current['status'] == 'ready' and current['identity_sha256'] == expected)


def _selection(gate):
    option = gate['selected_option_id']
    binding = gate['choice_bindings'][option]
    require(binding['option_id'] == option and re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}', option))
    return digest([binding, gate['candidate_sha256'], gate['tail_sha256']])


class DesktopConfirmation:
    """Current-user, profile and design checks shared by two independent write scopes."""

    def _confirm(self, text):
        self.reason = 'verification'
        require(_subject() == self.user and desktop.confirm(text) is True and _subject() == self.user)
        self.reason = None

    def verify_choice(self, binding, receipt_ref):
        # A previously verified choice remains tied to its original subject.
        require(self.root is not None and binding['engagement'] == str(self.root))
        pin = digest([binding, receipt_ref])
        if self.proof != pin:
            require(re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}', binding['option_id']))
            self._confirm('Verify design ' + binding['option_id'] + ' for ' + self.destination +
                          '\nSelection ' + pin + '\nThis does not save a draft.')
            self.proof = pin
        return self.user

    def _check_profile(self):
        self.reason = 'verification'
        require(time.monotonic() < self._deadline and time.time() < self._expires and _subject() == self.user)
        self.reason = 'profile'
        profile = api.credentials(*self.connection)
        require(digest(profile) == self.profile_pin)
        self.reason = None
        return profile['OMNI_API_TOKEN']


class Authority(DesktopConfirmation):
    """Created by the built-in entry only. No saved or caller-provided approval."""

    def __init__(self, entry, target, root, operation, candidate):
        self.host = entry['setup']['host']
        self.release = entry['setup']['oaa']['identity_sha256']
        self.surface = entry['draft_step']['surface']
        self.action = entry['draft_step']['action']
        self.target, self.root = deepcopy(target), root
        if self.action == 'update':
            self.target['token_env'] = 'OMNI_API_TOKEN'
        self.operation, self.candidate = operation, candidate
        self.authorized = self.pending = self.choice = self.proof = None
        self._scope = self._deadline = self._expires = None
        self.reason = 'verification'
        _release(self.host, self.release)
        self.user = _subject()
        self.connection = ('omni', target['profile'], target['base_url'])
        api.public_profile_reference(*self.connection)
        self.destination = (target['base_url'] + ' / ' + target['document_id']
                            + (' / ' + target['draft_id'] if 'draft_id' in target else '')
                            + '\nAccount ' + target['profile'] + ' (' + target['principal_id'] + ')')

    def advance(self, entry, target, root, operation, candidate):
        """Retain only the short, exact read decision for this foreground task."""
        expected = deepcopy(target)
        if self.action == 'update':
            expected['token_env'] = 'OMNI_API_TOKEN'
        require(self.pending is None and self.operation in ('check', 'baseline', 'prepare')
                and root == self.root and root is not None and expected == self.target
                and entry['setup']['host'] == self.host and entry['setup']['oaa']['identity_sha256'] == self.release
                and entry['draft_step']['surface'] == self.surface and entry['draft_step']['action'] == self.action)
        _release(self.host, self.release)
        self.credential()
        self.operation, self.candidate = operation, candidate
        self.authorized = self.choice = None

    def authorize_access(self, check):
        require(self.authorized is None and check['read_only'] is True and check['route'] == 'api'
                and check['operation'] == 'check_draft_access' and check['host'] == self.host
                and check['surface'] == self.surface and check['action'] == self.action
                and check['release_sha256'] == self.release and check['target'] == self.target)
        project = check['project']
        choice = (project or {}).get('selection_pin')
        confirm = ''
        if choice and self.operation == 'check' and self.action == 'create':
            confirm = '\nCheck any existing draft receipt for design ' + project['selection'] + ' version ' + choice + '.'
        if choice and self.operation in ('open', 'update'):
            confirm = '\nConfirm design ' + project['selection'] + ' for this version ' + choice + '.'
        # A new nonce and access ticket are required at every step. Only the
        # desktop read decision can survive, in memory, for an identical scope.
        scope = digest([self.user, str(self.root), {k: v for k, v in check.items() if k != 'nonce'}])
        if self._scope is None:
            self._confirm('Check ' + self.surface + ' draft access and read the selected document and model in Omni.'
                          + '\n' + self.destination + confirm +
                          '\nThis task only, for up to ten minutes. No changes to Omni.')
            self.reason = 'profile'
            self.profile_pin = digest(api.credentials(*self.connection))
            self.reason = None
            self._scope = scope
            self._deadline = time.monotonic() + 600
            self._expires = int(time.time()) + 600
        else:
            require(scope == self._scope)
            if confirm:
                self._confirm(self.destination + confirm + '\nThis does not save a draft.')
            self._check_profile()
        self.choice = choice if confirm else None
        identity = {key: check[key] for key in ('surface', 'action', 'target', 'project', 'executable_sha256')}
        self.authorized = dict(grant_sha256=secrets.token_hex(32), scope_sha256=digest(check),
                               identity_sha256=digest(identity), expires_at=self._expires)
        return dict(approved=True, binding_sha256=digest(check), grant_sha256=self.authorized['grant_sha256'],
                    expires_at=self.authorized['expires_at'])

    def credential(self):
        require(self.authorized and self.authorized['expires_at'] == self._expires)
        return self._check_profile()

    def verify_access(self, request):
        require(self.authorized and request == dict(self.authorized, nonce=request['nonce']))
        self.credential()
        return dict(current=True, revoked=False, binding_sha256=digest(request))

    def authorize(self, request):
        self.credential()
        require(self.pending is None and self.root is not None and self.operation in ('open', 'update')
                and request['access'] == self.authorized['scope_sha256'])
        binding = request['binding']
        method = 'PATCH'
        path = self.target['base_url'] + '/api/v2/documents/' + self.target['document_id'] + '/draft'
        if self.operation == 'open':
            require(self.action == 'create' and binding['action'] == 'open_draft')
            title = 'Create a new ' + self.surface + ' draft'
        else:
            require(self.action == 'update')
            path += '/' + self.target['draft_id']
            if self.surface == 'app':
                require(binding['action'] in ('app_initial_put', 'app_draft_patch'))
                path += '/app'
                method = 'PUT' if binding['action'] == 'app_initial_put' else 'PATCH'
            else:
                require(binding['action'] == 'dashboard_draft_patch')
            title = 'Save changes to the selected ' + self.surface + ' draft'
        require(binding['target'] == self.target and binding['candidate_sha256'] == self.candidate
                and binding['method'] == method and binding['path'] == path
                and re.fullmatch('[0-9a-f]{64}', binding['input_sha256']))
        _release(self.host, self.release)
        self._confirm(title + '?\n' + self.destination + '\nVersion ' + self.candidate +
                      '\nChange ' + binding['input_sha256'] + '\nOne save only. Nothing will be published.')
        self.credential()
        answer = dict(authorized=True, binding_sha256=digest(request), approval_sha256=secrets.token_hex(32),
                      expires_at=min(self.authorized['expires_at'], int(time.time()) + 120))
        self.pending = digest([request, answer])
        return answer

    def consume(self, consume):
        expected, self.pending = self.pending, None
        require(expected == digest([consume['request'], consume['approval']])
                and consume['approval']['expires_at'] > time.time())
        _release(self.host, self.release)
        self.credential()
        return dict(consumed=True, binding_sha256=digest(consume))


def selection_pin(gate):
    return _selection(gate)


def verified_choice(root, gate, session, *, readback=False):
    """Only independently confirmed, exact choices can supplement chat evidence for a draft."""
    try:
        authority = session.authority
        return (type(authority) is Authority and session.use_draft_api is True
                and authority.root == root
                and (authority.operation in ('open', 'update') or
                     (readback is True and authority.operation == 'check' and authority.action == 'create'))
                and gate['selection_policy'] == 'conversation-evidence-v1'
                and gate['choice_assurance'] == 'conversation_evidence' and gate['required'] is True
                and authority.choice == _selection(gate) and authority.authorized == session.access
                and authority.authorized['expires_at'] > time.time() and _subject() == authority.user)
    except Exception:
        return False
