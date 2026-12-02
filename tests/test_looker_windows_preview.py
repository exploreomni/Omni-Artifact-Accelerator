"""Looker passive workflow and Windows dispatch. Native file guarantees require NTFS."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from test_looker_capture import dashboard, SCRIPT
from test_looker_compile_plan import intake


def module(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPT.with_name(name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


class LocalLookerPreview(unittest.TestCase):
    def test_windows_import_and_live_refusal_before_credentials_or_files(self):
        with patch.object(sys, "platform", "win32"):
            capture = module("looker_capture")
            self.assertFalse(hasattr(capture, "fcntl"))
            self.assertEqual(Path(capture.WINDOWS_FILES.__file__).name, "windows_files.py")
            with patch.object(capture.F, "read_file", side_effect=AssertionError), \
                    patch.object(capture.F, "private_directory", side_effect=AssertionError), \
                    redirect_stderr(io.StringIO()) as error:
                self.assertEqual(capture.main(["capture", "--request", "missing", "--directory", "absent",
                                               "--token-stdin", "--allow-source-read"]), 1)
                self.assertIn("use_saved_looker_evidence", error.getvalue())
                with self.assertRaisesRegex(ValueError, "use_saved_looker_evidence"):
                    capture.capture({}, "absent", allow_source_read=True)

    def test_saved_pin_uses_bounded_reader_and_writes_are_private_no_replace(self):
        capture = module("looker_capture")
        files = capture.F
        windows = MagicMock()
        capture.configure_windows_files(files, windows)
        root = Path("existing")
        data = b"original"
        pin = files.write_once(root, "capture.json", data)
        windows.pinned_directory.assert_called_once_with(root, private_root=True)
        windows.atomic_write.assert_called_once_with(windows.pinned_directory.return_value.__enter__.return_value,
                                                    "capture.json", data, replace=False)
        windows.read_path.return_value = data
        self.assertEqual(files.read_pin(root, pin), data)
        windows.read_path.assert_called_once_with(root / "capture.json", files.MAX_JSON)
        windows.read_path.return_value = b"replaced"
        with self.assertRaisesRegex(ValueError, "evidence_bytes_changed"):
            files.read_pin(root, pin)

    def test_existing_download_to_plan_projection_and_idempotent_handoff(self):
        capture, planner = module("looker_capture"), module("looker_compile_plan")
        handoff, translator = module("looker_compile_handoff"), module("translate_artifact")
        visual = module("looker_visual")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            spec = intake()
            request = next(iter(planner.build_plan(spec)["requests"].values()))
            raw = capture.encoded(dashboard())
            # A previously downloaded API response. No source credential, transport or recapture.
            imported = capture.import_api(request, raw, root / "evidence" / "capture", allow_source_read=True)
            original = Path(imported["output"])
            before = original.read_bytes()
            checked = capture.check_capture(original)
            self.assertEqual(checked["producer"]["mode"], "supplied_api")
            with self.assertRaisesRegex(ValueError, "capture_runtime_changed"):
                capture.load_latest(original.parent, request)
            if sys.platform == "win32":
                self.assertEqual(checked["producer"]["windows_file_validator_sha256"],
                                 capture.F.raw_sha(Path(capture.WINDOWS_FILES.__file__).read_bytes()))
            self.assertEqual(visual.verify_capture_files(checked, original.parent)["status"], "verified_local_bytes")
            request_file = root / "reviewed-intake.json"
            request_file.write_bytes(capture.encoded(spec))
            with redirect_stdout(io.StringIO()):
                planner.main(["--request", str(request_file), "--capture", str(original),
                              "--directory", str(root / "plan")])
                result = translator.main([str(original), "--format", "looker-capture",
                                          "--output", str(root / "plan" / "inventory.json")])
            self.assertEqual(result, 0)
            plan = capture.F.decode(capture.F.read_file(root / "plan" / "plan.json"))
            packet = handoff.export(spec, root / "handoff", capture_paths=[original])
            self.assertTrue(plan["coverage"])
            self.assertEqual(packet["cases"], 0)  # A supplied dashboard alone does not prove compilation.
            self.assertEqual(handoff.export(spec, root / "handoff", capture_paths=[original]), packet)
            self.assertEqual(before, original.read_bytes())
            source_pin = original.parent / checked["source"]["dashboard_file"]["path"]
            source_pin.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "evidence_bytes_changed"):
                handoff.export(spec, root / "rejected", capture_paths=[original])
            self.assertFalse((root / "rejected").exists())



if __name__ == "__main__":
    unittest.main()
