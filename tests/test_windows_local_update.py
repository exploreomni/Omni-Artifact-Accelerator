"""Start Omni local draft updates using synthetic projects and an offline HTTPS boundary."""
from copy import deepcopy
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import secrets
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_windows_draft_updates as updates

host = updates.host


class LocalDraftUpdate(unittest.TestCase):
    interactive = True

    def setUp(self):
        self.fixture = updates.fixtures.NamedDraft()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root = self.fixture.root
        local = host.project_files.routing_helper('windows_draft_local')
        mock = lambda obj, name: self.enterContext(patch.object(obj, name))
        mock(local, '_release')
        mock(local, '_subject').return_value = 'synthetic-desktop'
        self.confirm = mock(local.desktop, 'confirm')
        self.confirm.return_value = True
        self.profile = mock(local.api, 'credentials')
        self.profile.return_value = dict.fromkeys(local.api.KEYS['omni'], secrets.token_urlsafe())
        mock(host.transport.win.files, 'check_private_project')
        mock(host.transport.win.files, 'check_workspace')
        mock(host.transport.ssl, 'SSLContext')
        self.connection = mock(host.transport, 'HTTPSConnection').return_value
        self.connection.request.side_effect = self.request
        self.calls = []
        self.stream = Mock(spec=BytesIO)

    def configure(self, surface, adapter):
        self.fake = self.fixture.host.fake
        self.surface = surface
        target = asdict(adapter.target)
        target.pop('token_env')
        if surface == 'dashboard':
            target['branch_id'] = self.fake.meta['branch'] = None
        self.target = target
        doc, member = target['document_id'], target['principal_id']
        parent = deepcopy(self.fake.state)
        parent.pop('draftOf')
        parent['identifier'] = doc
        self.named = f'/api/v2/documents/{doc}/draft/' + target['draft_id']
        self.write_path = self.named + ('/app' if surface == 'app' else '')
        self.responses = {
            '/api/v1/whoami?modelId=' + target['model_id']: self.fake.identity,
            f'/api/v1/documents/{doc}/permissions?userId={member}':
                dict(permits=[dict(type='user', id=member, direct=dict(role='EDITOR'))]),
            f'/api/v2/documents/{doc}': parent,
            f'/api/v1/documents/{doc}/drafts': [dict(identifier='unrelated'), self.fake.meta],
            self.named: self.fake.state,
        }
        if surface == 'app':
            if self.fake.app is not None:
                parent['app']['url'] = f'/api/v2/documents/{doc}/app'
            self.responses[self.write_path] = self.fake.app
            for model, row in self.fake.models.items():
                self.responses[f'/api/v1/models?modelId={model}&pageSize=2'] = dict(
                    records=[row], pageInfo=dict(hasNextPage=False))
            workbook = '/api/v1/models/' + self.fake.state['workbookModelId']
            self.responses[workbook + '/yaml?mode=combined&fullyResolved=true&includeChecksums=true'] = self.fake.yaml
            self.responses[workbook + '/topic/orders'] = self.fake.topic
        evidence = dict(route='api', status='requires_verification', draft_route='api', local_draft=True)
        self.entry = dict(next_action='check_draft_access', authorizes_read=False, authorizes_write=False,
            setup=dict(host='codex', oaa=dict(status='ready', identity_sha256=host.digest('release')),
                       task=dict(platform='win32', work_parent=str(self.root.parent), first_hold=None,
                                 operations={surface + '-write': evidence})),
            draft_step=dict(surface=surface, route='api', action='update', available=True, delivery='artifact_accelerator'))
        self.context = dict(project=self.root.name, target=target)
        if self.interactive:
            self.turns = host.local_session(self.entry, self.stream)
            self.addCleanup(self.turns.close)
        self.original = deepcopy(self.fake.state['queryPresentations']['data']['1'])
        check = self.step('check', 'review_draft')
        self.context['resume_sha256'] = check['resume_sha256']
        self.state = check['state_sha256']

    def request(self, method, path, *, body, headers):
        self.calls.append((method, path))
        status = 200
        if method == 'GET':
            self.assertIsNone(body)
            response = self.responses[path]
            if response is None:
                self.assertEqual(path, self.write_path)
                status, response = 404, {}
        elif method == 'PUT':
            self.assertEqual(path, self.write_path)
            self.assertIsNone(self.fake.app)
            self.assertTrue(self.confirm.call_args.args[0].startswith('Save changes'))
            self.fake.app = self.responses[path] = json.loads(body)
            self.fake.state['app'] = dict(url=path)
            response = dict(identifier=self.target['document_id'], draftIdentifier=self.target['draft_id'],
                            app=dict(settings=self.fake.app['settings']))
        else:
            self.assertEqual((method, path), ('PATCH', self.write_path))
            self.assertTrue(self.confirm.call_args.args[0].startswith('Save changes'))
            payload = json.loads(body)
            response = dict(identifier=self.target['document_id'], draftIdentifier=self.target['draft_id'],
                            name=self.fake.state['name'], description=self.fake.state['description'])
            if self.surface == 'dashboard':
                self.fake.state['queryPresentations']['data']['2'] = payload['queryPresentations']['data']['2']
            else:
                for edit in payload['htmlEdits']:
                    html = self.fake.app['html']
                    self.assertEqual(html.count(edit['search']), 1)
                    self.fake.app['html'] = html.replace(edit['search'], edit['replace'], 1)
                response['app'] = dict(settings=self.fake.app['settings'])
        reply = BytesIO(json.dumps(response).encode())
        reply.status, reply.chunked, reply.getheader = status, False, {}.get
        self.connection.getresponse.return_value = reply

    def step(self, operation, expected, **options):
        request = dict(self.context, operation=operation, **options)
        if self.interactive:
            self.stream.readline.return_value = host.native.encoded(request) + b'\n'
            reply = next(self.turns)
            if 'next_step_sha256' in reply:
                self.context['next_step_sha256'] = reply['next_step_sha256']
            else:
                with self.assertRaises(StopIteration):
                    next(self.turns)
        else:
            reply = host.local_step(self.entry, request)
            self.assertNotIn('next_step_sha256', reply)
        self.assertEqual(reply['status'], expected, reply)
        self.assertFalse(reply['authorizes_read'] or reply['authorizes_write'])
        self.assertNotIn(self.profile.return_value['OMNI_API_TOKEN'], json.dumps(reply))
        return reply

    def assert_confirmations(self):
        reads = 1 if self.interactive else (3 if self.surface == 'dashboard' else 4)
        self.assertEqual(self.confirm.call_count, reads + 1)
        self.assertTrue(all(call.args[0].startswith('Check ') for call in self.confirm.call_args_list[:-1]))
        self.assertTrue(self.confirm.call_args.args[0].startswith('Save changes'))

    def update(self, options):
        candidate = self.step('prepare', 'prepared', options=options)['candidate_sha256']
        self.assertTrue(all(method == 'GET' for method, _ in self.calls))
        result = self.step('update', 'readback_matched', candidate_sha256=candidate, state_sha256=self.state)
        self.assertFalse(result['published'])
        writes = [call for call in self.calls if call[0] != 'GET']
        self.assertEqual(writes, [('PATCH', self.write_path)])
        self.assertIn(('GET', self.write_path), self.calls[self.calls.index(writes[0]) + 1:])
        self.assertEqual(self.original, self.fake.state['queryPresentations']['data']['1'])
        self.assertFalse(self.fake.calls)
        self.assertIn(candidate, self.confirm.call_args.args[0])
        self.assert_confirmations()

    def _dashboard_update(self):
        self.configure('dashboard', self.fixture.adapter)
        self.update(dict(payload_path='payload.json', source_files=['source.json', 'requirements.json'],
                         semantic_file='semantic.json', ownership_path='ownership.json', review_ref='review-1'))
        self.assertEqual(self.fake.state['queryPresentations']['data']['2']['name'], 'Reviewed revenue')

    def _initial_app_update(self):
        from test_hex_app import configure_initial_app
        config = self.fixture.app_config(configure_initial_app)
        self.configure('app', config['adapter'])
        self.step('baseline', 'baseline_captured', initial=True,
                  options=dict(spec_path=config['baseline_spec'], output_relative=config['baseline_path']))
        result = self.step('prepare', 'prepared', initial=True, options=dict(spec_path=config['candidate_spec']))
        self.assertIsNone(self.fake.app)
        self.assertTrue(all(method == 'GET' for method, _ in self.calls))
        self.step('update', 'readback_matched', initial=True,
                  candidate_sha256=result['candidate_sha256'], state_sha256=self.state)
        self.assertEqual([call for call in self.calls if call[0] != 'GET'], [('PUT', self.write_path)])
        self.assert_confirmations()
        self.assertEqual(self.original, self.fake.state['queryPresentations']['data']['1'])

    def _app_update(self):
        config = self.fixture.app_config(updates.fixtures.apps.configure_app)
        self.configure('app', config['adapter'])
        self.step('baseline', 'baseline_captured',
                  options=dict(spec_path=config['baseline_spec'], output_relative=config['baseline_path']))
        self.update(dict(spec_path=config['candidate_spec']))
        self.assertIn('<h1>Reviewed summary</h1>', self.fake.app['html'])


    def test_local_dashboard_update(self):
        self._dashboard_update()

    def test_initial_app_requires_a_verified_empty_draft_and_separate_save(self):
        self._initial_app_update()

    def test_local_app_update(self):
        self._app_update()

    def test_standalone_dashboard_update(self):
        self.interactive = False
        self._dashboard_update()

    def test_standalone_initial_app_update(self):
        self.interactive = False
        self._initial_app_update()

    def test_standalone_app_update(self):
        self.interactive = False
        self._app_update()


if __name__ == '__main__':
    unittest.main()
