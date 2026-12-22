"""Bound one already-scoped source call in a Windows job.

Only the parent source session selects URLs, scope, credentials and operation.
The isolated child calls that provider's original HTTP reader. Its only input
is the private pipe, never a URL, a secret or a file supplied on the CLI.
"""
from __future__ import annotations

import importlib.util
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit


PROVIDERS = frozenset({"looker", "powerbi", "hex", "tableau", "businessobjects",
                       "metabase", "microstrategy", "periscope", "qlik", "thoughtspot", "webfocus"})
HERE = Path(__file__).resolve().parent
MAX_FRAME = 64 * 1024**2
MAX_HEADER = 256 * 1024


def _load(path):
    spec = importlib.util.spec_from_file_location("_source_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _frame(metadata, data):
    header = json.dumps(metadata, allow_nan=False, separators=(",", ":")).encode("ascii")
    if len(header) > MAX_HEADER:
        raise ValueError("source.header_limit")
    return header + b"\n" + data


def _split(frame):
    head, sep, payload = frame.partition(b"\n")
    if not sep or len(head) > MAX_HEADER:
        raise ValueError("source.invalid_frame")
    return json.loads(head), payload


def _request(provider, method, url, auth, body, maximum, timeout):
    parsed = urlsplit(url)
    methods = {"GET", "POST"}
    if provider == "microstrategy" and parsed.path.endswith(("/answers", "/filters")):
        methods.add("PUT")  # Bound instance state on a granted report execution.
    if (provider not in PROVIDERS or method not in methods
            or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.fragment or type(maximum) is not int or not 0 < maximum <= 128 * 1024**2 - MAX_HEADER - 1
            or type(timeout) not in (float, int) or not 0 < timeout <= 3600
            or (body is not None and type(body) is not bytes)):
        raise ValueError("source.invalid_transport_request")
    if provider == "tableau" and (method != "GET" or body is not None):
        raise ValueError("source.invalid_tableau_request")
    return _frame([provider, method, url, auth, body is not None, maximum, timeout], body or b"")


def _dispatch(frame):
    (provider, method, url, auth, present, maximum, timeout), data = _split(frame)
    body = data if present else None
    if _request(provider, method, url, auth, body, maximum, timeout) != frame:
        raise ValueError("source.invalid_transport_request")
    reader = _load(HERE / (provider + "_capture.py"))
    if provider == "tableau":
        status, headers, raw = reader._http_get(url, auth, maximum, timeout)
    else:
        status, headers, raw = reader._http_request(method, url, auth, body, maximum, timeout)
    return _frame([status, headers], raw)


def executor():
    return _load(HERE.parents[1] / "omni-artifact-accelerator/scripts/windows_process.py")


def transport(provider, method, url, auth, body, maximum, timeout):
    frame = _request(provider, method, url, auth, body, maximum, timeout)
    if len(frame) > MAX_FRAME:
        raise ValueError("source.input_limit")
    scripts = HERE.parents[1] / "omni-artifact-accelerator" / "scripts"
    files = _load(scripts / "windows_files.py")
    process = executor()
    exe = files.no_links(sys.executable)
    image_sha = hashlib.sha256(files.read_path(exe, 256 * 1024**2)).hexdigest()
    with tempfile.TemporaryDirectory(prefix="oaa-read-") as tmp:
        cwd = files.no_links(Path(tmp) / "private")
        files.mkdir_private(cwd)
        env = {key: os.environ[key] for key in ("SSL_CERT_FILE", "SSL_CERT_DIR") if key in os.environ}
        try:
            result = process.run([str(exe), "-I", "-S", "-B", "-X", "utf8", str(files.no_links(__file__))],
                                  env=env, cwd=str(cwd), timeout=timeout, input_bytes=frame,
                                  max_stdout=maximum + MAX_HEADER + 1, max_stderr=8192,
                                  expected_sha256=image_sha)
        except process.ProcessError:
            raise OSError("source.bounded_transport_stopped") from None
    if result.returncode:
        raise OSError("source.bounded_transport_stopped")
    (status, headers), raw = _split(result.stdout)
    if type(status) is not int or type(headers) is not dict or len(raw) > maximum:
        raise OSError("source.invalid_transport_response")
    return status, headers, raw


if __name__ == "__main__":
    try:
        if sys.platform != "win32" or len(sys.argv) != 1 or not sys.flags.isolated or not sys.flags.no_site:
            raise ValueError
        data = sys.stdin.buffer.read(MAX_FRAME + 1)
        if len(data) > MAX_FRAME:
            raise ValueError
        sys.stdout.buffer.write(_dispatch(data))
    except Exception:
        # Never echo an HTTP exception, request credential or payload.
        raise SystemExit(1) from None
