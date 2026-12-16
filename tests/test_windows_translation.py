"""Offline evidence qualification. Run on the native host, without credentials or BI clients."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "skills/omni-artifact-translator/scripts"


def load(name, folder=SCRIPTS):
    spec = importlib.util.spec_from_file_location(name, folder / (name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def fixtures(name):
    return load("test_" + name, TESTS)


T = load("translate_artifact")
CAPTURES = ("businessobjects", "hex", "metabase", "microstrategy", "periscope",
            "powerbi", "qlik", "tableau", "thoughtspot", "webfocus")


def adapter(platform):
    """A pinned object or an uninterpreted file, with no external producer execution."""
    file = {"path": "sales.json", "sha256": hashlib.sha256(b"{}").hexdigest(), "status": "parsed"}
    return {"schema_version": 1, "kind": "source_adapter_result", "source": platform,
            "adapter_version": 1, "execution_performed": False, "source_files": [file],
            "objects": [{"id": "sales", "occurrence_id": "first", "kind": "visual",
                         "evidence": {**file, "locator": "$"}}],
            "expressions": [], "dependencies": [], "gaps": []}


def canonical(dashboard):
    visual = load("looker_visual")
    digest = visual.dma_sha(dashboard)
    value = {"schema_version": 1, "kind": "canonical_dashboard", "source_payload": dashboard,
             "source": {"platform": "looker", "dashboard_id": dashboard["id"],
                        "payload_sha256": digest, "dashboard_sha256": digest}}
    for collection, key in (("tiles", "dashboard_elements"), ("filters", "dashboard_filters"),
                            ("layouts", "dashboard_layouts")):
        value[collection] = [{"source_payload": row, "source_payload_sha256": visual.dma_sha(row),
                              "source_path": f"/{key}/{i}", "id": row["id"]}
                             for i, row in enumerate(dashboard[key])]
    return value


def saved_tableau(root):
    fixture = fixtures("tableau_capture")
    link = "https://source.example.invalid/workbook.twb"
    path = root / "saved.twb"
    path.write_bytes(fixture.TWB)
    record = {"record_id": "definition", "tool": "download-workbook",
              "arguments": {"workbookId": "workbook-1", "includeExtract": False},
              "response": {"content": [{"type": "resource_link", "uri": link,
                                        "mimeType": "application/xml", "name": path.name}]},
              "transfer": {"path": path.name, "sha256": hashlib.sha256(fixture.TWB).hexdigest(),
                           "bytes": len(fixture.TWB), "reference_sha256": hashlib.sha256(link.encode()).hexdigest(),
                           "provenance_reference": "Synthetic transfer receipt"}}
    result = fixture.capture.import_mcp(fixture.request(), {"schema_version": "tableau-mcp-intake.v1",
                                         "records": [record]}, directory=root / "capture",
                                         transfer_directory=root, allow_source_read=True)
    return result["capture"]


def partial_hex(root):
    # A saved partial capture can exist before any native YAML arrives.
    fixture = fixtures("hex_capture")
    capture = fixture.C
    value = capture.new_envelope(capture.validate_request(fixture.request()), "supplied_files", fixture.NOW)
    directory = capture.F.private_directory(root / "capture")
    capture.add_definition(directory, value, "extra.json", b"{}")
    capture.save(directory, value)
    return value


def sample(name, root):
    if name.endswith("-capture"):
        source = name[:-8]
        if source == "rdl-report":
            fixture = fixtures("report_source_capture")
            request, source, directory = fixture.prepare(root)
            # The original test helper uses text mode. Keep the original XML bytes on CRLF hosts.
            snapshot = json.loads((source / request["snapshot_path"]).read_bytes())
            (source / request["definition_path"]).write_bytes(snapshot["report_xml"]["content"].encode())
            return fixture.C.import_local(request, source, directory)["capture"], None
        if source == "tableau":
            return saved_tableau(root), None
        if source == "powerbi":
            return fixtures("powerbi_visual_bridge").capture_fixture(root / "capture")["capture"], None
        if source == "looker":
            f = fixtures("looker_capture")
            request = {**f.request(), "queries": [], "renders": []}
            return f.C.import_api(request, f.C.encoded(f.dashboard()), root / "capture",
                                  allow_source_read=True)["capture"], None
        if source == "hex":
            return partial_hex(root), None
        _, result = fixtures(source + "_capture").prepare(root)
        if source == "businessobjects":
            return json.loads(Path(result["path"]).read_bytes()), None
        return result["capture"], None
    if name in ("looker-api", "normalized-inventory", "dma-inventory", "looker-canonical"):
        f = fixtures("translation")
        if name == "looker-api":
            return f.looker(), None
        if name == "normalized-inventory":
            return f.normalized(), None
        if name == "looker-canonical":
            return canonical(f.looker()), T.DMA_REVISION
        return f.dma("tableau"), T.DMA_REVISION
    if name.endswith("-adapter"):
        if name == "webfocus-adapter":
            f = fixtures("webfocus_visual")
            return f.report_fixture(True)[1], f.V.DMA_REVISION
        if name == "periscope-adapter":
            f = fixtures("periscope_visual_bridge")
            return f.fixture(), f.REVISION
        return adapter(name.split("-")[0]), T.DMA_REVISION
    if name.endswith("-agent"):
        f = fixtures("migration_sources")
        return (f.sigma_snapshot(), f.SIGMA) if name == "sigma-agent" else (f.domo_bundle(), f.DOMO)
    if name == "metabase-api":
        return fixtures("metabase_visual").snapshot(), None
    if name in ("rdl-report", "crystal-report"):
        return fixtures(name.replace("-", "_")).snapshot_fixture(), None
    return fixtures(name.split("-")[0] + "_visual").snapshot_fixture(), None


class OfflineTranslation(unittest.TestCase):
    def test_every_cli_format_matches_the_in_memory_projection(self):
        for name in T.FORMATS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                value, revision = sample(name, root)
                if name.endswith("-capture"):
                    verifier = {"rdl-report-capture": "report_source_capture",
                                "businessobjects-capture": "businessobjects_capture"}.get(name, name[:-8] + "_visual")
                    load(verifier).verify_capture_files(value, root / "capture")
                source, output = root / "saved export.json", root / "projection.json"
                raw = T.encoded(value)
                source.write_bytes(raw)
                expected = T.translate(raw, name, revision)
                expected["source"]["input_filename"] = source.name
                command = [sys.executable, "-I", "-S", "-B", T.__file__, str(source),
                           "--format", name, "--output", str(output)]
                if revision:
                    command.extend(["--producer-revision", revision])
                proc = subprocess.run(command, capture_output=True, text=True, timeout=30)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(output.read_bytes(), T.encoded(expected) + b"\n")
                # Exercise Windows selection for every format even in POSIX regression runs.
                with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"fcntl": None}), \
                        patch.object(T, "windows_files") as get, redirect_stdout(io.StringIO()):
                    windows = get.return_value
                    windows.read_path.return_value = raw
                    self.assertEqual(T.main(command[5:]), 0)
                    windows.read_path.assert_called_once_with(source, T.MAX_BYTES)
                    windows.private_write.assert_called_once_with(output, output.read_bytes())
                self.assertGreater(len(expected["assets"]), 0)
                self.assertEqual(json.loads(proc.stdout), {"assets": len(expected["assets"]),
                    "gaps": len(expected["gaps"]), "native_validation": "not_run",
                    "status": "projected_with_review_gaps"})
                if sys.platform == "win32":
                    windows = T.windows_files()
                    with windows.pinned_directory(root) as parent:
                        with windows._child(parent.handle, output.name, windows.READ_CONTROL | windows.READ_ATTR,
                                            directory=False) as file:
                            windows._private(file, False)
                else:
                    self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    def test_sigma_nested_attachments_and_package_remain_byte_bound(self):
        fixture = fixtures("sigma_evidence")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            capture, package = root / "saved", root / "package"
            source = fixture.bundle_fixture(capture)
            self.assertEqual(len(fixture.S.verify_capture_files(source, capture)["verified_files"]), 2)
            manifest = fixture.package_fixture(package)
            self.assertFalse(fixture.S.verify_package_files(manifest, package)["target_write_authority"])
            (package / "queries/example.sql").write_bytes(b"SELECT 2 AS value")
            with self.assertRaisesRegex(ValueError, "file_changed"):
                fixture.S.verify_package_files(manifest, package)

    def test_missing_malformed_and_existing_output_are_actionable_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source, output = root / "sensitive.json", root / "prior.json"
            args = [str(source), "--format", "looker-api", "--output", str(output)]
            output.write_bytes(b"original")
            for raw, hint in ((None, "export"), (b'{"credentials":"sensitive"}', "format"),
                              (T.encoded(fixtures("translation").looker()), "output")):
                if raw:
                    source.write_bytes(raw)
                with redirect_stderr(io.StringIO()) as errors:
                    self.assertEqual(T.main(args), 1)
                self.assertIn(hint, errors.getvalue())
                self.assertNotIn("Traceback", errors.getvalue())
                self.assertNotIn("sensitive", errors.getvalue())
                self.assertEqual(output.read_bytes(), b"original")

    def test_native_hex_yaml_requires_the_approved_parser(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"yaml": None}):
            root = Path(tmp).resolve()
            payload = partial_hex(root)
            file = payload["source"]["definition_files"][0]
            file["source_path"] = "inventory.hex.yaml"
            capture = load("hex_capture")
            payload["source"]["definition_fingerprint"] = capture.definition_fingerprint([file])
            del payload["content_hash"]
            payload["content_hash"] = capture.sha(payload)
            source, output = root / "fixture.json", root / "out.json"
            source.write_bytes(T.encoded(payload))
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(T.main([str(source), "--format", "hex-capture", "--output", str(output)]), 1)
            self.assertIn("PyYAML", errors.getvalue())
            self.assertFalse(output.exists())

    def test_unsupported_canonical_shape_is_rejected_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()) as errors:
            source, output = Path(tmp) / "bad.json", Path(tmp) / "out.json"
            source.write_bytes(b'{"kind":"canonical_dashboard","schema_version":1,"source":true}')
            self.assertEqual(T.main([str(source), "--format", "looker-canonical", "--output", str(output),
                                     "--producer-revision", T.DMA_REVISION]), 1)
            self.assertIn("format", errors.getvalue())
            self.assertFalse(output.exists())

    def test_windows_dispatch_and_live_refusal_before_auth_or_files(self):
        with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"fcntl": None}):
            for name in CAPTURES:
                with self.subTest(name=name):
                    capture = load(name + "_capture")
                    with self.assertRaisesRegex(ValueError, "saved"):
                        if name == "tableau":
                            capture.capture_rest({}, directory=None, session_token=None)
                        else:
                            capture.capture({}, None)
                    tokens = {"hex": "--token-stdin", "powerbi": "--tokens-stdin", "tableau": "--session-token-stdin"}
                    if name in tokens:
                        with patch.object(sys, "stdin", io.StringIO()), redirect_stderr(io.StringIO()) as error:
                            self.assertEqual(capture.main(["capture", "--request", "missing", "--directory",
                                                           "absent", "--allow-source-read", tokens[name]]), 1)
                        self.assertIn("saved evidence", error.getvalue())

    def test_reparse_entry_blocks_supplied_directory_traversal(self):
        files = load("powerbi_capture_files")
        native = MagicMock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(files, "windows_files", return_value=native):
            root = Path(tmp).resolve()
            (root / "junction").mkdir()
            native.pinned_directory.return_value.__enter__.return_value.path = root
            native.no_links.side_effect = [root, ValueError("unsafe reparse")]
            with self.assertRaisesRegex(ValueError, "reparse"):
                list(files.supplied_directories(root))
            native.pinned_directory.assert_called_once_with(root)

    def test_windows_attachment_limits_hashes_and_no_replacement(self):
        files, tableau, sigma = (load(name) for name in ("powerbi_capture_files", "tableau_visual", "sigma_visual"))
        windows, raw = MagicMock(), b"unmodified"
        windows.read.return_value = windows.read_path.return_value = raw
        with patch.object(sys, "platform", "win32"), patch.object(files, "windows_files", return_value=windows):
            root = Path("directory")
            with files.capture_lock(root):
                pin = files.write_once(root, "pin.json", raw)
            windows.locked.assert_called_once()
            self.assertFalse(windows.atomic_write.call_args.kwargs["replace"])
            self.assertEqual(files.read_pin(root, pin), raw)
            windows.read_path.assert_called_once_with(root / "pin.json", files.MAX_JSON)
            windows.read_path.return_value = b"changed"
            with self.assertRaisesRegex(ValueError, "bytes_changed"):
                files.read_pin(root, pin)
            with patch.object(sigma, "module", return_value=files):
                self.assertEqual(sigma._read(root, "evidence/a.csv"), raw)
                self.assertEqual(windows.read.call_args.args[1:], ("evidence/a.csv", sigma.MAX_BYTES))
            with patch.object(tableau, "capture_files_module") as boundary:
                boundary.return_value.passive_files.return_value = files
                self.assertEqual(tableau.read_confined(root, "evidence/a.csv"), raw)
                self.assertEqual(windows.read.call_args.args[1:], ("evidence/a.csv", tableau.MAX_FILE_BYTES))
            for read in (sigma._read, tableau.read_confined):
                with self.assertRaises(ValueError):
                    read(root, "../outside")


if __name__ == "__main__":
    unittest.main()
