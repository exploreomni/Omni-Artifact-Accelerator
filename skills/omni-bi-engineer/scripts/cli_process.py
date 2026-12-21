"""Bounded POSIX children and an optional operator-managed execution boundary."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import time

MAX_EXECUTABLE = 128 * 1024 * 1024
MAX_STDERR = 64 * 1024


class ProcessError(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class ManagedExecutor:
    """In-process trusted host only. The host enforces pins, deadlines and process isolation.

    No driver lookup, local credential fallback, subprocess or network access here.
    Hashes correlate the operator's decisions and receipts, never grant permission.
    """
    def __init__(self, host, tool, scope):
        if (tool != "omni" or type(scope) is not dict or not scope.get("operation")
                or not callable(getattr(host, "qualify_execution", None))
                or not callable(getattr(host, "execute_bounded", None))):
            raise ProcessError("An operator-qualified managed execution host is required")
        self._host = host
        self._policy = {"protocol": "oaa-managed-v1", "tool": tool, "scope": copy.deepcopy(scope),
                        "require": ["approved_executable_and_runtime", "private_cwd", "minimal_environment",
                                    "host_held_credential", "no_shell", "no_redirect", "bounded_streams",
                                    "timeout_and_tree_cleanup", "no_install", "no_retry"]}
        if "api_profile" in scope:
            self._policy["require"].append("bind_selected_api_profile")
        self.executable_sha256 = self.qualify()
        self._approval = None

    def qualify(self):
        try:
            result = self._host.qualify_execution(copy.deepcopy(self._policy))
        except Exception:
            raise ProcessError("Managed execution qualification unavailable") from None
        if (type(result) is not dict or result.get("qualified") is not True
                or result.get("binding_sha256") != digest(self._policy)
                or type(result.get("executable_sha256")) is not str
                or not re.fullmatch("[a-f0-9]{64}", result["executable_sha256"])
                or result["executable_sha256"] != getattr(self, "executable_sha256", result["executable_sha256"])):
            raise ProcessError("Managed execution policy or approved executable changed")
        # Old hosts may acknowledge the policy digest while using their
        # default account. Require explicit profile support on every check.
        if "api_profile" in self._policy["scope"] and result.get("api_profile_verified") is not True:
            raise ProcessError("Managed host must verify the selected Omni API profile and origin")
        return result["executable_sha256"]

    def authorize(self, binding):
        self._approval = None
        self.qualify()
        bound = dict(binding, managed_policy_sha256=digest(self._policy), executable_sha256=self.executable_sha256)
        try:
            decision = self._host.authorize(copy.deepcopy(bound))
        except Exception:
            raise ProcessError("Managed operation approval unavailable") from None
        if (type(decision) is not dict or decision.get("authorized") is not True
                or decision.get("binding_sha256") != digest(bound) or type(decision.get("reference")) is not str
                or not 0 < len(decision["reference"].strip()) <= 1024):
            raise ProcessError("Managed host authorization must cover the exact write")
        approval = {"reference": decision["reference"], "binding_sha256": digest(bound),
                    "executable_sha256": self.executable_sha256, "input_sha256": binding["input_sha256"],
                    "method": binding["method"], "path": binding["path"]}
        self._approval = copy.deepcopy(approval)
        return approval

    def _dispatch(self, request, payload, timeout, max_stdout, max_stderr):
        if (type(timeout) is not int or not 1 <= timeout <= 300
                or type(max_stdout) is not int or not 0 < max_stdout <= 32 * 1024 * 1024
                or type(max_stderr) is not int or not 0 <= max_stderr <= MAX_STDERR
                or payload is not None and (type(payload) is not bytes or len(payload) > 8 * 1024 * 1024)):
            raise ProcessError("Invalid managed request bounds")
        binding = {**copy.deepcopy(self._policy), **request, "executable_sha256": self.qualify(),
                   "timeout": timeout, "max_stdout": max_stdout, "max_stderr": max_stderr,
                   "input_sha256": hashlib.sha256(payload).hexdigest() if payload is not None else None}
        approval = binding.get("approval")
        if approval is not None:
            pending, self._approval = self._approval, None
            if (pending is None or approval != pending or pending["input_sha256"] != binding["input_sha256"]
                    or pending["method"] != binding.get("method", "CLI")
                    or pending["path"] != binding.get("url", binding.get("argv"))):
                raise ProcessError("Write has no matching single-use host authorization")
        try:
            result = self._host.execute_bounded(copy.deepcopy(binding), payload)
        except Exception:
            raise ProcessError("Managed transport interrupted; reconcile any write intent") from None
        if (type(result) is not dict or result.get("cleanup_verified") is not True
                or result.get("binding_sha256") != digest(binding)
                or result.get("executable_sha256") != self.executable_sha256
                or type(result.get("stdout")) is not bytes or len(result["stdout"]) > max_stdout
                or type(result.get("stderr_bytes")) is not int or not 0 <= result["stderr_bytes"] <= max_stderr
                or result.get("cancelled", False) is not False or result.get("timed_out", False) is not False):
            raise ProcessError("Managed response or cleanup unverified; reconcile any write intent")
        return result

    def run(self, args, *, input=None, timeout=60, max_stdout=8*1024*1024, max_stderr=MAX_STDERR,
            credential=False, approval=None):
        if (type(args) not in (tuple, list) or not 1 <= len(args) <= 256 or type(credential) is not bool
                or any(type(arg) is not str or len(arg) > 8192 or any(c in arg for c in "\0\r\n") for arg in args)
                or sum(len(arg) for arg in args) > 32768):
            raise ProcessError("Invalid managed arguments")
        command = tuple(args[:2])
        write = command == ("documents", "v2-patch-draft-by-identifier")
        read = command in {("documents", "v2-get-draft"), ("documents", "list-drafts"),
                           ("documents", "v2-get"), ("models", "list"), ("models", "yaml-get"),
                           ("models", "get-topic")}
        local = tuple(args) == ("--version",) or ((read or write) and list(args[2:]) == ["--help"])
        if local:
            if credential or input is not None or approval is not None:
                raise ProcessError("Help and version must run without a credential or input")
        elif (not credential or not (read or write) or write != (input is not None)
              or write != (approval is not None)):
            raise ProcessError("Unsupported managed command or missing write approval")
        response = self._dispatch({"transport": "cli", "argv": list(args), "credential": credential,
                                   "approval": approval}, input, timeout, max_stdout, max_stderr)
        if type(response.get("returncode")) is not int:
            raise ProcessError("Managed process status missing")
        return subprocess.CompletedProcess(args, response["returncode"], response["stdout"], b"")

    def request(self, method, route, payload, *, max_bytes, approval=None):
        origin = self._policy["scope"]["target"]["base_url"]
        if (method not in ("GET", "POST", "PUT", "PATCH") or not route.startswith("/api/")
                or any(c in route for c in "\0\r\n\\#") or (method != "GET" and not approval)):
            raise ProcessError("Invalid managed HTTP operation or missing approval")
        result = self._dispatch({"transport": "http", "method": method, "url": origin + route,
                                 "credential": True, "approval": approval}, payload, 60, max_bytes, MAX_STDERR)
        if (type(result.get("status")) is not int or not 100 <= result["status"] <= 599
                or 300 <= result["status"] < 400 or type(result.get("headers")) is not dict):
            raise ProcessError("Invalid or redirected managed HTTP response")
        return result["status"], result["headers"], result["stdout"]


def require_bounded_transport():
    if sys.platform == "win32":
        raise ProcessError("Packaged Omni CLI adapter unavailable on native Windows; use the host version preview")
    if os.name != "posix" or not hasattr(os, "killpg"):
        raise ProcessError("Bounded CLI transport requires a qualified POSIX host")


def pinned_file(path, expected, executable=False):
    """Host-selected bytes only; pins are integrity, never permission to execute."""
    if not isinstance(path, str) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ProcessError("CLI path and SHA256 must be explicitly configured")
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or any(x.is_symlink() for x in (p, *p.parents)):
        raise ProcessError("CLI path must be absolute and canonical without links")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_EXECUTABLE
                or before.st_mode & 0o022 or (executable and not os.access(p, os.X_OK))):
            raise ProcessError("CLI file must be bounded, regular and not group/world writable")
        digest, size, prefix = hashlib.sha256(), 0, b""
        while True:
            raw = os.read(fd, min(65536, MAX_EXECUTABLE + 1 - size))
            if not raw:
                break
            if not prefix:
                prefix = raw[:2]
            size += len(raw)
            if size > MAX_EXECUTABLE:
                raise ProcessError("CLI file exceeds byte limit")
            digest.update(raw)
        after = os.fstat(fd)
        if (size != before.st_size or (before.st_mtime_ns, before.st_ctime_ns, before.st_size)
                != (after.st_mtime_ns, after.st_ctime_ns, after.st_size) or digest.hexdigest() != expected):
            raise ProcessError("CLI executable/runtime pin mismatch or file changed")
        return prefix
    finally:
        os.close(fd)


def command(environment):
    """Resolve no PATH entries, shell startup, shebang interpreter or packages."""
    require_bounded_transport()
    path, sha = environment.get("OAA_OMNI_CLI_PATH"), environment.get("OAA_OMNI_CLI_SHA256")
    runtime, runtime_sha = environment.get("OAA_OMNI_RUNTIME_PATH"), environment.get("OAA_OMNI_RUNTIME_SHA256")
    prefix = pinned_file(path, sha, executable=not runtime)
    if runtime or runtime_sha:
        if pinned_file(runtime, runtime_sha, executable=True) == b"#!":
            raise ProcessError("CLI runtime must be a native executable, not a shebang wrapper")
        return [runtime, path]
    if prefix == b"#!":
        raise ProcessError("CLI script requires an explicitly pinned interpreter")
    return [path]


def environment(directory, token=None):
    """Fresh config/home prevents accidental ambient profile credential loading."""
    result = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "HOME": str(directory),
              "XDG_CONFIG_HOME": str(directory), "TMPDIR": str(directory)}
    if token is not None:
        result["OMNI_API_TOKEN"] = token
    return result


def run(argv, *, input=None, env, cwd, timeout=60, max_stdout=8 * 1024 * 1024,
        max_stderr=MAX_STDERR):
    """Drain all pipes concurrently, stop at byte/deadline limits, reap leader.

    POSIX process groups clean up cooperating descendants. A child process
    can leave its process group. The host must enforce isolation independently.
    """
    require_bounded_transport()
    if input is not None and (not isinstance(input, bytes) or len(input) > max_stdout):
        raise ProcessError("CLI request exceeds bounded size")
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE if input else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd,
                            shell=False, close_fds=True, start_new_session=True, bufsize=0)
    stdout, stderr_bytes, sent = bytearray(), 0, 0
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            for stream, name in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, name)
            if proc.stdin:
                os.set_blocking(proc.stdin.fileno(), False)
                selector.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
            while selector.get_map() or proc.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ProcessError("CLI deadline exceeded; reconcile any write intent")
                for key, _ in selector.select(min(remaining, .1)):
                    stream = key.fileobj
                    if key.data == "stdin":
                        try:
                            sent += os.write(stream.fileno(), memoryview(input)[sent:sent + 65536])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            raise ProcessError("CLI input closed before delivery; reconcile any write intent") from None
                        if sent == len(input):
                            selector.unregister(stream)
                            stream.close()
                        continue
                    try:
                        chunk = os.read(stream.fileno(), 65536)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(stream)
                        stream.close()
                    elif key.data == "stdout":
                        if len(stdout) + len(chunk) > max_stdout:
                            raise ProcessError("CLI stdout limit exceeded; reconcile any write intent")
                        stdout.extend(chunk)
                    else:
                        stderr_bytes += len(chunk)
                        if stderr_bytes > max_stderr:
                            raise ProcessError("CLI stderr limit exceeded; reconcile any write intent")
        return subprocess.CompletedProcess(argv, proc.returncode, bytes(stdout), b"")
    finally:
        # Never retain stderr or echo command/input/environment values.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
            proc.wait()
