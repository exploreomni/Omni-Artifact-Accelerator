"""Private transports for the built-in Windows draft and App publish sessions.

Use only inside that trusted boundary, after the session independently verifies
the tenant, principal, effective access, single-use decision and request.
Draft transports cannot publish. Publication has its own HTTPS-only scope and pin.
"""
from copy import deepcopy
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, unquote


_scripts = Path(__file__).resolve().parents[2] / "omni-artifact-accelerator" / "scripts"
_spec = importlib.util.spec_from_file_location("draft_windows_source", _scripts / "windows_source.py")
win = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(win)

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_PIN = re.compile(r"[a-f0-9]{64}")
_ORIGIN = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.omniapp\.co(?::443)?")
_PATCH = "v2-patch-draft-by-identifier"
_READS = {"list-drafts", "v2-get-draft", "v2-get"}
_MODEL_READS = {"list", "yaml-get", "get-topic"}
_DASHBOARD = {"name", "description", "summary", "queryPresentations", "controls", "settings", "containers"}


def _require(ok):
    if not ok:
        raise ValueError("draft_transport.invalid_request")


def _identifier(value):
    _require(type(value) is str and _ID.fullmatch(value))
    return value


def _digest(binding):
    raw = json.dumps(binding, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _body(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _approved(request, method, path, payload):
    # The session has already consumed and verified the independent approval.
    # Reject mismatched dispatch arguments before requesting any credential.
    value = request["approval"]
    _require(type(payload) is bytes and 0 < len(payload) <= 8 * 1024**2
             and type(value) is dict and _PIN.fullmatch(value["reference"]) and _PIN.fullmatch(value["binding_sha256"])
             and value["method"] == method and value["path"] == path
             and value["executable_sha256"] == request["executable_sha256"]
             and value["input_sha256"] == request["input_sha256"] == hashlib.sha256(payload).hexdigest())
    data = json.loads(payload.decode("utf-8"), object_pairs_hook=_body, parse_constant=lambda _: _require(False))
    _require(type(data) is dict and data)
    return data


def _read_only(req, payload):
    _require(req["approval"] is None and req["input_sha256"] is None and payload is None)


def _cli(req, target, payload, workbook):
    args = req["argv"]
    _require(type(args) is list and all(type(arg) is str for arg in args))
    if args[0] == "models":
        # The native baseline verifier needs the exact shared and draft
        # workbook snapshots. Unfiltered model listing is never permitted.
        _read_only(req, payload)
        _require(workbook and workbook != target["model_id"] and args[1] in _MODEL_READS)
        if req["credential"] is False:
            _require(args[2:] == ["--help"])
            return
        _require(req["credential"] is True)
        if args[1] == "list":
            _require(args[3] in {target["model_id"], workbook, target["branch_id"]})
            expected = ["models", "list", "--modelid", args[3], "--pagesize", "2"]
        elif args[1] == "yaml-get":
            expected = ["models", "yaml-get", workbook, "--mode", "combined",
                        "--fullyresolved", "true", "--includechecksums", "true"]
        else:
            _require(re.fullmatch(r"\w[\w .-]{0,253}", args[3]) and ".." not in args[3])
            expected = ["models", "get-topic", workbook, args[3]]
        _require(args == expected + ["--base-url", target["base_url"], "--profile", target["profile"], "--format", "json"])
        return
    if req["credential"] is False:
        _read_only(req, payload)
        _require(args == ["--version"] or (len(args) == 3 and args[0] == "documents"
                 and args[1] in _READS | {_PATCH} and args[2] == "--help"))
        return
    _require(req["credential"] is True and args[0] == "documents")
    action = args[1]
    _require(action in _READS | {_PATCH})
    expected = ["documents", action, target["document_id"]]
    if action in (_PATCH, "v2-get-draft"):
        expected.append(target["draft_id"])
    expected += ["--base-url", target["base_url"], "--profile", target["profile"], "--format", "json"]
    if action == _PATCH:
        _require(req["scope"]["surface"] == "dashboard")
        expected += ["--body", "-"]
        _require(_approved(req, "CLI", expected, payload).keys() <= _DASHBOARD)
    else:
        _read_only(req, payload)
    _require(args == expected)


def _model_read(path, target, workbook):
    """Limit baseline reads to the previously inspected draft workbook and its ancestry."""
    _require(workbook and workbook != target["model_id"])
    prefix = "/api/v1/models"
    ids = (target["model_id"], workbook, target["branch_id"])
    if path in {prefix + "?modelId=" + ident + "&pageSize=2" for ident in ids if ident}:
        return
    base = prefix + "/" + workbook
    if path == base + "/yaml?mode=combined&fullyResolved=true&includeChecksums=true":
        return
    topic = base + "/topic/"
    _require(path.startswith(topic))
    name = unquote(path[len(topic):], errors="strict")
    _require(re.fullmatch(r"\w[\w .-]{0,253}", name) and ".." not in name
             and path == topic + quote(name, safe=""))


def _route(req, target, payload, *, api=False, workbook=None):
    method, url, origin = req["method"], req["url"], target["base_url"]
    _require(req["credential"] is True and type(url) is str and url.startswith(origin + "/api/"))
    path = url[len(origin):]
    doc = target["document_id"]
    parent = "/api/v2/documents/" + doc
    v1 = "/api/v1/documents/" + doc
    draft = parent + "/draft"
    app = req["scope"]["surface"] == "app"
    opening = req["scope"]["operation"] == "open_draft"
    if method == "GET":
        _read_only(req, payload)
        if api and not opening and path.startswith("/api/v1/models"):
            _model_read(path, target, workbook)
            return path
        if path in {parent, v1 + "/drafts", "/api/v1/whoami?modelId=" + target["model_id"],
                    v1 + "/permissions?userId=" + target["principal_id"]}:
            return path
        if opening:
            _require("expected_parent_sha256" in req["scope"])
        if app and opening and path == parent + "/app":
            return path
        _require(path.startswith(draft + "/"))
        ident = _identifier(path[len(draft) + 1:].split("/")[0])
        _require(ident != doc and (opening or ident == target["draft_id"]))
        named = draft + "/" + ident
        _require(path == named or app and path == named + "/app")
        return path
    body = _approved(req, method, url, payload)
    if opening:
        _require(path == draft and method == "PATCH" and set(body) == {"modelId", "workbookModelId"}
                 and body["modelId"] == target["model_id"] and _identifier(body["workbookModelId"]))
    else:
        named = draft + "/" + target["draft_id"]
        if app:
            _require(path == named + "/app")
            if method == "PATCH":
                _require(set(body) == {"htmlEdits"} and type(body["htmlEdits"]) is list
                         and 1 <= len(body["htmlEdits"]) <= 20)
                for edit in body["htmlEdits"]:
                    _require(type(edit) is dict and {"search", "replace"} <= edit.keys() <= {"search", "replace", "replaceAll"}
                             and type(edit["search"]) is str and edit["search"] and type(edit["replace"]) is str
                             and edit.get("replaceAll", False) is False)
            else:
                _require(method == "PUT" and set(body) == {"html", "settings"}
                         and type(body["html"]) is str and body["html"] and type(body["settings"]) is dict)
        else:
            _require(path == named and method == "PATCH" and body.keys() <= _DASHBOARD)
    return path


def _remaining(deadline):
    left = deadline - time.monotonic()
    _require(left > 0)
    return left


def _interrupt(stream):
    try:
        stream.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class WindowsDraftTransport:
    """The session supplies pinned CLI configuration and a private credential getter."""

    api_only = False

    def __init__(self, *, executable, executable_sha256, private_parent, origin, credential):
        _require(type(origin) is str and _ORIGIN.fullmatch(origin) and callable(credential)
                 and type(executable_sha256) is str and _PIN.fullmatch(executable_sha256))
        self._workbook = None
        self._exe, self._pin = Path(executable), executable_sha256
        self._parent, self._origin, self._credential = Path(private_parent), origin, credential
        _require(self._parent.is_absolute() and self._exe.is_absolute() and self._exe.suffix.lower() == ".exe")

    def bind_workbook(self, workbook):
        """Called only after the session verifies the selected draft and its live workbook."""
        _require(_identifier(workbook) and self._workbook in (None, workbook))
        self._workbook = workbook

    def qualify(self):
        """Recheck the reviewed binary and private local NTFS workspace without signing in."""
        try:
            _require(_ORIGIN.fullmatch(self._origin))
            win.files.check_workspace(self._parent)
            win.files.check_private_project(self._parent)
            win.pinned_file(str(self._exe), self._pin, executable=True)
            return self._pin
        except Exception:
            raise ValueError("draft_transport.qualification_required") from None

    def _value(self):
        value = self._credential()
        _require(type(value) is str and re.fullmatch(r"[!-~]{1,8192}", value))
        return value

    def _execute(self, req, payload, deadline):
        with win.files.pinned_directory(self._parent, private_root=True):
            with win.private_home(prefix="od-", dir=self._parent) as home:
                env = win.environment(home)
                env["OMNI_NO_UPDATE_NOTIFIER"] = "1"
                value = self._value() if req["credential"] else None
                if value is not None:
                    env["OMNI_API_TOKEN"] = value
                response = win.executor.run([str(self._exe), *req["argv"]], cwd=home,
                    env=env, timeout=_remaining(deadline), max_stdout=req["max_stdout"],
                    max_stderr=req["max_stderr"], expected_sha256=self._pin, input_bytes=payload)
                _require(value is None or value.encode() not in response.stdout)
                return dict(returncode=response.returncode, stdout=response.stdout, stderr_bytes=len(response.stderr))

    def _request(self, req, path, payload, deadline):
        # Avoid inherited proxy, netrc, debugging and TLS key logging settings.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn = HTTPSConnection(self._origin[8:], timeout=_remaining(deadline), context=context)
        try:
            conn.set_debuglevel(0)
            conn.connect()
            conn.auto_open = False
            stream = conn.sock
            timer = threading.Timer(_remaining(deadline), _interrupt, args=(stream,))
            timer.start()
            try:
                value = self._value()
                stream.settimeout(_remaining(deadline))
                conn.request(req["method"], path, body=payload, headers={
                    "Authorization": "Bearer " + value, "Content-Type": "application/json",
                    "Accept-Encoding": "identity", "Connection": "close"})
                with conn.getresponse() as response:
                    _require(200 <= response.status <= 599 and not 300 <= response.status < 400
                             and response.getheader("Content-Encoding", "identity") == "identity")
                    length = response.getheader("Content-Length")
                    if length is not None:
                        _require(length.isdigit() and int(length) <= req["max_stdout"] and not response.chunked)
                    data = bytearray()
                    while True:
                        _remaining(deadline)
                        chunk = response.read1(min(65536, req["max_stdout"] + 1 - len(data)))
                        if not chunk:
                            break
                        data.extend(chunk)
                        _require(len(data) <= req["max_stdout"])
                    _require((length is None or int(length) == len(data)) and value.encode() not in data)
                    return dict(status=response.status, headers={}, stdout=bytes(data), stderr_bytes=0)
            finally:
                timer.cancel()
                timer.join()
        finally:
            conn.close()

    def _bounded(self, binding):
        req = deepcopy(binding)
        _require(req["protocol"] == "oaa-managed-v1" and req["tool"] == "omni"
                 and req["executable_sha256"] == self._pin
                 and type(req["timeout"]) is int and 1 <= req["timeout"] <= 300
                 and type(req["max_stdout"]) is int and 0 < req["max_stdout"] <= 32 * 1024**2
                 and type(req["max_stderr"]) is int and 0 <= req["max_stderr"] <= 65536)
        return req, time.monotonic() + req["timeout"]

    def _send(self, req, path, payload, deadline):
        binding_sha256 = _digest(req)
        self.qualify()
        result = (self._execute(req, payload, deadline) if req["transport"] == "cli" else
                  self._request(req, path, payload, deadline))
        _remaining(deadline)
        _require(len(result["stdout"]) <= req["max_stdout"] and result["stderr_bytes"] <= req["max_stderr"])
        return dict(result, executable_sha256=self._pin, cleanup_verified=True, binding_sha256=binding_sha256)

    def dispatch(self, binding, payload):
        """Send once after the exact grant. Keep errors, headers and stderr private."""
        try:
            req, deadline = self._bounded(binding)
            scope = req["scope"]
            target = scope["target"]
            _require(scope["operation"] in ("named_draft", "open_draft") and scope["surface"] in ("dashboard", "app")
                     and target["base_url"] == self._origin)
            if target["branch_id"] is not None:
                _require(scope["operation"] == "named_draft" and _identifier(target["branch_id"]))
            keys = {"branch_id", "base_url", "document_id", "model_id", "profile", "principal_id"}
            for key in ("document_id", "model_id", "profile", "principal_id"):
                _identifier(target[key])
            if scope["operation"] == "named_draft":
                _require(set(target) == keys | {"draft_id", "token_env"}
                         and _identifier(target["draft_id"]) != target["document_id"])
            else:
                _require(set(target) == keys)
                # Access checks precede preparation. Only the four metadata routes
                # above may run without the paired candidate and parent digests.
                if "expected_parent_sha256" in scope or "candidate_sha256" in scope:
                    _require(_PIN.fullmatch(scope["expected_parent_sha256"]) and _PIN.fullmatch(scope["candidate_sha256"]))
                else:
                    _require(req["method"] == "GET")
            if req["transport"] == "cli":
                _require(not self.api_only and scope["operation"] == "named_draft")
                _cli(req, target, payload, self._workbook)
                path = None
            else:
                _require(req["transport"] == "http")
                path = _route(req, target, payload, api=self.api_only, workbook=self._workbook)
            return self._send(req, path, payload, deadline)
        except Exception:
            raise ValueError("draft_transport.interrupted") from None


def api_pin():
    """Bind API approvals to the supplied first-party source. This digest never grants access."""
    here = Path(__file__).resolve().parent
    paths = [here / name for name in ("windows_draft_transport.py", "windows_draft_host.py",
             "omni_draft_open.py", "omni_native.py", "cli_process.py", "windows_draft_consent.py")]
    paths.extend(here.parents[1] / "omni-artifact-accelerator/scripts" / name for name in
                 ("windows_draft_local.py", "accelerator_start.py", "api_setup.py"))
    paths.append(here.parents[1] / "omni-app-engineer/scripts/omni_app_native.py")
    return _source_pin(paths)


def publish_pin():
    """Keep publication approval distinct from any approval to edit a draft."""
    app = Path(__file__).resolve().parents[2] / "omni-app-engineer" / "scripts"
    paths = [app / name for name in ("windows_app_publish.py", "native_authoring.py", "native_write_gate.py")]
    return _digest({"draft": api_pin(), "publish": _source_pin(paths)})


def _source_pin(paths):
    pins = {}
    for source in paths:
        if os.name == "nt":
            data = win.files.read_path(source, 2 * 1024**2)
        else:
            _require(not source.is_symlink() and source.is_file())
            data = source.read_bytes()
        _require(data)
        pins[source.name] = hashlib.sha256(data).hexdigest()
    return _digest(pins)


class WindowsApiTransport(WindowsDraftTransport):
    """Use the fixed HTTPS request set without discovering, loading or running an external CLI."""

    api_only = True

    @staticmethod
    def _current_pin():
        return api_pin()

    def __init__(self, *, private_parent, origin, credential):
        _require(type(origin) is str and _ORIGIN.fullmatch(origin) and callable(credential))
        self._parent, self._origin, self._credential = Path(private_parent), origin, credential
        _require(self._parent.is_absolute() and ".." not in self._parent.parts)
        self._workbook = None
        self._pin = self._current_pin()

    def qualify(self):
        try:
            _require(_ORIGIN.fullmatch(self._origin))
            win.files.check_workspace(self._parent)
            win.files.check_private_project(self._parent)
            _require(self._pin == self._current_pin())
            return self._pin
        except Exception:
            raise ValueError("draft_transport.qualification_required") from None

    def _execute(self, req, payload, deadline):
        raise ValueError("draft_transport.api_only")


class WindowsPublishTransport(WindowsApiTransport):
    """Bind one user, document and draft, or only the four preflight metadata reads."""

    @staticmethod
    def _current_pin():
        return publish_pin()

    def __init__(self, *, private_parent, origin, credential, target):
        initial = {"base_url", "document_id", "model_id", "membership_id"}
        complete = initial | {"draft_id", "workbook_model_id", "user_id", "key_scope"}
        _require(type(target) is dict)
        target = dict(target)
        _require(set(target) in (initial, complete) and type(target["base_url"]) is str
                 and target["base_url"] == origin)
        for key in set(target) - {"base_url", "key_scope"}:
            _identifier(target[key])
        self._checking = set(target) == initial
        if not self._checking:
            _require(target["key_scope"] == "user" and target["draft_id"] != target["document_id"]
                     and target["workbook_model_id"] != target["model_id"])
        self._target = target
        self._attempted = threading.Lock()
        super().__init__(private_parent=private_parent, origin=origin, credential=credential)

    def _read_path(self, path, document):
        target = self._target
        v1 = "/api/v1/documents/" + target["document_id"]
        if path in {document, v1 + "/drafts", "/api/v1/whoami?modelId=" + target["model_id"],
                    v1 + "/permissions?userId=" + target["membership_id"]}:
            return
        _require(not self._checking)
        if path.startswith("/api/v1/models"):
            _model_read(path, dict(target, branch_id=None), target["workbook_model_id"])
            return
        draft = document + "/draft/" + target["draft_id"]
        _require(path in {document + "/app", draft, draft + "/app"})

    def dispatch(self, binding, payload):
        """The session consumes consent. Recheck the exact bodyless request before sign-in."""
        try:
            req, deadline = self._bounded(binding)
            _require(set(req) <= {"protocol", "tool", "scope", "require", "transport", "method", "url",
                                  "credential", "approval", "executable_sha256", "timeout",
                                  "max_stdout", "max_stderr", "input_sha256"}
                     and req["transport"] == "http" and req["credential"] is True
                     and payload is None and req["input_sha256"] is None
                     and type(req["url"]) is str and req["url"].startswith(self._origin + "/api/"))
            path = req["url"][len(self._origin):]
            document = "/api/v2/documents/" + self._target["document_id"]
            scope = req["scope"]
            _require(type(scope) is dict and scope["target"] == self._target)
            if req["method"] == "GET":
                _read_only(req, payload)
                expected = "app_publish_check" if self._checking else "app_publish_read"
                _require(set(scope) == {"operation", "target"} and scope["operation"] == expected)
                self._read_path(path, document)
            else:
                _require(not self._checking and req["method"] == "POST"
                         and path == document + "/draft/publish"
                         and set(scope) == {"operation", "target", "prepared_sha256"}
                         and scope["operation"] == "native_app_publish_request"
                         and _PIN.fullmatch(scope["prepared_sha256"]))
                grant = req["approval"]
                _require(type(grant) is dict and set(grant) == {"reference", "binding_sha256",
                         "executable_sha256", "method", "path", "input_sha256"}
                         and _PIN.fullmatch(grant["reference"]) and _PIN.fullmatch(grant["binding_sha256"])
                         and grant["method"] == "POST" and grant["path"] == req["url"]
                         and grant["executable_sha256"] == self._pin and grant["input_sha256"] is None)
                # Consume even if the response is interrupted. Only readback can reconcile it.
                _require(self._attempted.acquire(blocking=False))
            return self._send(req, path, None, deadline)
        except Exception:
            raise ValueError("publish_transport.interrupted") from None
