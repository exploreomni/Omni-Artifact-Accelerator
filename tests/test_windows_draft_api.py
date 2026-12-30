"""Offline checks for the built-in, draft-only Windows HTTPS route."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


_spec = importlib.util.spec_from_file_location("draft_wire_examples",
    Path(__file__).with_name("test_windows_draft_transport.py"))
wire = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wire)
transport = wire.transport
MODELS = "/api/v1/models"
YAML = MODELS + "/workbook/yaml?mode=combined&fullyResolved=true&includeChecksums=true"
TOPIC = MODELS + "/workbook/topic/"


class DraftApiTest(unittest.TestCase):
    def setUp(self):
        directory = transport.win.files.pinned_directory
        self.example = wire.DraftTransportTest()
        self.addCleanup(self.example.doCleanups)
        self.example.setUp()
        # Let api_pin inspect package sources through the real Windows reader.
        # The CLI fixture substitutes a temporary directory for command tests only.
        self.cli_directory = transport.win.files.pinned_directory
        reader = patch.object(transport.win.files, "pinned_directory", directory)
        reader.start()
        self.addCleanup(reader.stop)
        self.api = transport.WindowsApiTransport(private_parent=wire.HERE, origin=wire.ORIGIN,
                                               credential=self.example.getter)
        self.image = self.api.qualify()
        self.assertRegex(self.image, r"^[0-9a-f]{64}$")

    def request(self, *args, **kwargs):
        binding, payload = wire.request(*args, **kwargs)
        binding["executable_sha256"] = self.image
        if binding["approval"]:
            binding["approval"]["executable_sha256"] = self.image
        return binding, payload

    def no_dispatch(self):
        self.example.connection.assert_not_called()
        self.example.getter.assert_not_called()
        self.example.run.assert_not_called()

    def test_no_command_discovery_and_no_fallback(self):
        for command in (["--version"], ["documents", wire.PATCH, "--help"],
                        ["documents", "list-drafts", "sample", *wire.FLAGS]):
            with self.assertRaises(ValueError):
                self.api.dispatch(*self.request(command))
        self.example.pin.assert_not_called()
        self.no_dispatch()
        with patch.object(transport.win.files, "pinned_directory", self.cli_directory):
            self.example.host.dispatch(*wire.request(["--version"]))
        self.assertEqual(self.example.run.call_args.kwargs["env"]["OMNI_NO_UPDATE_NOTIFIER"], "1")

    def test_private_folder_and_source_reverified_on_dispatch(self):
        with patch.object(transport, "api_pin", return_value=wire.PIN):
            with self.assertRaises(ValueError):
                self.api.dispatch(*self.request(wire.DOC))
        self.example.private.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.api.dispatch(*self.request(wire.DOC))
        self.no_dispatch()

    def test_only_bound_workbook_and_ancestry(self):
        paths = (MODELS + "?modelId=model&pageSize=2", MODELS + "?modelId=workbook&pageSize=2",
                 MODELS + "?modelId=branch&pageSize=2", YAML, TOPIC + "Weekly%20orders")
        for path in paths:
            with self.assertRaises(ValueError):
                self.api.dispatch(*self.request(path))
        self.no_dispatch()
        self.api.bind_workbook("workbook")
        for path in paths:
            binding, payload = self.request(path)
            binding["scope"]["target"]["branch_id"] = "branch"
            result = self.api.dispatch(binding, payload)
            self.assertEqual(result["binding_sha256"], transport._digest(binding))
            self.assertEqual(self.example.conn.request.call_args.args, ("GET", path))
        self.example.pin.assert_not_called()
        self.example.run.assert_not_called()

    def test_rejects_broad_model_reads_and_changed_parameters(self):
        self.api.bind_workbook("workbook")
        with self.assertRaises(ValueError):
            self.api.bind_workbook("other")
        for path in (MODELS, MODELS + "?modelId=branch&pageSize=2", MODELS + "?modelId=model&pageSize=3",
                     YAML.replace("workbook", "other"), YAML + "&branchId=other", TOPIC,
                     TOPIC + "..%2Fother", TOPIC + "%6Frders", TOPIC + "orders?branchId=other"):
            with self.assertRaises(ValueError):
                self.api.dispatch(*self.request(path))
        with self.assertRaises(ValueError):
            self.api.dispatch(*self.request(YAML, opening=True))
        self.no_dispatch()

    def test_exact_document_and_app_writes_with_readback(self):
        for route, method, body, flags in (
            (wire.DOC + "/draft", "PATCH", wire.OPEN, {"opening": True}),
            (wire.DRAFT, "PATCH", {"name": "Review"}, {}),
            (wire.DRAFT + "/app", "PUT", {"html": "<p>Demo</p>", "settings": {}}, {"app": True}),
            (wire.DRAFT + "/app", "PATCH", {"htmlEdits": [{"search": "Demo", "replace": "Review"}]}, {"app": True}),
        ):
            result = self.api.dispatch(*self.request(route, method, body, **flags))
            self.assertEqual(result["status"], 200)
            self.assertEqual(self.example.conn.request.call_args.args, (method, route))
            read = wire.DRAFT if flags.get("opening") else route
            self.api.dispatch(*self.request(read, **flags))
            self.assertEqual(self.example.conn.request.call_args.args, ("GET", read))
        self.example.pin.assert_not_called()
        self.example.run.assert_not_called()

    def test_writes_bound_to_named_target_and_approval(self):
        for route, body in ((wire.DOC, {"name": "Review"}), (wire.DRAFT, {"publish": True}),
                            (wire.DOC + "/draft/other", {"name": "Review"})):
            with self.assertRaises(ValueError):
                self.api.dispatch(*self.request(route, "PATCH", body))
        binding, payload = self.request(wire.DRAFT, "PATCH", {"name": "Review"})
        with self.assertRaises(ValueError):
            self.api.dispatch(binding, payload + b" ")
        binding["approval"] = None
        with self.assertRaises(ValueError):
            self.api.dispatch(binding, payload)
        self.no_dispatch()


if __name__ == "__main__":
    unittest.main()
