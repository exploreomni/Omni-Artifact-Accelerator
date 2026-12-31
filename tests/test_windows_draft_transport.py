"""Exercise the private Windows draft and publish transports with synthetic doubles only."""
from contextlib import ExitStack, nullcontext
import hashlib
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import secrets
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "skills" / "omni-bi-engineer" / "scripts" / "windows_draft_transport.py"
SPEC = importlib.util.spec_from_file_location("draft_transport_test", SCRIPT)
transport = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport)

ORIGIN = "https://synthetic-test.omniapp.co"
DOC = "/api/v2/documents/sample"
DRAFT = DOC + "/draft/copy"
OPEN = {"modelId": "model", "workbookModelId": "workbook"}
PATCH = "v2-patch-draft-by-identifier"
FLAGS = ["--base-url", ORIGIN, "--profile", "example", "--format", "json"]
COMMAND = ["documents", PATCH, "sample", "copy", *FLAGS, "--body", "-"]
PIN = hashlib.sha256(b"reviewed test image").hexdigest()


def request(route, method="GET", body=None, *, app=False, opening=False):
    target = dict(document_id="sample", model_id="model", principal_id="person", profile="example",
                  base_url=ORIGIN, branch_id=None)
    scope = dict(surface="app" if app else "dashboard", target=target, operation="named_draft")
    if opening:
        scope.update(operation="open_draft", expected_parent_sha256=PIN, candidate_sha256=PIN)
    else:
        target.update(draft_id="copy", token_env="OMNI_API_TOKEN")
    if type(route) is list:
        path, method = route, "CLI"
        args = dict(transport="cli", argv=route, credential=route[-1] not in ("--help", "--version"))
    else:
        path = ORIGIN + route
        args = dict(transport="http", url=path, method=method, credential=True)
    payload = approval = digest = None
    if body is not None:
        payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(payload).hexdigest()
        approval = dict(reference=PIN, binding_sha256=PIN, input_sha256=digest, method=method,
                        path=path, executable_sha256=PIN)
    return dict(args, protocol="oaa-managed-v1", scope=scope, tool="omni", executable_sha256=PIN,
                timeout=30, max_stdout=512, max_stderr=128, input_sha256=digest, approval=approval), payload


class DraftTransportTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        mock = lambda obj, name: stack.enter_context(patch.object(obj, name))
        win = transport.win
        self.private = mock(win.files, "check_private_project")
        mock(win.files, "check_workspace")
        self.pin = mock(win, "pinned_file")
        mock(win.files, "pinned_directory").side_effect = lambda *a, **k: nullcontext()
        mock(win, "private_home").side_effect = lambda **k: nullcontext(HERE / "private")
        self.run = mock(win.executor, "run")
        self.run.return_value = SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")
        self.context = mock(transport.ssl, "SSLContext")
        self.connection = mock(transport, "HTTPSConnection")
        self.conn = self.connection.return_value
        self.conn.getresponse.side_effect = self.response
        self.getter = Mock(side_effect=secrets.token_urlsafe)
        self.config = dict(executable=HERE / "omni.exe", executable_sha256=PIN,
                           private_parent=HERE, origin=ORIGIN, credential=self.getter)
        self.host = transport.WindowsDraftTransport(**self.config)

    @staticmethod
    def response(status=200, data=b"{}", **headers):
        reply = BytesIO(data)
        reply.status, reply.chunked, reply.getheader = status, False, headers.get
        return reply

    def test_requires_pinned_image_private_workspace_and_tenant(self):
        for changes in (dict(executable="omni.exe"), dict(executable=HERE / "omni.cmd"),
                        dict(private_parent="."), dict(origin="http://example.invalid"),
                        dict(origin=ORIGIN + "/"), dict(origin=ORIGIN + "@example.invalid"),
                        dict(origin=ORIGIN + ".invalid"), dict(origin=ORIGIN + ":1234")):
            with self.assertRaises(ValueError):
                transport.WindowsDraftTransport(**dict(self.config, **changes))
        self.assertEqual(self.host.qualify(), PIN)
        self.pin.assert_called_once_with(str(self.config["executable"]), PIN, executable=True)
        self.pin.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.host.dispatch(*request(DOC))
        self.assertEqual(self.pin.call_count, 2)
        self.private.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.host.dispatch(*request(COMMAND, body={"name": "Review"}))
        self.getter.assert_not_called()
        self.connection.assert_not_called()
        self.run.assert_not_called()

    def test_only_current_target_reads(self):
        for path in (DOC, "/api/v1/whoami?modelId=model", "/api/v1/documents/sample/drafts",
                     "/api/v1/documents/sample/permissions?userId=person", DRAFT, DRAFT + "/app"):
            for opening in (False, True):
                binding, payload = request(path, app=True, opening=opening)
                receipt = self.host.dispatch(binding, payload)
                self.assertEqual(receipt["status"], 200)
                self.assertTrue(receipt["cleanup_verified"])
                self.assertEqual(receipt["binding_sha256"], transport._digest(binding))
                self.assertEqual(self.conn.request.call_args.args, ("GET", path))
                self.assertEqual(self.connection.call_args.args, (ORIGIN[8:],))
                self.assertTrue(self.conn.close.called)
        self.host.dispatch(*request(DOC + "/app", app=True, opening=True))
        for route in (DOC, "/api/v1/whoami?modelId=model", "/api/v1/documents/sample/drafts",
                      "/api/v1/documents/sample/permissions?userId=person", DRAFT, DOC + "/draft"):
            writing = route == DOC + "/draft"
            binding, payload = request(route, "PATCH" if writing else "GET", OPEN if writing else None, opening=True)
            del binding["scope"]["expected_parent_sha256"], binding["scope"]["candidate_sha256"]
            if writing or route == DRAFT:
                with self.assertRaises(ValueError):
                    self.host.dispatch(binding, payload)
            else:
                self.host.dispatch(binding, payload)

    def test_approved_operations_and_conflict_do_not_retry(self):
        for spec in (request(DOC + "/draft", "PATCH", OPEN, opening=True),
                     request(DRAFT, "PATCH", {"name": "Review"}),
                     request(DRAFT + "/app", "PATCH", {"htmlEdits": [{"search": "Demo", "replace": "Review"}]}, app=True),
                     request(DRAFT + "/app", "PUT", {"html": "<p>Demo</p>", "settings": {}}, app=True)):
            self.conn.reset_mock()
            self.conn.getresponse.side_effect = lambda: self.response(status=409)
            self.assertEqual(self.host.dispatch(*spec)["status"], 409)
            self.conn.request.assert_called_once()
            self.assertEqual(self.conn.request.call_args.kwargs["body"], spec[1])
            self.conn.close.assert_called_once()

    def test_approval_and_body_are_bound_before_sign_in(self):
        for change in (dict(path=ORIGIN + DOC), dict(method="PUT"), dict(reference=""),
                       dict(executable_sha256=""), dict(input_sha256=""), dict(binding_sha256=""), None):
            for binding, payload in (request(COMMAND, body={"name": "Review"}),
                                     request(DOC + "/draft", "PATCH", OPEN, opening=True)):
                binding["approval"] = dict(binding["approval"], **change) if change else None
                with self.assertRaises(ValueError):
                    self.host.dispatch(binding, payload)
        binding, payload = request(COMMAND, body={"name": "Review"})
        with self.assertRaises(ValueError):
            self.host.dispatch(binding, payload + b" ")
        self.getter.assert_not_called()
        self.connection.assert_not_called()
        self.run.assert_not_called()

    def test_refuses_foreign_scope_and_unsupported_routes(self):
        for route in ("/api/v1/whoami?modelId=other", "/api/v1/documents/sample/permissions?userId=other",
                      DOC + "/draft/other", DRAFT + "/app", DRAFT + "?override=true",
                      DRAFT + "/../publish", DRAFT + "%2Fpublish", "/api/v2/documents/other"):
            with self.assertRaises(ValueError):
                self.host.dispatch(*request(route))
        for spec in (request(DRAFT, "DELETE", {}), request(DRAFT + "/publish", "POST", OPEN),
                     request(DRAFT + "/app", "PATCH", {"html": "Replace"}, app=True),
                     request(DRAFT + "/app", "PATCH", {"htmlEdits": [{"search": "Test", "replace": "A", "replaceAll": True}]}, app=True),
                     request(DOC + "/app", "PUT", {"html": "Example", "settings": {}}, app=True),
                     request(DRAFT + "/app", "PATCH", {"html": "Test", "settings": {}}, app=True),
                     request(DOC + "/draft", "PATCH", dict(OPEN, branchId="other"), opening=True),
                     request(DOC + "/draft", "PATCH", dict(OPEN, modelId="other"), opening=True),
                     request(DRAFT, "PATCH", {"publish": True}), request(["documents", "publish", "sample"]),
                     request(COMMAND, body={"controls": []}, app=True), request(COMMAND + ["--extra"], body=OPEN)):
            with self.assertRaises(ValueError):
                self.host.dispatch(*spec)
        for change in (dict(branch_id="../other"), dict(base_url=ORIGIN + ".invalid"), dict(document_id="../sample")):
            binding, _ = request(DOC)
            binding["scope"]["target"].update(change)
            with self.assertRaises(ValueError):
                self.host.dispatch(binding, None)
        self.getter.assert_not_called()
        self.connection.assert_not_called()
        self.run.assert_not_called()

    def test_private_cli_no_ambient_config_or_secret_for_help(self):
        for command in (["--version"], ["documents", PATCH, "--help"]):
            self.host.dispatch(*request(command))
            self.assertNotIn("OMNI_API_TOKEN", self.run.call_args.kwargs["env"])
        self.getter.assert_not_called()
        for command in (["documents", "v2-get-draft", "sample", "copy", *FLAGS],
                        ["documents", "list-drafts", "sample", *FLAGS], COMMAND):
            binding, payload = request(command, body={"name": "Review"} if command == COMMAND else None)
            receipt = self.host.dispatch(binding, payload)
            self.assertEqual(receipt["returncode"], 0)
            kwargs = self.run.call_args.kwargs
            self.assertEqual(self.run.call_args.args[0], [str(self.config["executable"]), *command])
            self.assertEqual(kwargs["input_bytes"], payload)
            self.assertEqual(kwargs["expected_sha256"], PIN)
            self.assertEqual(kwargs["cwd"], HERE / "private")
            self.assertNotIn("PATH", kwargs["env"])
            self.assertIn("OMNI_API_TOKEN", kwargs["env"])
            self.assertTrue(0 < kwargs["timeout"] <= 30)

    def test_exact_model_reads_require_the_verified_draft_workbook(self):
        exact = [
            ["models", "list", "--modelid", "model", "--pagesize", "2", *FLAGS],
            ["models", "list", "--modelid", "workbook", "--pagesize", "2", *FLAGS],
            ["models", "yaml-get", "workbook", "--mode", "combined", "--fullyresolved", "true",
             "--includechecksums", "true", *FLAGS],
            ["models", "get-topic", "workbook", "orders", *FLAGS],
        ]
        for command in exact:
            with self.assertRaises(ValueError):
                self.host.dispatch(*request(command))
        self.host.bind_workbook("workbook")
        self.host.bind_workbook("workbook")
        with self.assertRaises(ValueError):
            self.host.bind_workbook("other")
        for command in exact:
            self.host.dispatch(*request([*command[:2], "--help"]))
        self.getter.assert_not_called()
        for command in exact:
            self.host.dispatch(*request(command))
            self.assertEqual(self.run.call_args.args[0][1:], command)
        self.assertEqual(self.getter.call_count, len(exact))

    def test_no_model_discovery_or_cross_workbook_commands(self):
        self.host.bind_workbook("workbook")
        for command in (["models", "list", *FLAGS],
                        ["models", "list", "--modelid", "other", "--pagesize", "2", *FLAGS],
                        ["models", "yaml-get", "other", "--mode", "combined", "--fullyresolved", "true",
                         "--includechecksums", "true", *FLAGS],
                        ["models", "get-topic", "other", "orders", *FLAGS],
                        ["models", "get-topic", "workbook", "--help", *FLAGS],
                        ["models", "get-topic", "workbook", "../other", *FLAGS],
                        ["models", "get-topic", "workbook", "orders", "--branchid", "other", *FLAGS]):
            with self.assertRaises(ValueError):
                self.host.dispatch(*request(command))
        with self.assertRaises(ValueError):
            self.host.dispatch(*request(["models", "get-topic", "workbook", "orders", *FLAGS], opening=True))
        self.getter.assert_not_called()
        self.run.assert_not_called()

    def test_rejects_redirects_malformed_oversized_and_delayed_responses(self):
        for reply in (self.response(302), self.response(data=b"x" * 513),
                      self.response(**{"Content-Length": "3"}), self.response(**{"Content-Encoding": "gzip"}),
                      TimeoutError()):
            self.conn.reset_mock()
            self.conn.getresponse.side_effect = [reply]
            with self.assertRaisesRegex(ValueError, "^draft_transport.interrupted$"):
                self.host.dispatch(*request(DOC))
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()

    def test_credential_echo_and_private_errors_are_withheld(self):
        value = secrets.token_urlsafe()
        self.getter.side_effect = lambda: value
        self.conn.getresponse.side_effect = lambda: self.response(data=value.encode())
        self.run.return_value.stdout = value.encode()
        for spec in (request(DOC), request(["documents", "list-drafts", "sample", *FLAGS])):
            with self.assertRaisesRegex(ValueError, "^draft_transport.interrupted$"):
                self.host.dispatch(*spec)
        self.run.return_value.stdout = b"{}"
        self.run.return_value.stderr = value.encode()
        result = self.host.dispatch(*request(["documents", "list-drafts", "sample", *FLAGS]))
        self.assertTrue(value not in str(result))


