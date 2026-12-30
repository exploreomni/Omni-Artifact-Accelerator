"""Entry, connection and private recovery with synthetic projects and no external calls."""
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_accelerator_start as startup
import test_windows_draft_updates as updates
import test_omni_draft_open as opens

host, digest = updates.host, updates.digest
PIN = digest('synthetic executable')
ORIGIN = 'https://synthetic-test.omniapp.co'


class Authority(updates.Authority):
    read = True

    def authorize_access(self, check):
        assert check['read_only'] is True and check['action'] == 'create'
        return dict(approved=self.read, expires_at=int(time.time()) + 300, grant_sha256=digest('access'),
                    binding_sha256=digest(check))

    def authorize(self, request):
        result = super().authorize(request)
        self.service.approvals.append(request['binding'])
        return result


class StartDraft(unittest.TestCase):
    def setUp(self):
        self.fixture = startup.BuildResumeTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.authority = Authority()

    def entry(self, role='oaa', *, surface='dashboard', action='create', route='cli',
              assistant='claude_code', runner=True, intent='net-new', observed='cli'):
        start = startup.load(self.fixture.entries[role])
        verifier = start._verifier()
        op = surface + '-write'
        # Only substitute OS discovery. Retain setup, host, route selection and startup logic.
        check = verifier.check_task
        def windows(*args, **kwargs):
            with patch.object(verifier, '_windows'), patch.object(verifier, '_work_parent', return_value=str(self.fixture.folder)):
                return dict(check(*args, **kwargs), platform='win32')
        with patch.object(start, '_verifier', return_value=verifier), patch.object(verifier, 'check_task', windows):
            entry = start.start(intent, focus='artifacts', draft=action + '-' + surface,
                                host=assistant, workspace=self.fixture.folder, route=route,
                                observed=[observed + ':' + op] + (['runner:' + op] if runner else []))
        self.assertFalse(entry['authorizes_write'] or entry.get('authorizes_read'))
        return start, entry

    def session(self, surface='dashboard', *, real=False):
        fixture = opens.Open()
        self.addCleanup(fixture.doCleanups)
        fixture.start(surface, real=real)
        self.fixture_open = fixture
        self.service = self.authority.service = fixture.host
        self.permits = [dict(type='user', id='analyst', folder=dict(role='EDITOR'))]
        self.session_host = delivery = host.WindowsDraftSession(
            authority=self.authority, executable=fixture.root / 'omni.exe', executable_sha256=PIN,
            private_parent=fixture.root, target=dict(opens.target, base_url=ORIGIN), surface=surface, project=fixture.root)
        if not real:
            fixture.gate.update(status='current')
            for name in ('stage_status', 'stage_require'):
                self.enterContext(patch.object(host.project_files, name, return_value=fixture.gate))

        def respond(req, path, payload, deadline):
            if '/permissions?' in path:
                return dict(status=200, stdout=host.native.encoded(dict(permits=self.permits)), headers={}, stderr_bytes=0)
            return self.service.execute_bounded(dict(req, url=opens.target['base_url'] + path), payload)
        self.enterContext(patch.object(delivery.wire, 'qualify', return_value=PIN))
        self.enterContext(patch.object(delivery.wire, '_request', side_effect=respond))
        return delivery

    def test_both_entries_early_check_and_private_recovery(self):
        for role in ('oaa', 'dma'):
            for assistant in ('claude_code', 'cursor', 'codex'):
                with self.subTest(role=role, assistant=assistant):
                    start, held = self.entry(role, assistant=assistant, runner=False)
                    self.assertEqual(held['next_action'], 'recover_draft')
                    packet = start.draft_checkpoint(held, dict(items=self.fixture.items))
                    self.assertNotIn('items', start.diagnostic(held))
                    self.assertFalse(set(packet) & {'authorization', 'observed', 'access'})
                    self.assertEqual(packet['route'], 'cli')
                    start, ready = self.entry(role, assistant=assistant)
                    result = start.resume_draft(ready, packet)
                    self.assertEqual(result['next_action'], 'check_draft_access')
                    self.assertEqual(result['build_context']['items'], self.fixture.items)
                    switched = start.resume_draft(ready, dict(packet, route='api'))
                    self.assertEqual(switched['next_action'], 'recover_draft')
                    self.assertFalse(switched['draft_step']['available'])
                    self.assertEqual(switched['build_context']['items'], self.fixture.items)
                    self.assertEqual(start.draft_access_step(switched, None, action='create')['status'], 'pending')
                    self.assertFalse(result['authorizes_write'] or result['authorizes_read'])
                    with self.assertRaises(ValueError):
                        start.resume_draft(ready, dict(packet, action='update'))
                    self.assertEqual(start.draft_access_step(ready, None, action='create')['status'], 'pending')

    def test_no_switch_or_replay_on_other_routes_and_mixed_scope(self):
        for route in ('offline', 'mcp', 'auto', 'api'):
            start, held = self.entry(route=route, intent='resume', action='update')
            self.assertEqual(held['next_action'], 'recover_draft')
            service = Mock()
            self.assertEqual(start.draft_access_step(held, service, action='update')['status'], 'pending')
            service.check_draft_access.assert_not_called()
        for options in (dict(focus='models'), dict(need=['publish']), dict(save_only=True)):
            with self.assertRaises(ValueError):
                start.start('net-new', draft='create-dashboard', **options)
        with self.assertRaises(ValueError):
            start.start('tour', draft='create-app')

    def test_no_access_consent_or_incorrect_role_blocks_before_write(self):
        start, entry = self.entry()
        session = self.session()
        self.authority.read = False
        hold = start.draft_access_step(entry, session, action='create')
        self.assertEqual(hold['reason'], 'permission')
        self.assertFalse(self.service.requests)
        self.authority.read = True
        for row in (dict(type='user', id='analyst', direct=dict(role='VIEWER')),
                    dict(type='user', id='different', direct=dict(isOwner=True)),
                    dict(type='group', id='analyst', folder=dict(role='MANAGER'))):
            self.permits[:] = [row]
            self.assertEqual(start.draft_access_step(entry, session, action='create')['reason'], 'permission')
        self.permits[:] = [dict(type='user', id='analyst', direct=dict(isOwner=True))]
        self.assertEqual(start.draft_access_step(entry, session, action='create',
                         resume_sha256=hold['resume_sha256'])['status'], 'review_draft')
        self.assertFalse(self.service.sent or self.authority.requests)

    def test_recheck_drift_revocation_and_expiration(self):
        start, entry = self.entry('dma')
        session = self.session()
        def check():
            return start.draft_access_step(entry, session, action='create')
        self.assertEqual(check()['status'], 'review_draft')
        self.assertFalse(self.service.sent)
        self.authority.allow_write = True
        self.permits.clear()
        self.assertEqual(session.open_draft(self.fixture_open.candidate)['status'], 'blocked')
        self.permits[:] = [dict(type='user', id='analyst', direct=dict(role='EDITOR'))]
        session.access['expires_at'] = 0
        with self.assertRaises(host.DraftHold):
            session.open_draft(self.fixture_open.candidate)
        self.assertEqual(check()['status'], 'review_draft')
        session.target['document_id'] = 'another'
        with self.assertRaises(host.DraftHold):
            session.open_draft(self.fixture_open.candidate)
        self.assertFalse(self.service.sent or self.authority.requests)

    def test_denied_then_approved_and_recovered_without_replay(self):
        start, entry = self.entry(surface='app')
        session = self.session('app')
        result = start.draft_access_step(entry, session, action='create')
        self.assertEqual(result['status'], 'review_draft')
        candidate = self.fixture_open.candidate
        self.assertEqual(session.open_draft(candidate)['status'], 'blocked')
        self.assertFalse(self.service.sent)
        self.authority.allow_write = True
        self.service.fault = 'lost_read'
        self.assertEqual(session.open_draft(candidate)['status'], 'outcome_unknown')
        self.service.fault = None
        check = start.draft_access_step(entry, session, action='create', resume_sha256=result['resume_sha256'])
        self.assertEqual(check['reason'], 'recovered')
        self.assertEqual(session.recovered_draft_id, 'one')
        self.assertEqual(len(self.service.sent), 1)
        self.assertEqual(len(self.authority.consumed), 1)

    def test_existing_draft_is_never_overwritten_or_adopted(self):
        start, entry = self.entry()
        session = self.session()
        self.service.drafts.append(dict(identifier='prior'))
        self.assertEqual(start.draft_access_step(entry, session, action='create')['reason'], 'conflict')
        self.assertFalse(self.service.sent or self.authority.requests)

    def test_invalid_response_is_redacted_and_does_not_grant_access(self):
        start, entry = self.entry()
        service = Mock()
        service.check_draft_access.return_value = dict(status='checked', resume_sha256=PIN)
        for action in ('create', 'update'):
            result = start.draft_access_step(entry, service, action=action)
            self.assertEqual(result['status'], 'pending')
        service.check_draft_access.side_effect = RuntimeError('private detail')
        self.assertNotIn('private detail', json.dumps(start.draft_access_step(entry, service, action='create')))
        self.assertEqual(service.check_draft_access.call_count, 2)

    def test_desktop_start_requires_live_authority_and_exact_approved_action(self):
        start, entry = self.entry('dma')
        config = dict(executable=Path(__file__).with_name('omni.exe'), executable_sha256=PIN,
            private_parent=Path(__file__).parent, target=dict(opens.target, base_url=ORIGIN))
        denied, session = host.begin(entry, authority=None, **config)
        self.assertEqual(denied['reason'], 'unavailable')
        self.assertIsNone(session)
        self.assertFalse(self.authority.requests)
        active = self.session()
        with patch.object(host, 'WindowsDraftSession', return_value=active):
            checked, session = host.begin(entry, authority=self.authority, **config)
            self.assertIs(active, session)
            self.assertEqual(checked['status'], 'review_draft')
            self.assertFalse(checked['authorizes_write'] or self.service.sent)
            # A new project version requires a fresh review before any resumption.
            self.fixture_open.gate['tail_sha256'] = digest('later choice')
            hold, session = host.begin(entry, authority=self.authority, resume_sha256=checked['resume_sha256'], **config)
            self.assertEqual(hold['reason'], 'changed')
            self.assertIsNone(session)

    def test_real_project_reviewed_open_and_unchanged_candidate(self):
        start, entry = self.entry()
        session = self.session(real=True)
        root, project = self.fixture_open.root, host.project_files
        life = opens.run_path(str(Path(__file__).with_name('stage_gate_fixture.py')))['Lifecycle'](root, project)
        self.authority.verify_choice = life.host.verify_choice
        output = root / 'deliverables/draft.json'
        with project.trusted_stage_provider(life.host):
            life.through()
            output.write_bytes(b'{}')
            candidate = project.stage_record(root, dict(stage='candidate', iteration_id='one',
                builders=['author'], artifacts=['deliverables/draft.json']))['candidate_sha256']
            life.reviews()
        self.authority.allow_write = True
        self.assertEqual(start.draft_access_step(entry, session, action='create')['status'], 'review_draft')
        self.assertFalse(self.service.sent or self.authority.requests)
        self.assertEqual(session.open_draft(candidate), dict(status='opened', draft_id='one'))
        self.assertEqual(output.read_bytes(), b'{}')
        self.assertEqual(len(self.service.sent), 1)
        self.assertEqual(len(self.authority.consumed), 1)
