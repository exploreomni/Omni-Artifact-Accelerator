"""Looker login and renewal on private pipes with synthetic responses only."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlsplit

import test_looker_capture as fixture
import test_looker_mcp as host
import test_windows_connected_sources as windows


C = fixture.C
ORIGIN = fixture.request()['source_instance']
CLIENT = 'synthetic-client-id'
SECRET = 'synthetic-+-secret&/=?'
REFRESH = 'synthetic-refresh-value'
PAIR = dict(origin=ORIGIN, client_id=CLIENT, client_secret=SECRET)


class SyntheticTransport:
    def __init__(self):
        self.source = fixture.Transport()
        self.logins = 0
        self.paths = []
        self.hook = lambda path: None
        self.now = 100

    def __call__(self, method, url, token, body, maximum, timeout):
        parsed = urlsplit(url)
        assert url.startswith(ORIGIN + C.API + '/')
        self.paths.append(parsed.path)
        if parsed.path == C.API + '/login':
            assert method == 'POST' and token is None and not parsed.query
            assert parse_qs(body.decode()) == dict(client_id=[CLIENT], client_secret=[SECRET])
            self.logins += 1
            return fixture.reply(dict(access_token='temporary-value-' + str(self.logins),
                                      token_type='Bearer', expires_in=60, refresh_token=REFRESH))
        assert token == 'temporary-value-' + str(self.logins)
        return self.hook(parsed.path) or self.source(method, url, fixture.TOKEN, body, maximum, timeout)


class LookerLoginTests(unittest.TestCase):
    bounded_reader = windows.SourceBoundaryTests.bounded_reader

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.server = SyntheticTransport()

    def capture(self, folder='run', *, request=None, **options):
        kwargs = dict(allow_source_read=True, allow_source_query=True, transport=self.server,
                      client_login=PAIR, now=fixture.NOW)
        kwargs.update(options)
        with patch.object(C.time, 'monotonic', side_effect=lambda: self.server.now):
            return C.capture(request or fixture.request(), self.root / folder, **kwargs)

    def assert_private(self):
        for path in self.root.rglob('*'):
            if path.is_file():
                data = path.read_bytes()
                for private in (SECRET, quote(SECRET, safe=''), CLIENT, 'temporary-value-', REFRESH):
                    self.assertNotIn(private.encode(), data, path.name)

    def test_raw_http_matches_login_contract_and_has_no_authorization_header(self):
        response = io.BytesIO(b'{}')
        response.headers = {'Content-Type':'application/json'}
        response.status = 200
        body = C._login_body(PAIR, fixture.request())
        with patch.object(C, 'build_opener') as opener:
            opener.return_value.open.return_value = response
            url = ORIGIN + C.API + '/login'
            C._http_request('POST', url, None, body, 1000, 5)
            sent = opener.return_value.open.call_args.args[0]
            self.assertEqual(sent.full_url, url)
            self.assertNotIn('Authorization', sent.headers)
            self.assertEqual(sent.headers['Content-type'], 'application/x-www-form-urlencoded')
            self.assertEqual(parse_qs(sent.data.decode()), {'client_id':[CLIENT], 'client_secret':[SECRET]})
            with self.assertRaises(ValueError):
                C._http_request('POST', url + '?client_id=forbidden', None, body, 1000, 5)
            self.assertEqual(opener.return_value.open.call_count, 1)

    def test_no_login_or_capture_if_approved_budget_cannot_make_progress(self):
        for name in ('max_requests_per_invocation', 'max_total_requests'):
            for limit in (1, 2):
                with self.assertRaisesRegex(ValueError, 'login_requires_budget'):
                    self.capture(request={**fixture.request(), name: limit})
        self.assertEqual(self.server.paths, [])
        self.assertFalse((self.root / 'run').exists())

    def test_login_reuses_token_and_respects_request_budget(self):
        result = self.capture()
        self.assertEqual(result['status'], 'complete', result['capture']['gaps'])
        self.assertEqual(self.server.logins, 1)
        saved = C.check_capture(result['output'])
        self.assertEqual(saved['budget']['requests'], len(self.server.paths))
        self.assertEqual(saved['source']['identity']['observed_user_id'], 'user1')
        self.assertEqual(self.server.paths[:2], [C.API + '/login', C.API + '/user'])
        self.assert_private()
        limited = self.capture('limited', request=dict(fixture.request(), max_total_requests=3))
        self.assertEqual(limited['status'], 'blocked')
        self.assertEqual(limited['capture']['budget']['requests'], 3)

    def test_windows_private_worker_frame_and_resume_preserve_login_method(self):
        self.worker = windows.load('windows_capture')
        request = dict(fixture.request(), max_requests_per_invocation=4)
        with self.bounded_reader('looker', self.server) as send:
            first = self.capture(request=request, transport=send)
            self.assertEqual(first['status'], 'partial')
            self.assertEqual(self.server.paths[0], C.API + '/login')
            self.assertEqual(len(self.server.paths), 4)
            with self.assertRaisesRegex(ValueError, 'looker_auth_method_changed'):
                self.capture(request=request, transport=send, resume=True, client_login=None, token=fixture.TOKEN)
            self.assertEqual(len(self.server.paths), 4)
            resumed = self.capture(request=request, transport=send, resume=True)
            self.assertEqual(self.server.paths[4:6], [C.API + '/login', C.API + '/user'])
            self.assertEqual(resumed['capture']['budget']['requests'], len(self.server.paths))
        self.assert_private()

    def test_token_only_unauthorized_and_exhausted_attempt_budget_do_not_login_again(self):
        def unauthorized(*args):
            self.assertEqual(args[0], 'GET')
            self.assertEqual(args[2], fixture.TOKEN)
            return fixture.reply({}, status=401)
        result = self.capture('token', client_login=None, token=fixture.TOKEN, transport=unauthorized)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['capture']['budget']['requests'], 1)
        self.server.hook = lambda _: fixture.reply({}, status=401)
        limited = self.capture('attempts', request=dict(fixture.request(), max_attempts_per_operation=1))
        self.assertEqual(limited['status'], 'blocked')
        self.assertEqual(self.server.logins, 1)
        self.assert_private()

    def test_resume_after_throttle_with_identity_renewal_keeps_both_receipts(self):
        def hook(path):
            if path.startswith(C.API + '/dashboards/') and self.server.paths.count(path) == 1:
                return fixture.reply({}, 429, {'retry-after': '5'})
            if path.endswith('/user') and self.server.paths.count(path) == 2:
                return fixture.reply({}, 401)
        self.server.hook = hook
        self.assertEqual(self.capture()['status'], 'partial')
        result = self.capture(resume=True, now=fixture.NOW + fixture.timedelta(seconds=6))
        self.assertEqual(result['status'], 'complete', result['capture']['gaps'])
        ops = C.check_capture(result['output'])['operations']
        paths = [op['response']['path'] for op in ops if op['attempts'] == 2]
        self.assertEqual(len(paths), 2)
        self.assertEqual(len(set(paths)), 2)
        self.assert_private()

    def test_ttl_and_single_metadata_retry_recheck_principal_before_read(self):
        for scenario in ('ttl', 'unauthorized'):
            with self.subTest(scenario=scenario):
                self.server = SyntheticTransport()
                def hook(path):
                    if self.server.logins == 1:
                        if scenario == 'ttl' and path.endswith('/user'):
                            self.server.now += 61
                        if scenario == 'unauthorized' and '/dashboards/' in path:
                            return fixture.reply({}, status=401)
                self.server.hook = hook
                result = self.capture(scenario)
                self.assertEqual(result['status'], 'complete', result['capture']['gaps'])
                self.assertEqual(self.server.logins, 2)
                idx = self.server.paths.index(C.API + '/login', 1)
                self.assertEqual(self.server.paths[idx+1], C.API + '/user')
                self.assertIn('/dashboards/', self.server.paths[idx+2])
                self.assertEqual(len(self.server.paths), result['capture']['budget']['requests'])
                self.assert_private()

    def test_stop_on_identity_change_or_second_unauthorized(self):
        for change in (True, False):
            with self.subTest(change=change):
                self.server = SyntheticTransport()
                def hook(path):
                    if '/dashboards/' in path:
                        if change:
                            self.server.source.principal = 'changed'
                        return fixture.reply({}, status=401)
                self.server.hook = hook
                result = self.capture(str(change))
                self.assertEqual(result['status'], 'blocked')
                self.assertEqual(self.server.logins, 2)
                self.assertEqual(sum('/dashboards/' in p for p in self.server.paths), 1 if change else 2)
                self.assertEqual(self.server.source.submissions, 0)
                self.assert_private()

    def test_no_retry_of_render_post_or_query_get_or_ambiguous_result(self):
        for scenario in ('render_tasks', '/run/json_bi', 'timeout', 'permission'):
            self.server = SyntheticTransport()
            def hook(path):
                if scenario == 'timeout':
                    raise TimeoutError(SECRET)
                if scenario == 'permission':
                    return fixture.reply({}, status=403)
                if scenario in path:
                    return fixture.reply({}, status=401)
            self.server.hook = hook
            result = self.capture(scenario.strip('/').split('/')[-1])
            self.assertEqual(result['status'], 'blocked', scenario)
            self.assertEqual(self.server.logins, 1)
            if scenario not in ('timeout', 'permission'):
                self.assertEqual(sum(scenario in p for p in self.server.paths), 1)
            self.assert_private()

    def test_invalid_login_responses_never_persist_or_repeat(self):
        for i, response in enumerate([
                fixture.reply(dict(access_token=SECRET, expires_in=0)),
                fixture.reply(dict(access_token=fixture.TOKEN, expires_in=True)),
                fixture.reply(dict(access_token=fixture.TOKEN, expires_in=3600), status=302,
                              headers={'Location': 'https://redirect.example.invalid'}),
                fixture.reply(dict(access_token=fixture.TOKEN, expires_in=3600), headers={'Location': SECRET}),
                fixture.reply(dict(access_token=fixture.TOKEN, expires_in=3600, token_type='invalid')),
                (200, {'content-type':'application/json'}, b'{"expires_in":60,"expires_in":1}'),
                (200, {'content-type':'text/html'}, SECRET.encode()), None]):
            calls = []
            def rejected(*args):
                calls.append(args[1])
                if response is None:
                    raise TimeoutError(SECRET)
                return response
            result = self.capture('rejected' + str(i), transport=rejected)
            self.assertEqual(result['status'], 'blocked')
            self.assertIn('looker_login_failed', result['capture']['gaps'])
            self.assertEqual(calls, [ORIGIN + C.API + '/login'])
        self.assert_private()

    def test_interrupted_login_does_not_replay_on_resume(self):
        with self.assertRaises(SystemExit):
            self.capture(transport=lambda *_: sys.exit(1))
        self.assertEqual(self.capture(resume=True)['status'], 'blocked')
        self.assertEqual(self.server.paths, [])
        self.assert_private()

    def test_reject_credentials_reflected_in_payload_and_headers(self):
        for i, value in enumerate([SECRET, quote(SECRET, safe=''), CLIENT, REFRESH, 'temporary-value-1']):
            self.server = SyntheticTransport()
            self.server.hook = lambda _: fixture.reply({'id': value}) if i % 2 else fixture.reply(
                {'id':'user1'}, headers={'ETag':value})
            self.assertEqual(self.capture('echo' + str(i))['status'], 'blocked')
            self.assert_private()

    def test_wrong_binding_mixed_methods_and_missing_grants_never_dispatch(self):
        for kwargs in (dict(client_login=dict(PAIR, origin='https://other.example.invalid')),
                       dict(client_login=dict(PAIR, client_secret='')), dict(token=fixture.TOKEN),
                       dict(allow_source_read=False), dict(allow_source_query=False)):
            with self.assertRaises(ValueError):
                self.capture(**kwargs)
        self.assertEqual(self.server.paths, [])


class LookerBridgeTests(unittest.TestCase):
    setUp = host.LookerHostTests.setUp
    write = host.LookerHostTests.write

    def test_native_child_uses_an_isolated_interpreter_before_receiving_private_input(self):
        m = host.m
        path = self.write('inputs/child.json', fixture.request()).relative_to(self.root).as_posix()
        with patch.object(m.subprocess, 'run') as run, patch.object(m, '_source_values', return_value=PAIR):
            command = m.LookerCommand(self.root, sys.executable, path, 'inputs/child',
                                      runner=run, allow_query=True, allow_login=True)
            command.api_profile = {'provider':'looker', 'profile':'test', 'origin':ORIGIN}
            run.return_value = SimpleNamespace(returncode=1, stdout=b'')
            with self.assertRaises(ValueError):
                command.capture(False)
            self.assertEqual(run.call_args.args[0][1:4], ['-I', '-S', '-B'])
            self.assertNotIn(SECRET, repr(run.call_args.args))

    def test_pair_requires_explicit_approved_host_profile_and_does_not_use_ambient_credentials(self):
        m = host.m
        path = self.write('inputs/login.json', fixture.request())
        helper = m.workflow.ap.routing_helper('api_setup')
        server = SyntheticTransport()
        ingress = []
        def runner(args, **kwargs):
            ingress.append((args, kwargs))
            private = kwargs['input']
            for item in (CLIENT, SECRET, 'ambient-target', 'ambient-source'):
                self.assertNotIn(item, repr((args, kwargs['env'])))
            self.assertNotIn('ambient', private.decode())
            self.assertIn('--client-login-stdin', args)
            self.assertNotIn('--token-stdin', args)
            if len(ingress) == 1:
                private = private.replace(json.loads(private)['request_sha256'].encode(), b'0' * 64)
            out, err = io.StringIO(), io.StringIO()
            with patch.object(sys,'stdin',SimpleNamespace(buffer=io.BytesIO(private))), \
                    patch.object(C, 'default_transport', server), redirect_stdout(out), redirect_stderr(err):
                rc = C.main(args[2:])
            for item in (SECRET, CLIENT, REFRESH, 'temporary-value-'):
                self.assertNotIn(item, out.getvalue() + err.getvalue())
            return SimpleNamespace(returncode=rc, stdout=out.getvalue().encode(), stderr=err.getvalue().encode())

        def command(login):
            return m.LookerCommand(self.root, sys.executable, str(path.relative_to(self.root).as_posix()),
                                   'inputs/authenticated', runner, allow_query=True, allow_login=login)
        with patch.object(m.workflow.ap, 'routing_helper', return_value=helper), \
                patch.object(helper, 'credentials', return_value=dict(LOOKER_CLIENT_ID=CLIENT, LOOKER_CLIENT_SECRET=SECRET)), \
                patch.dict(os.environ, {'LOOKER_ACCESS_TOKEN':'ambient-source','OMNI_API_TOKEN':'ambient-target'}):
            disabled = command(False)
            m._select_profile('looker=retail', {'looker':disabled})
            with self.assertRaisesRegex(ValueError, 'login_not_authorized'):
                disabled.capture(False)
            enabled = command(True)
            with self.assertRaisesRegex(ValueError, 'login_profile_required'):
                enabled.capture(False)
            self.assertFalse(ingress)
            m._select_profile('looker=retail', {'looker':enabled})
            with self.assertRaises(ValueError):
                enabled.capture(False)
            self.assertEqual(server.paths, [])
            self.assertEqual(enabled.capture(False)['status'], 'complete')
            self.assertEqual(server.logins, 1)
            helper.credentials.assert_called_with('looker', 'retail', ORIGIN)
