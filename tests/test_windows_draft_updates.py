"""Synthetic draft updates through the Windows session and real transport policy."""
from copy import deepcopy
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_windows_managed_delivery as fixtures

spec = importlib.util.spec_from_file_location('draft_session', Path(__file__).resolve().parents[1] /
    'skills/omni-bi-engineer/scripts/windows_draft_host.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
digest = host.digest


class Authority:
    """Separate synthetic decisions for metadata consent and one exact write."""
    def __init__(self):
        self.allow_write = False
        self.requests = []
        self.consumed = []

    def verify_choice(self, *args, **kwargs):
        raise AssertionError('The historical fixture has no stage choices')

    def credential(self):
        raise AssertionError('The synthetic transport cannot read credentials')

    def authorize_access(self, check):
        assert check['read_only'] is True and check['action'] == 'update'
        return dict(approved=True, expires_at=int(time.time()) + 300, grant_sha256=digest('access'),
                    binding_sha256=digest(check))

    def verify_access(self, request):
        return dict(current=True, revoked=False, binding_sha256=digest(request))

    def authorize(self, request):
        self.requests.append(request)
        return dict(authorized=self.allow_write, expires_at=int(time.time()) + 120,
                    binding_sha256=digest(request), approval_sha256=digest(['approved', request]))

    def consume(self, request):
        assert self.allow_write and request['request'] == self.requests[-1]
        assert request['approval']['approval_sha256'] == digest(['approved', request['request']])
        assert not self.consumed
        self.consumed.append(request)
        return dict(consumed=True, binding_sha256=digest(request))


class DraftUpdates(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.NamedDraft()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.authority = Authority()

    def session(self, surface, adapter):
        synthetic = self.fixture.host
        fake = synthetic.fake
        target = asdict(adapter.target)
        target.pop('token_env')
        if surface == 'dashboard':
            target['branch_id'] = fake.meta['branch'] = None
        parent = deepcopy(fake.state)
        parent.pop('draftOf')
        doc = parent['identifier'] = target['document_id']
        draft, member = target['draft_id'], target['principal_id']
        if 'app' in parent:
            parent['app']['url'] = f'/api/v2/documents/{doc}/app'
        responses = {
            f'/api/v1/documents/{doc}/permissions?userId={member}':
                dict(permits=[dict(type='user', id=member, direct=dict(role='EDITOR'))]),
            f'/api/v2/documents/{doc}': parent,
            f'/api/v1/documents/{doc}/drafts': [dict(identifier='unrelated'), fake.meta],
            f'/api/v2/documents/{doc}/draft/{draft}': fake.state,
        }

        def request(binding, path, payload, deadline):
            if binding['method'] == 'GET' and path in responses:
                return dict(status=200, headers={}, stdout=json.dumps(responses[path]).encode(), stderr_bytes=0)
            return synthetic.execute_bounded(binding, payload)

        root = self.fixture.root
        session = host.WindowsDraftSession(authority=self.authority, executable=root / 'omni.exe',
            executable_sha256=synthetic.executable, private_parent=root, target=target, surface=surface, project=root)
        # Keep all route, target, model, argument, payload and receipt checks active.
        self.enterContext(patch.object(session.wire, 'qualify', return_value=synthetic.executable))
        self.enterContext(patch.object(session.wire, '_request', side_effect=request))
        self.enterContext(patch.object(session.wire, '_execute',
            side_effect=lambda binding, data, deadline: synthetic.execute_bounded(binding, data)))
        result = session.check_draft_access(dict(route='cli', host='codex', action='update', surface=surface,
            release_sha256=digest('release'), nonce=digest('preflight'), resume_sha256=None))
        self.assertEqual(result['status'], 'checked')
        self.assertFalse(self.authority.requests)
        self.assertEqual(fake.patch_count, 0)
        return session

    def verify_update(self, live, candidate, action):
        fake = self.fixture.host.fake
        preserved = deepcopy(fake.state['queryPresentations']['data']['1'])
        with self.assertRaisesRegex(ValueError, 'approval unavailable'):
            live.execute(candidate, 'review')
        self.assertEqual(fake.patch_count, 0)
        self.assertEqual(len(self.authority.requests), 1)
        self.assertFalse(self.authority.consumed)
        self.authority.allow_write = True
        receipt = live.execute(candidate, 'review')
        self.assertEqual(receipt['status'], 'readback_matched')
        self.assertEqual(len(self.authority.requests), 2)
        self.assertEqual(len(self.authority.consumed), 1)
        binding = self.authority.consumed[0]['request']['binding']
        self.assertEqual(binding['action'], action)
        self.assertEqual(binding['candidate_sha256'], candidate)
        self.assertEqual(binding['target'], asdict(live.target))
        self.assertEqual(receipt['approval']['binding_sha256'], digest(binding))
        self.assertEqual(fake.patch_count, 1)
        self.assertEqual(fake.state['queryPresentations']['data']['1'], preserved)

    def test_dashboard_update(self):
        session = self.session('dashboard', self.fixture.adapter)
        with session.named_draft() as live:
            self.fixture.adapter = live
            self.verify_update(live, self.fixture.prepare(), 'dashboard_draft_patch')
        self.assertEqual(self.fixture.fake.state['queryPresentations']['data']['2']['name'], 'Reviewed revenue')

    def test_new_app_requires_separate_first_content_approval(self):
        from test_hex_app import configure_initial_app
        config = self.fixture.app_config(configure_initial_app)
        session = self.session('app', config['adapter'])
        with session.named_draft() as live:
            live.capture_initial_baseline(config['baseline_spec'], config['baseline_path'])
            candidate = live.prepare_initial(config['candidate_spec'])['candidate_sha256']
            with self.assertRaises(ValueError):
                live.execute_initial(candidate, 'review')
            self.assertFalse(self.authority.consumed)
            self.assertIsNone(config['fake'].app)
            self.authority.allow_write = True
            result = live.execute_initial(candidate, 'review')
            self.assertEqual(result['status'], 'readback_matched')
            self.assertEqual(self.authority.consumed[0]['request']['binding']['action'], 'app_initial_put')
            self.assertEqual(config['fake'].patch_count, 1)

    def test_app_update(self):
        config = self.fixture.app_config(fixtures.apps.configure_app)
        session = self.session('app', config['adapter'])
        with session.named_draft() as live:
            live.capture_baseline(config['baseline_spec'], config['baseline_path'])
            prepared = live.prepare(config['candidate_spec'])
            self.verify_update(live, prepared['candidate_sha256'], 'app_draft_patch')
        self.assertIn('<h1>Reviewed summary</h1>', config['fake'].app['html'])
