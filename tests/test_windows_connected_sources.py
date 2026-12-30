"""Portable source transport contracts. Synthetic responses, no credentials or network."""
from contextlib import contextmanager
import hashlib
import importlib.util
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "skills/omni-artifact-translator/scripts"
HOST = TESTS.parent / "skills/omni-artifact-accelerator/scripts"


def load(name, folder=SCRIPTS):
    spec = importlib.util.spec_from_file_location(name, folder / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SourceBoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.worker = load("windows_capture")

    def test_all_connected_http_adapters_use_the_bounded_worker(self):
        for name in sorted(self.worker.PROVIDERS):
            with self.subTest(name=name):
                reader = load(name + "_capture")
                files = reader.F.passive_files() if name == "tableau" else reader.F
                send = reader.transport if name == "businessobjects" else reader.default_transport
                url, auth = "https://example.invalid/read?offset=3", "fixture-token"
                args = ("GET", url, auth, None, 120, 15)
                with patch.object(sys, "platform", "win32"), patch.object(files, "native_worker") as factory:
                    send(*((url, auth, 120, 15) if name == "tableau" else args))
                    factory.return_value.transport.assert_called_once_with(name, *args)

    @contextmanager
    def bounded_reader(self, provider, send):
        worker = self.worker
        image = b"inert executable"
        files = SimpleNamespace(no_links=Path, mkdir_private=lambda p: p.mkdir(), read_path=lambda *_: image)
        reader = SimpleNamespace(_http_request=send)
        def execute(argv, **kw):
            self.assertEqual(argv[1:4], ["-I", "-S", "-B"])
            self.assertEqual(argv[4:6], ["-X", "utf8"])
            self.assertEqual(len(argv), 7)
            self.assertLessEqual(set(kw["env"]), {"SSL_CERT_FILE", "SSL_CERT_DIR"})
            self.assertTrue(Path(kw["cwd"]).is_dir())
            self.assertEqual(kw["expected_sha256"], hashlib.sha256(image).hexdigest())
            self.assertGreater(kw["timeout"], 0)
            result = worker._dispatch(kw["input_bytes"])
            self.assertLessEqual(len(result), kw["max_stdout"])
            return subprocess.CompletedProcess(argv, 0, result, b"")
        executor = SimpleNamespace(run=execute, ProcessError=ValueError)
        modules = {"windows_files": files, "windows_process": executor, provider + "_capture": reader}
        with patch.object(worker, "_load", side_effect=lambda p: modules[p.stem]):
            yield lambda *args: worker.transport(provider, *args)

    def test_looker_preserves_source_query_lineage_and_journal(self):
        fixture = load("test_looker_capture", TESTS)
        access = fixture.ACCESS
        results = []
        for name in ("direct", "bounded"):
            source = fixture.Transport()
            with self.bounded_reader("looker", source) as send:
                output = fixture.C.capture(fixture.request(), self.root / name, token=access,
                    allow_source_read=True, allow_source_query=True, now=fixture.NOW,
                    transport=send if name == "bounded" else source)
            self.assertEqual(output["status"], "complete")
            evidence = fixture.C.check_capture(output["output"])
            self.assertNotIn(fixture.ACCESS.encode(), Path(output["output"]).read_bytes())
            results.append((source.calls, evidence["source"], evidence["gaps"], evidence["captures"]))
        self.assertEqual(*results)

    def test_looker_interrupted_submission_never_resubmits(self):
        fixture = load("test_looker_capture", TESTS)
        access = fixture.ACCESS
        source = fixture.Transport()
        def stop(method, *rest):
            if method == "POST":
                raise SystemExit("interrupt after intent")
            return source(method, *rest)
        def capture(send, resume=False):
            return fixture.C.capture(fixture.request(), self.root / "evidence", token=access,
                     allow_source_read=True, allow_source_query=True, now=fixture.NOW,
                     transport=send, resume=resume)
        with self.bounded_reader("looker", stop) as send, self.assertRaises(SystemExit):
            capture(send)
        with self.bounded_reader("looker", source) as send:
            self.assertEqual(capture(send, True)["status"], "blocked")
        self.assertEqual(source.submissions, 0)

    def test_inventory_pagination_keeps_scope_and_grants(self):
        fixture = load("test_periscope_capture", TESTS)
        req, _ = fixture.prepare(self.root, list_dashboards=True)
        pages = [{"total_items": 2, "items_this_page": 1, "next_page_start": cursor,
                  "dashboards": [{"id": item, "name": title}]}
                 for cursor, item, title in [("page & two", "other-board", "Other"),
                                              (None, "api-board-uuid", "Garden")]]
        calls = []
        def http(method, url, headers, body, maximum, timeout):
            calls.append(url)
            return 200, {}, fixture.C.encoded(pages[len(calls) - 1])
        with self.bounded_reader("periscope", http) as send:
            with self.assertRaisesRegex(ValueError, "authority_unconfigured"):
                fixture.C.capture(req, self.root / "capture", transport=send)
            self.assertFalse(calls)
            result = fixture.C.capture(req, self.root / "capture", transport=send,
                                       authority=lambda *_: "test-only-key")
        self.assertEqual(result["status"], "acquired_requested_operations")
        self.assertEqual(len(calls), 2)
        self.assertIn("next_page_start=page+%26+two", calls[1])
        fixture.C.check_capture(Path(result["output"]))

    def test_worker_rejects_unapproved_routes_and_preserves_http_denials(self):
        args = ("https://example.invalid/source", "fixture", None, 512, 10)
        for name, method in (("looker", "DELETE"), ("import-bi-model", "POST"), ("tableau", "POST")):
            with self.assertRaises(ValueError):
                self.worker._request(name, method, *args)
        expected = (403, {"content-type": "text/plain"}, b"denied")
        with self.bounded_reader("looker", lambda *_: expected) as send:
            self.assertEqual(send("GET", *args), expected)

    def test_tableau_dma_keeps_the_selected_reader_and_definition(self):
        fixture = load("test_tableau_capture", TESTS)
        capture = fixture.capture
        before = fixture.run(fixture.Source(), self.root / "tableau")
        reader = self.root / "skills/data-model-accelerator/scripts/tableau_source.py"
        reader.parent.mkdir(parents=True)
        reader.write_bytes(b"# inert selected reader")
        pin = hashlib.sha256(reader.read_bytes()).hexdigest()
        def execute(argv, **kwargs):
            self.assertEqual(argv[1:4], ["-I", "-S", "-B"])
            self.assertEqual(Path(argv[-2]), reader)
            self.assertEqual(kwargs["env"], {})
            folder = Path(argv[-1])
            self.assertEqual([x.name for x in folder.iterdir()], ["definition.twb"])
            digest = hashlib.sha256((folder / "definition.twb").read_bytes()).hexdigest()
            return subprocess.CompletedProcess(argv, 0, capture.encoded({"schema_version": 1,
                "kind": "tableau_source_inventory", "assets": [{"path": "definition.twb", "sha256": digest}]}), b"")
        with patch.object(capture, "sys", SimpleNamespace(platform="win32")):
            result = capture.enrich_dma(before["output"], checkout=self.root,
                executable=Path(sys.executable).resolve(), expected_reader_sha256=pin, producer_revision="a" * 40, runner=execute)
        self.assertEqual(result["capture"]["previous_content_hash"], before["capture"]["content_hash"])
        self.assertFalse(list((self.root / "tableau").glob(".dma-read-*")))

    def test_sigma_and_domo_startup_identity_and_isolated_subprocess(self):
        for name in ("sigma", "domo"):
            with self.subTest(name=name), patch.dict(sys.modules):
                fixture = load("test_" + name + "_connected", TESTS)
                case = getattr(fixture, "Connected" + name.title())()
                case.setUp()
                self.addCleanup(case.doCleanups)
                obj, config, *_, request, calls = case.host()
                process = load("windows_source", HOST)
                with patch.object(process.files, "no_links", side_effect=Path), \
                     patch.object(process.files, "read_path", side_effect=lambda path, _: path.read_bytes()), \
                     patch.object(fixture.H, "process", process), \
                     patch.object(process.executor, "run", side_effect=obj.runner) as run:
                    obj.runner = process.runner(config["runtime"])
                    schema = fixture.H.ap.routing_helper('api_setup').KEYS
                    fields = (*schema['sigma'], schema['domo'][3], schema['omni'][0])
                    inputs = {key: secrets.token_hex(16) for key in fields}
                    with patch.dict(os.environ, inputs):
                        result = obj.run(request["request_id"])
                    self.assertFalse(result["target_write_authority"])
                    self.assertGreaterEqual(run.call_count, 2)
                    for argv, kwargs in calls:
                        self.assertNotIn("OMNI_API_TOKEN", kwargs["env"])
                        for value in inputs.values():
                            self.assertNotIn(value, str(argv))
                        self.assertEqual(kwargs["expected_sha256"], config["runtime"]["executable"]["sha256"])
                    self.assertFalse(any(k.startswith(("DOMO_", "SIGMA_")) for k in calls[0][1]["env"]))
                    Path(config["runtime"]["executable"]["path"]).write_bytes(b"changed")
                    with self.assertRaisesRegex(ValueError, "pin_changed"):
                        obj.check_runtime()


if __name__ == "__main__":
    unittest.main()
