"""Synthetic Windows API calls through Start Omni without a provisioned integration."""
import secrets
import json
from contextlib import nullcontext
from io import BytesIO, StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_windows_draft_host as fixture
import test_conversation_choice as chat

host, opens, digest = fixture.host, fixture.opens, fixture.digest
local = host.project_files.routing_helper('windows_draft_local')


class Builtin(unittest.TestCase):
    def setUp(self):
        self.launch = fixture.StartDraft()
        self.addCleanup(self.launch.doCleanups)
        self.launch.setUp()

    def test_both_launchers_discover_only_the_chosen_draft_operation(self):
        for role in ('oaa', 'dma'):
            for surface, action in (('dashboard', 'update'), ('app', 'create')):
                start, entry = self.launch.entry(role, route='api', observed='api', runner=False,
                                                 surface=surface, action=action)
                self.assertEqual(entry['next_action'], 'check_draft_access')
                self.assertEqual(entry['draft_step']['delivery'], 'artifact_accelerator')
                self.assertNotIn('runner_observed', entry['setup']['task']['operations'][surface + '-write'])
                with patch.object(start.sys, 'platform', 'win32'):
                    if role == 'dma':
                        self.assertEqual(start.local_draft_step(entry, {})['next_action'], 'artifact_accelerator')
                for other in ('auto', 'offline', 'cli', 'mcp'):
                    _, held = self.launch.entry(role, route=other, observed='api', runner=False)
                    self.assertEqual(held['next_action'], 'recover_draft')

    def ready(self, surface='dashboard', reviewed=False):
        self.start, self.entry = self.launch.entry(surface=surface, route='api', observed='api', runner=False)
        self.assertEqual(self.entry['next_action'], 'check_draft_access')
        self.service = opens.Service(surface)
        project = host.project_files
        self.root = opens.private_project(self) / 'project'
        project.init(self.root, 'Garden', 'net-new', surface, 'none')
        self.entry['setup']['task']['work_parent'] = str(self.root.parent)
        self.request = dict(operation='check', target=dict(opens.target, base_url=fixture.ORIGIN), project='project')
        if reviewed:
            life = chat.G.Lifecycle(self.root, project)
            life.through('options')
            choice = chat.ConversationChoiceTests()
            choice.root = self.root
            choice.selected()
            life.stage('design')
            (self.root / 'deliverables/draft.json').write_bytes(b'{}')
            self.version = project.stage_record(self.root, dict(stage='candidate', iteration_id='one',
                builders=['author'], artifacts=['deliverables/draft.json']))['candidate_sha256']
            life.reviews()
        self.release = self.enterContext(patch.object(local, '_release'))
        self.user = self.enterContext(patch.object(local, '_subject', return_value='synthetic-user'))
        self.confirm = self.enterContext(patch.object(local.desktop, 'confirm', return_value=True))
        self.profile = self.enterContext(patch.object(local.api, 'credentials', return_value=dict.fromkeys(
            local.api.KEYS['omni'], secrets.token_urlsafe())))
        self.enterContext(patch.object(host.transport.win.files, 'check_workspace'))
        self.enterContext(patch.object(host.transport.win.files, 'check_private_project'))
        self.permits = [dict(type='user', id='analyst', direct=dict(role='EDITOR'))]
        self.enterContext(patch.object(host.transport.WindowsApiTransport, '_request', side_effect=self.http))

    def http(self, request, path, payload, deadline):
        if '/permissions?' in path:
            return dict(status=200, stdout=host.native.encoded(dict(permits=self.permits)), headers={}, stderr_bytes=0)
        if request['method'] != 'GET':
            self.service.approvals.append(self.approved)
        return self.service.execute_bounded(dict(request, url=opens.target['base_url'] + path), payload)

    def step(self, **changes):
        authorize = local.Authority.authorize
        def record(owner, req):
            answer = authorize(owner, req)
            self.approved = req['binding']
            return answer
        with patch.object(local.Authority, 'authorize', record):
            return host.local_step(self.entry, dict(self.request, **changes))

    def reviewed(self, surface):
        self.ready(surface, reviewed=True)
        result = self.step()
        self.assertEqual(result['status'], 'review_draft', result)
        return dict(operation='open', candidate_sha256=self.version,
                    resume_sha256=result['resume_sha256'], state_sha256=result['state_sha256'])

    def test_app_open_from_chat_requires_independent_confirmation_and_never_replays(self):
        req = self.reviewed('app')
        journal = self.root / 'stage-gates.json'
        before = journal.read_bytes()
        self.confirm.side_effect = [True, False]
        self.assertEqual(self.step(**req)['reason'], 'verification')
        self.assertFalse(self.service.sent)
        self.confirm.side_effect = None
        opened = self.step(**req)
        self.assertEqual(opened['status'], 'opened', opened)
        self.assertFalse(opened['published'])
        self.assertIn(self.version, self.confirm.call_args.args[0])
        self.assertIn('option-1', self.confirm.call_args_list[-2].args[0])
        recovered = self.step()
        self.assertEqual(recovered['reason'], 'recovered')
        self.assertEqual(recovered.get('draft_id'), opened['draft_id'])
        self.assertEqual(self.step(**req)['reason'], 'recovered')
        self.assertEqual(len(self.service.sent), 1)
        self.assertEqual(journal.read_bytes(), before)

    def test_dashboard_open_pins_the_reviewed_version_and_target(self):
        req = self.reviewed('dashboard')
        for field in ('candidate_sha256', 'resume_sha256', 'state_sha256'):
            self.assertEqual(self.step(**dict(req, **{field: digest('changed')}))['status'], 'pending')
        self.assertFalse(self.service.sent)
        self.assertEqual(self.step(**req)['status'], 'opened')
        self.assertEqual(len(self.service.sent), 1)

    def test_no_caller_approval_or_project_escape(self):
        self.ready()
        for change in (dict(approved=True), dict(operation='publish'), dict(project='../project'),
                       dict(operation='update'), dict(project='..'), dict(options={})):
            self.assertEqual(self.step(**change)['status'], 'pending')
        self.confirm.assert_not_called()
        self.profile.assert_not_called()
        self.assertFalse(self.service.requests)

    def test_check_precedes_project_and_rejects_changed_access(self):
        self.ready()
        self.request.pop('project')
        self.confirm.return_value = False
        self.assertEqual(self.step()['reason'], 'verification')
        self.profile.assert_not_called()
        self.confirm.return_value = True
        self.profile.side_effect = ValueError('private detail')
        result = self.step()
        self.assertEqual(result['reason'], 'profile')
        self.assertNotIn('private detail', json.dumps(result))
        self.profile.side_effect = None
        self.assertEqual(self.step()['status'], 'review_draft')
        self.permits.clear()
        self.assertEqual(self.step()['reason'], 'permission')
        self.assertFalse(self.service.sent)

    def test_change_of_signed_in_account_or_release_stops_dispatch(self):
        req = self.reviewed('app')
        def switch(message):
            if 'Create a new' in message:
                self.user.return_value = 'other'
            return True
        self.confirm.side_effect = switch
        self.assertEqual(self.step(**req)['status'], 'pending')
        self.assertFalse(self.service.sent)
        self.release.side_effect = ValueError()
        self.assertEqual(self.step(**req)['status'], 'pending')
        self.assertFalse(self.service.sent)

    def interactive(self):
        stream = Mock(spec=BytesIO)
        turns = host.local_session(self.entry, stream)
        self.addCleanup(turns.close)
        stream.readline.return_value = host.native.encoded(self.request)
        first = next(turns)
        self.assertEqual(first['status'], 'review_draft', first)
        self.assertNotIn('grant_sha256', first)
        self.assertNotIn('approval_sha256', first)
        follow = dict(self.request, operation='open', candidate_sha256=getattr(self, 'version', digest('candidate')),
                      state_sha256=first['state_sha256'], resume_sha256=first['resume_sha256'],
                      next_step_sha256=first['next_step_sha256'])

        def finish(**changes):
            stream.readline.return_value = host.native.encoded(dict(follow, **changes))
            reply = next(turns)
            self.assertNotIn('next_step_sha256', reply)
            with self.assertRaises(StopIteration):
                next(turns)
            return reply
        return finish

    def test_read_decision_expires_and_never_leaves_the_task(self):
        self.ready()
        for key in ('expiry', 'credential', 'user', 'version', 'transport', 'sequence', 'target'):
            with self.subTest(key=key):
                self.confirm.reset_mock()
                finish = self.interactive()
                before = len(self.service.requests)
                changes = {}
                if key == 'expiry':
                    override = patch.object(local.time, 'monotonic', return_value=local.time.monotonic() + 601)
                elif key == 'credential':
                    override = patch.object(local.api, 'credentials', return_value={})
                elif key == 'user':
                    override = patch.object(local, '_subject', return_value='another-desktop')
                elif key == 'version':
                    override = patch.object(local, '_release', side_effect=ValueError())
                elif key == 'transport':
                    override = patch.object(host.transport, 'api_pin', return_value=digest('changed'))
                elif key == 'sequence':
                    changes['next_step_sha256'] = digest('old')
                    override = nullcontext()
                else:
                    changes['target'] = dict(self.request['target'], document_id='another-document')
                    override = nullcontext()
                with override:
                    self.assertEqual(finish(**changes)['status'], 'pending')
                self.assertEqual(self.confirm.call_count, 1)
                self.assertEqual(len(self.service.requests), before)
                self.assertFalse(self.service.sent)

    def test_chat_design_and_write_still_require_independent_verification(self):
        self.ready('app', reviewed=True)
        finish = self.interactive()
        self.confirm.side_effect = [True, False]
        self.assertEqual(finish()['reason'], 'verification')
        self.assertEqual(self.confirm.call_count, 3)
        self.assertIn('Confirm design option-1', self.confirm.call_args_list[1].args[0])
        self.assertIn('Create a new app draft', self.confirm.call_args.args[0])
        self.assertFalse(self.service.sent)

    def test_start_uses_private_stream_only_in_artifact_entry(self):
        self.ready()
        args = ['--intent', 'net-new', '--draft', 'create-dashboard', '--route', 'api', '--draft-session-stdin']
        for role in ('oaa', 'dma'):
            with self.subTest(role=role):
                start = fixture.startup.load(self.launch.fixture.entries[role])
                stream = BytesIO(host.native.encoded(self.request) + b'\n')
                with patch.object(start, 'start', return_value=self.entry), patch.object(start, 'sys') as system, \
                        patch.object(start, 'importlib') as loader, patch('sys.stdout', new_callable=StringIO) as out:
                    system.platform = 'win32'
                    system.stdin.buffer = stream
                    loader.util.module_from_spec.return_value = host
                    self.assertEqual(start.main(args), 0)
                replies = [json.loads(row) for row in out.getvalue().splitlines()]
                if role == 'dma':
                    self.assertEqual(replies[0]['next_action'], 'artifact_accelerator')
                    self.assertEqual(stream.tell(), 0)
                else:
                    self.assertEqual([row['status'] for row in replies], ['review_draft', 'pending'])
                    self.assertFalse(any(row['authorizes_write'] for row in replies))
                    self.assertNotIn(self.profile.return_value['OMNI_API_TOKEN'], out.getvalue())
        self.confirm.assert_called_once()
        self.assertFalse(self.service.sent)


if __name__ == '__main__':
    unittest.main()