class PublishTransportTest(unittest.TestCase):
    def setUp(self):
        directory = transport.win.files.pinned_directory
        self.wire = DraftTransportTest()
        self.addCleanup(self.wire.doCleanups)
        self.wire.setUp()
        # Package pins still use the real source reader on native Windows.
        self.enterContext(patch.object(transport.win.files, "pinned_directory", directory))
        self.options = dict(private_parent=HERE, origin=ORIGIN, credential=self.wire.getter)
        self.check = dict(base_url=ORIGIN, document_id="sample", model_id="model", membership_id="member")
        self.full = dict(self.check, key_scope="user", user_id="person", draft_id="copy",
                         workbook_model_id="workbook")
        self.publish = DOC + "/draft/publish"
        self.early = (DOC, "/api/v1/whoami?modelId=model", "/api/v1/documents/sample/drafts",
                      "/api/v1/documents/sample/permissions?userId=member")
        self.later = (DOC + "/app", DRAFT, DRAFT + "/app", "/api/v1/models?modelId=model&pageSize=2",
                      "/api/v1/models/workbook/topic/Weekly%20orders")
        self.source_pin = transport.publish_pin
        self.pin = self.enterContext(patch.object(transport, "publish_pin", return_value=PIN))

    def binding(self, route, *, check=False, write=False):
        req, _ = request(route, "POST" if write else "GET")
        req["scope"] = dict(operation="app_publish_check" if check else "app_publish_read",
                            target=dict(self.check if check else self.full))
        if write:
            req["scope"].update(operation="native_app_publish_request", prepared_sha256=PIN)
            req["approval"] = dict(reference=PIN, binding_sha256=PIN, method="POST", path=req["url"],
                                   input_sha256=None, executable_sha256=PIN)
        return req

    def no_dispatch(self):
        self.wire.getter.assert_not_called()
        self.wire.connection.assert_not_called()
        self.wire.run.assert_not_called()

    def test_publish_target_and_source_rechecked_before_sign_in(self):
        pin = self.source_pin()
        self.assertRegex(pin, r"^[0-9a-f]{64}$")
        self.assertNotEqual(pin, transport.api_pin())
        with patch.object(transport, "api_pin", return_value=PIN):
            self.assertNotEqual(self.source_pin(), pin)
        for target in (dict(self.check, draft_id="copy"), dict(self.full, key_scope="organization"),
                       dict(self.full, document_id="copy"), dict(self.full, workbook_model_id="model"),
                       dict(self.full, branch_id=None), dict(self.full, base_url="https://other.omniapp.co"),
                       dict(self.check, membership_id=""), dict(self.full, user_id="../person")):
            with self.assertRaises(ValueError):
                transport.WindowsPublishTransport(target=target, **self.options)
        selected = dict(self.full)
        host = transport.WindowsPublishTransport(target=selected, **self.options)
        selected["draft_id"] = "other"
        req = self.binding(self.publish, write=True)
        req["scope"]["target"] = selected
        with self.assertRaises(ValueError):
            host.dispatch(req, None)
        self.pin.return_value = "0" * 64
        with self.assertRaises(ValueError):
            host.dispatch(self.binding(DOC), None)
        self.pin.return_value = PIN
        self.wire.private.side_effect = ValueError()
        with self.assertRaises(ValueError):
            host.dispatch(self.binding(DOC), None)
        self.no_dispatch()

    def test_preflight_reads_only_four_metadata_routes(self):
        host = transport.WindowsPublishTransport(target=self.check, **self.options)
        for route in (*self.later, self.publish, "/api/v1/documents/sample/permissions?userId=person"):
            with self.assertRaises(ValueError):
                host.dispatch(self.binding(route, check=True), None)
        for req in (self.binding(DOC), self.binding(self.publish, check=True, write=True)):
            with self.assertRaises(ValueError):
                host.dispatch(req, None)
        self.no_dispatch()
        for route in self.early:
            host.dispatch(self.binding(route, check=True), None)
            self.assertEqual(self.wire.conn.request.call_args.args, ("GET", route))

    def test_publication_reads_stay_on_the_named_target(self):
        host = transport.WindowsPublishTransport(target=self.full, **self.options)
        for route in (self.publish, DRAFT + "?extra=1", DOC + "/draft/other/app", DOC + "/app/settings",
                      "/api/v1/models", "/api/v1/models/other/topic/orders", "/api/v1/whoami?modelId=other"):
            with self.assertRaises(ValueError):
                host.dispatch(self.binding(route), None)
        with self.assertRaises(ValueError):
            host.dispatch(self.binding(DOC, check=True), None)
        self.no_dispatch()
        for route in (*self.early, *self.later):
            req = self.binding(route)
            receipt = host.dispatch(req, None)
            self.assertEqual(receipt["binding_sha256"], transport._digest(req))
            self.assertEqual(self.wire.conn.request.call_args.args, ("GET", route))
        self.wire.run.assert_not_called()

    def test_only_a_matching_bodyless_publish_can_run_once(self):
        host = transport.WindowsPublishTransport(target=self.full, **self.options)
        req = self.binding(self.publish, write=True)
        for key, value in (("reference", ""), ("binding_sha256", ""), ("method", "GET"), ("path", DOC),
                           ("input_sha256", PIN), ("executable_sha256", ""), ("additional", True)):
            with self.assertRaises(ValueError):
                host.dispatch(dict(req, approval=dict(req["approval"], **{key: value})), None)
        for key, value in (("operation", "app_publish_read"), ("prepared_sha256", ""), ("extra", True)):
            with self.assertRaises(ValueError):
                host.dispatch(dict(req, scope=dict(req["scope"], **{key: value})), None)
        for changes in (dict(approval=None), dict(credential=False), dict(transport="cli"),
                        dict(argv=COMMAND), dict(url="https://other.omniapp.co" + self.publish),
                        dict(method="PUT"), dict(input_sha256=PIN), dict(timeout=301),
                        dict(max_stdout=2 ** 30), dict(executable_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                host.dispatch(dict(req, **changes), None)
        for body in (b"", b"{}"):
            with self.assertRaises(ValueError):
                host.dispatch(req, body)
        for route in (DOC, DRAFT, self.publish + "?force=true", "/api/v2/documents/other/draft/publish"):
            with self.assertRaises(ValueError):
                host.dispatch(self.binding(route, write=True), None)
        self.no_dispatch()
        spec = importlib.util.spec_from_file_location("publish_process", SCRIPT.with_name("cli_process.py"))
        process = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(process)
        session = SimpleNamespace(
            qualify_execution=lambda policy: dict(qualified=True, binding_sha256=process.digest(policy),
                                                  executable_sha256=host.qualify()),
            authorize=lambda bound: dict(authorized=True, reference=PIN, binding_sha256=process.digest(bound)),
            execute_bounded=host.dispatch)
        executor = process.ManagedExecutor(session, "omni", req["scope"])
        grant = executor.authorize(dict(method="POST", path=req["url"], input_sha256=None))
        result = executor.request("POST", self.publish, None, max_bytes=512, approval=grant)
        self.assertEqual(result, (200, {}, b"{}"))
        self.assertEqual(self.wire.conn.request.call_args.args, ("POST", self.publish))
        self.assertIsNone(self.wire.conn.request.call_args.kwargs["body"])
        with self.assertRaises(ValueError):
            host.dispatch(req, None)
        self.wire.conn.request.assert_called_once()
        host.dispatch(self.binding(DOC), None)

    def test_publication_interruption_never_retries_or_redirects(self):
        host = transport.WindowsPublishTransport(target=self.full, **self.options)
        self.wire.conn.getresponse.side_effect = [self.wire.response(307)]
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "^publish_transport.interrupted$"):
                host.dispatch(self.binding(self.publish, write=True), None)
        self.wire.conn.request.assert_called_once()
        self.wire.conn.close.assert_called_once()
        self.wire.run.assert_not_called()

    def test_draft_transports_cannot_publish(self):
        with patch.object(transport, "api_pin", return_value=PIN):
            for host in (self.wire.host, transport.WindowsApiTransport(**self.options)):
                with self.assertRaises(ValueError):
                    host.dispatch(self.binding(self.publish, write=True), None)
                for opening in (True, False):
                    with self.assertRaises(ValueError):
                        host.dispatch(*request(self.publish, "POST", OPEN, app=True, opening=opening))
        self.no_dispatch()


if __name__ == "__main__":
    unittest.main()
