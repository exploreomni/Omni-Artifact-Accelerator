"""Synthetic desktop, profile and HTTP only. Exercise the actual release gates offline."""
from copy import deepcopy
import importlib.util
import io
from pathlib import Path
import secrets
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('publish_examples', Path(__file__).with_name('test_native_publish.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
W = fixture.load('desktop_publish', 'skills/omni-app-engineer/scripts/windows_app_publish.py')
A = W.A


class WindowsAppPublish(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.Publish()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root
        target, data = self.fx.target, self.fx.snapshot
        target['key_scope'] = data['identity']['keyScope'] = 'user'
        self.parent = self.fx.captures(None)[1]['body']
        data['document']['draftOf'] = {'identifier': target['document_id']}
        self.rows = [data['draft']]
        self.user = target['membership_id']
        self.permits = [dict(type='user', id=self.user, direct=dict(role='EDITOR'))]
        self.snapshot = 'contracts/draft-snapshot-current.json'
        self.request = dict(project=self.root.name, target=dict(profile='example', base_url=target['base_url'],
            model_id=target['model_id'], principal_id=self.user, document_id=target['document_id'],
            draft_id=target['draft_id'], branch_id=None))
        self.entry = dict(next_action='check_app_publish_access', authorizes_read=False, authorizes_write=False,
            publish_step=dict(surface='app', action='publish', route='api', available=True, delivery='artifact_accelerator'),
            setup=dict(host='codex', oaa=dict(identity_sha256='1'*64, status='ready'),
                       task=dict(platform='win32', work_parent=str(self.root.parent), holds=[],
                                 operations={'publish': dict(route='api', status='requires_verification',
                                                             local_app_publish=True)})))
        self.calls = []
        self.posts = 0
        self.committed = False
        self.after_post = lambda: None
        self.release = self.enterContext(patch.object(W.local, '_release'))
        self.subject = self.enterContext(patch.object(W.local, '_subject', return_value='fixture-user'))
        self.consent = self.enterContext(patch.object(W.local.desktop, 'confirm', return_value=True))
        self.profile = self.enterContext(patch.object(W.local.api, 'credentials',
                                         return_value=dict.fromkeys(W.local.api.KEYS['omni'], secrets.token_urlsafe())))
        transport = W.draft.transport
        self.enterContext(patch.object(transport.win.files, 'check_workspace'))
        self.enterContext(patch.object(transport.win.files, 'check_private_project'))
        self.enterContext(patch.object(transport.WindowsPublishTransport, '_request', side_effect=self.http))

    def http(self, binding, path, payload, deadline):
        self.calls.append((binding['method'], path))
        data = self.fx.snapshot
        if binding['method'] == 'POST':
            self.assertEqual(path, '/api/v2/documents/operations/draft/publish')
            self.assertIsNone(payload)
            self.assertTrue(binding['approval'])
            self.assertTrue(list((self.root / '.native-write-gate').glob('*.json')))
            self.posts += 1
            self.committed = True
            self.rows = []
            self.after_post()
            value = self.fx.captures(None)[0]['body']
        elif '/whoami?' in path:
            value = data['identity']
        elif '/permissions?' in path:
            value = dict(permits=self.permits)
        elif path.endswith('/drafts'):
            value = self.rows
        elif path.endswith('/app'):
            value = data['app']
        elif path.endswith('/draft/draft-1'):
            value = data['document']
        else:
            self.assertEqual(path, '/api/v2/documents/operations')
            value = self.parent
        return dict(status=200, stdout=A.encoded(value), headers={}, stderr_bytes=0)

    def request_for(self, op, **changes):
        req = dict(self.request, operation=op)
        if op != 'check':
            req['snapshot'] = self.snapshot
        if op not in ('check', 'capture'):
            req['html'] = self.fx.fixture.html_path
        if op in ('publish', 'reconcile'):
            req['prepared_sha256'] = self.version
        return dict(req, **changes)

    def step(self, op, **changes):
        return W.local_step(self.entry, self.request_for(op, **changes))

    def stage(self):
        self.assertEqual(self.step('capture')['status'], 'captured')
        self.fx.snapshot_path = self.snapshot
        self.fx.stage()

    def ready(self):
        self.stage()
        result = self.step('prepare')
        self.assertEqual(result['status'], 'prepared')
        self.version = result['prepared_sha256']
        self.assertFalse(self.posts)

    def test_reviewed_publish_once_and_reconcile_read_only(self):
        self.ready()
        result = self.step('publish')
        self.assertEqual(result['status'], 'exact_publication_readback')
        self.assertTrue(result['readback_verified'])
        self.assertFalse(result['authorizes_write'] or result['native_verified'])
        self.assertEqual(self.posts, 1)
        delivery = W.P.routing_helper('net_new_delivery')
        self.assertFalse(delivery._receipts(self.root, W.P, None)[0])
        self.assertEqual(self.step('reconcile')['status'], 'exact_publication_readback')
        self.assertFalse(self.step('publish')['authorizes_write'])
        self.assertEqual(self.posts, 1)
        prompts = [call.args[0] for call in self.consent.call_args_list if 'LIVE' in call.args[0]]
        self.assertEqual(len(prompts), 1)
        self.assertIn('draft-1', prompts[0])
        self.assertIn(A.digest(self.fx.snapshot), prompts[0])

    def test_upfront_check_without_project_or_draft_is_read_only(self):
        request = self.request_for('check')
        del request['project'], request['target']['draft_id']
        self.assertEqual(W.local_step(self.entry, request)['status'], 'select_main_draft')
        self.rows = []
        del self.parent['app']
        self.parent['queryPresentations']['order'] = ['1']
        self.assertEqual(W.local_step(self.entry, request)['status'], 'draft_needed')
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(all(method == 'GET' for method, _ in self.calls))

    def test_no_fallback_caller_grant_branch_or_arbitrary_file(self):
        for changes in [dict(approval=True), dict(target=dict(self.request['target'], branch_id='branch')),
                        dict(snapshot='../other.json'), dict(project='..'), dict(operation='update')]:
            self.assertEqual(self.step('capture', **changes)['status'], 'pending')
        self.entry['publish_step']['route'] = 'mcp'
        self.assertEqual(self.step('check')['status'], 'pending')
        self.consent.assert_not_called()
        self.profile.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_membership_role_and_main_slot_must_match(self):
        for delta in [dict(branch={'id': 'other'}), dict(draftOutOfDate=True), dict(identifier='other')]:
            self.rows = [dict(self.fx.snapshot['draft'], **delta)]
            self.assertEqual(self.step('check')['status'], 'pending')
        self.rows = [self.fx.snapshot['draft']] * 2
        self.assertEqual(self.step('check')['status'], 'pending')
        self.rows.pop()
        self.permits[0]['direct']['role'] = 'VIEWER'
        self.assertEqual(self.step('check')['status'], 'pending')
        self.permits[0]['direct']['role'] = 'EDITOR'
        self.fx.snapshot['identity']['keyScope'] = 'organization'
        self.assertEqual(self.step('check')['status'], 'pending')
        self.assertFalse(self.posts)

    def test_declined_confirmation_or_changed_profile_never_posts(self):
        self.ready()
        self.consent.side_effect = lambda text: 'LIVE' not in text
        self.assertEqual(self.step('publish')['status'], 'pending')
        def rotate(text):
            if 'LIVE' in text:
                self.profile.return_value = dict.fromkeys(W.local.api.KEYS['omni'], secrets.token_urlsafe())
            return True
        self.consent.side_effect = rotate
        self.assertEqual(self.step('publish')['status'], 'pending')
        self.assertFalse(self.posts)
        self.assertFalse(list((self.root / '.native-write-gate').glob('*.json')))

    def test_frozen_review_required_and_snapshot_cannot_be_overwritten(self):
        report = self.root.parent / 'report'
        W.P.init(report, 'Synthetic report', 'net-new', 'report', 'none')
        self.assertEqual(self.step('capture', project=report.name)['status'], 'pending')
        self.assertFalse(self.calls)
        self.assertEqual(self.step('capture')['status'], 'captured')
        original = (self.root / self.snapshot).read_bytes()
        self.assertEqual(self.step('prepare')['status'], 'pending')
        self.fx.snapshot['app']['settings']['allowDownloads'] = True
        self.assertEqual(self.step('capture')['status'], 'pending')
        self.assertEqual((self.root / self.snapshot).read_bytes(), original)
        self.assertFalse(self.posts)

    def test_stale_version_and_query_change_during_approval(self):
        self.ready()
        self.assertEqual(self.step('publish', prepared_sha256='0'*64)['status'], 'pending')
        def change(text):
            if 'LIVE' in text:
                self.fx.snapshot['document']['queryPresentations']['data']['1']['query']['fields'] = ['other.id']
            return True
        self.consent.side_effect = change
        self.assertEqual(self.step('publish')['status'], 'pending')
        self.assertFalse(self.posts)

    def test_interrupted_post_no_replay_even_if_draft_remains(self):
        self.ready()
        def interrupt():
            self.rows = [self.fx.snapshot['draft']]
            raise TimeoutError
        self.after_post = interrupt
        self.assertEqual(self.step('publish')['status'], 'reconcile_required')
        self.assertEqual(self.step('publish')['status'], 'reconcile_required')
        self.assertIn('still present', self.step('reconcile')['message'])
        self.rows.clear()
        self.assertIn('missing', self.step('reconcile')['message'])
        self.assertEqual(self.posts, 1)

    def test_readback_mismatch_can_only_reconcile_after_exact_live_match(self):
        self.ready()
        self.after_post = lambda: self.parent.update(name='Unexpected change')
        self.assertEqual(self.step('publish')['status'], 'reconcile_required')
        self.parent['name'] = self.fx.snapshot['document']['name']
        self.assertEqual(self.step('reconcile')['status'], 'exact_publication_readback')
        self.assertEqual(self.posts, 1)

    def test_interactive_turns_bind_account_and_require_fresh_publish_decision(self):
        self.stage()
        stream = io.BytesIO()
        session = W.local_session(self.entry, stream)
        def turn(op, **changes):
            stream.seek(0)
            stream.truncate()
            stream.write(A.encoded(self.request_for(op, **changes)) + b'\n')
            stream.seek(0)
            return next(session)
        self.consent.reset_mock()
        access = turn('check')
        prepared = turn('prepare', next_step_sha256=access['next_step_sha256'])
        self.version = prepared['prepared_sha256']
        self.assertEqual(turn('publish', next_step_sha256=prepared['next_step_sha256'])['status'],
                         'exact_publication_readback')
        self.assertEqual(self.posts, 1)
        self.assertEqual(self.consent.call_count, 2)


if __name__ == '__main__':
    unittest.main()
