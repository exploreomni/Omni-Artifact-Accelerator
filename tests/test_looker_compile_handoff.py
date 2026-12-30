"""Exercise the migration route from metadata to exported, state-specific evidence."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit

from test_looker_capture import C, DID, F, NOW, SCRIPT, ACCESS, reply, request
from test_looker_compilation import CompileSource


def load(script):
    spec = importlib.util.spec_from_file_location(script, SCRIPT.with_name(script + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


plan = load("looker_compile_plan")
handoff = load("looker_compile_handoff")


class SyntheticSource(CompileSource):
    def __call__(self, method, url, token, body, maximum, timeout):
        if urlsplit(url).path.endswith("/run/sql"):
            self.raw = (b"SELECT 'East' AS site\n" if body else b"SELECT 'West' AS site\n")
        response = super().__call__(method, url, token, body, maximum, timeout)
        if "/dashboards/" in urlsplit(url).path:
            dashboard = F.decode(response[2])
            tile = dict(dashboard["dashboard_elements"][1], id="second-trend")
            dashboard["dashboard_elements"].append(tile)
            return reply(dashboard)
        return response


def compile_fixture(root):
    ctx = {k: request()[k] for k in ("source_instance", "expected_user_id", "principal_ref",
                                      "authorization_ref", "evidence_mode")}
    ctx.update(timezone="UTC", locale="en-US", source_revision="fixture-revision", data_time_policy="fixed fixture")
    scope = {"id": DID, "element_ids": ["tile-trend", "tile-merged", "tile-note"],
             "cases": [{"state_id": "east", "controls": {"Site": "East"}, "element_ids": ["tile-trend"]}]}
    intake = {"schema_version": plan.INTAKE, "context": ctx, "dashboards": [scope]}
    paths = []
    source = SyntheticSource()
    for phase in ("metadata", "compile"):
        batch = plan.build_plan(intake, capture_paths=paths)["requests"]
        if not batch:
            raise AssertionError("Missing " + phase + " request")
        for req in batch.values():
            result = C.capture(req, root / req["capture_id"], token=ACCESS, transport=source, now=NOW,
                               allow_source_read=True, allow_source_compile=(phase == "compile"))
            if result["status"] != "complete":
                raise AssertionError(result["capture"]["gaps"])
            paths.append(Path(result["output"]))
    return intake, paths, source


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.intake, self.paths, self.source = compile_fixture(self.root)

    def test_end_to_end_with_reviews_and_deduped_origin(self):
        # Adding an equivalent tile after capture should reuse the observed operation and preserve its origin.
        self.intake["dashboards"][0]["element_ids"].append("second-trend")
        summary = handoff.export(self.intake, self.root / "packet", capture_paths=self.paths)
        packet = json.loads(Path(summary["packet"]).read_bytes())
        self.assertEqual(3, len(packet["cases"]))
        self.assertEqual({"observed", "unresolved", "outside_scope"}, {r["status"] for r in packet["coverage"]})
        cases = {(r["element_id"], r["state_id"]): r for r in packet["cases"]}
        west = cases["tile-trend", "default"]
        other = cases["second-trend", "default"]
        self.assertEqual(other["origin"]["observed_element_id"], "tile-trend")
        self.assertEqual(west["sql_file"], other["sql_file"])
        self.assertNotEqual(west["case_id"], other["case_id"])
        self.assertEqual({"GET", "POST"}, {r[0] for r in self.source.sql_calls})
        self.assertEqual(len(self.source.sql_calls), 2)
        self.assertEqual(cases["tile-trend", "east"]["context"]["requested_state"]["filters"], {"Site": "East"})
        self.assertEqual(west["context"]["evidence_mode"], "synthetic_fixture")
        self.assertEqual(west["model"], "inventory")
        self.assertEqual(summary, handoff.export(self.intake, self.root / "packet", capture_paths=self.paths))
        notes = {west["case_id"]: [{"kind": "parameter_effect", "description": "Default state selects West."}]}
        reviewed = handoff.export(self.intake, self.root / "reviewed", capture_paths=self.paths, observations=notes)
        self.assertNotEqual(summary["sha256"], reviewed["sha256"])
        with self.assertRaisesRegex(ValueError, "unknown_or_changed_case"):
            handoff.export(self.intake, self.root / "invalid", capture_paths=self.paths, observations={"stale": []})
        with self.assertRaisesRegex(ValueError, "handoff_output_conflict"):
            handoff.export(self.intake, self.root / "packet", capture_paths=self.paths, observations=notes)
        self.assertEqual(packet, json.loads(Path(summary["packet"]).read_bytes()))
        selected = next(p for p in self.paths if C.check_capture(p).get("compilations"))
        first = C.check_capture(selected)["compilations"][0]
        (selected.parent / first["sql_file"]["path"]).write_bytes(b"SELECT 'changed'")
        with self.assertRaises(ValueError):
            handoff.export(self.intake, self.root / "invalid", capture_paths=self.paths)

    def test_archive_receipt_retains_original_evidence_mode(self):
        # Only supply the earlier metadata capture. The independently reviewed archive receipt binds the SQL.
        raw = b"SELECT 'West' AS site\n"
        archive = self.root / "archive"
        (archive / "content").mkdir(parents=True)
        (archive / "content/default.sql").write_bytes(raw)
        manifest = {"schema_version": "1.2", "archive": {"source_type": "looker"},
                    "items": [{"type": "dashboard", "id": DID, "tiles": [
                        {"id": "tile-trend", "kind": "vis", "query_id": "q-trend", "sql": "content/default.sql"}]}]}
        manifest_bytes = F.encoded(manifest)
        (archive / "manifest.json").write_bytes(manifest_bytes)
        cap = next(C.check_capture(p) for p in self.paths if C.check_capture(p)["request"]["state"]["state_id"] == "default")
        item = cap["compilations"][0]
        receipt = {k: item[k] for k in ("source_query_id", "source_query_sha256", "query_fingerprint", "context")}
        receipt.update(dashboard_id=DID, element_id="tile-trend", state_id="default", sql_path="content/default.sql",
                       sql_sha256=F.raw_sha(raw), receipt_reference="fixture acceptance record", evidence_mode="synthetic_fixture")
        receipts = self.root / "receipts.json"
        receipts.write_bytes(F.encoded({"schema_version": plan.RECEIPTS, "archive_manifest_sha256": F.raw_sha(manifest_bytes),
                                        "rows": [receipt]}))
        result = handoff.export(self.intake, self.root / "from-archive", archive=archive,
                                capture_paths=self.paths[:1], archive_receipts=receipts)
        packet = json.loads(Path(result["packet"]).read_bytes())
        self.assertEqual(len(packet["cases"]), 1)
        case = packet["cases"][0]
        self.assertEqual((case["origin"]["kind"], case["context"]["evidence_mode"]),
                         ("reviewed_archive_sql", "synthetic_fixture"))
        self.assertEqual((case["model"], case["explore"]), ("inventory", "stock"))
        self.assertEqual(case["sql_file"]["sha256"], F.raw_sha(raw))


if __name__ == "__main__":
    unittest.main()
