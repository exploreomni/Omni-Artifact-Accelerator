"""The offline planner's inputs, request generation, and evidence reuse through public entry points."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

from test_looker_capture import C, DID, F, NOW, ROOT, ACCESS, Transport, dashboard, query, reply

SCRIPT = ROOT / "skills/omni-artifact-translator/scripts/looker_compile_plan.py"
spec = importlib.util.spec_from_file_location("test_looker_planner_module", SCRIPT)
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)


def intake():
    return {"schema_version": P.INTAKE, "dashboards": [{"id": DID, "cases": [
        {"state_id": "alternate", "controls": {"Site": "East"}}]}], "context": {
        "source_instance": "https://looker.example.invalid", "expected_user_id": "user1", "principal_ref": "test-user",
        "authorization_ref": "fixture", "source_revision": "test-revision", "timezone": "UTC", "locale": "en-US",
        "data_time_policy": "fixed fixture", "evidence_mode": "synthetic_fixture"}}


class Source(Transport):
    def __call__(self, method, url, token, body, maximum, timeout):
        if urlsplit(url).path.endswith("/run/sql"):
            return 200, {"content-type": "text/plain"}, b"SELECT 1 /* synthetic SQL */"
        response = super().__call__(method, url, token, body, maximum, timeout)
        if "/dashboards/" in url:
            dash = F.decode(response[2])
            duplicate = deepcopy(dash["dashboard_elements"][1])
            duplicate["id"] = "tile-shared"
            dash["dashboard_elements"].append(duplicate)
            dash["dashboard_elements"][0]["listen"] = {}
            return reply(dash)
        return response


class CompilePlanning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.spec = intake()
        self.number = 0
        self.source = Source()

    def execute(self, req):
        self.number += 1
        res = C.capture(req, self.root / str(self.number), token=ACCESS, transport=self.source, now=NOW,
                        allow_source_read=True, allow_source_compile=bool(req.get("compilations")))
        self.assertEqual(res["status"], "complete", res["capture"]["gaps"])
        return res["output"]

    def inventory(self):
        p = P.build_plan(self.spec)
        return self.execute(next(iter(p["requests"].values())))

    @staticmethod
    def row(plan, tile, state="default"):
        rows = plan["report"]["coverage"]
        return next(r for r in rows if r["element_id"] == tile and r["state_id"] == state)

    def archive(self):
        arc = self.root / "archive"
        dest = arc / "content/dashboards/demo/sql/trend.sql"
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b"SELECT 1 /* synthetic SQL */")
        manifest = {"schema_version": "1.2", "archive": {"source_type": "looker", "source_instance": self.spec["context"]["source_instance"]},
                    "items": [{"id": DID, "type": "dashboard", "tiles": [{"id": "tile-trend", "query_id": "q-trend",
                    "kind": "query", "sql": dest.relative_to(arc).as_posix()}]}]}
        (arc / "manifest.json").write_bytes(F.encoded(manifest))
        return arc, dest

    def test_plan_runs_only_bound_states_and_reuses_real_checked_receipts(self):
        self.spec["dashboards"][0]["definition_gaps"] = [{"element_id": "tile-trend", "state_id": "default",
            "kind": "materialized_table_only", "required_source": "inventory derived view", "reference": "review-1"}]
        files = [self.inventory()]
        p = P.build_plan(self.spec, capture_paths=files)
        self.assertEqual(self.row(p, "tile-trend")["filter_overrides"], {})
        self.assertEqual(self.row(p, "tile-trend", "alternate")["filter_overrides"], {"stock.site": "East"})
        self.assertEqual(self.row(p, "tile-kpi", "alternate")["status"], "outside_scope")
        self.assertEqual(self.row(p, "tile-note")["status"], "outside_scope")
        self.assertIn("merge", self.row(p, "tile-merged")["reason"])
        self.assertEqual(self.row(p, "tile-table")["reason"], "verify_tile_filter_listeners")
        self.assertEqual(p["report"]["counts"]["planned_duplicate_calls_avoided"], 2)
        files.extend(self.execute(req) for req in p["requests"].values())
        observed = P.build_plan(self.spec, capture_paths=files)
        self.assertFalse(observed["requests"])
        row = self.row(observed, "tile-trend", "alternate")
        self.assertEqual((row["status"], row["source_query_id"], row["model"], row["explore"]), ("observed", "q-trend", "inventory", "stock"))
        self.assertTrue(row["evidence"]["capture_hash"])
        self.assertFalse(observed["report"]["result_parity_verified"])
        self.assertEqual(self.row(observed, "tile-trend")["definition_gaps"][0]["kind"], "materialized_table_only")

    def test_unknown_context_can_acknowledge_direct_observation_without_recompile(self):
        self.spec["context"].update(source_revision=None, expected_user_id=None)
        self.spec["dashboards"][0].update(element_ids=["tile-trend", "tile-shared"], cases=[])
        files = [self.inventory()]
        p = P.build_plan(self.spec, capture_paths=files)
        self.assertEqual(p["report"]["counts"]["planned_duplicate_calls_avoided"], 0)
        files.extend(self.execute(req) for req in p["requests"].values())
        after = P.build_plan(self.spec, capture_paths=files)
        self.assertFalse(after["requests"])
        self.assertIn("source_revision", after["report"]["context_gaps"])
        for row in after["report"]["coverage"]:
            self.assertEqual(row["element_id"], row["evidence"]["element_id"])

    def test_archived_sql_is_reference_until_digests_and_context_match(self):
        self.spec["dashboards"][0].update(element_ids=["tile-trend"], cases=[])
        arc, sql = self.archive()
        files = [self.inventory()]
        baseline = P.build_plan(self.spec, archive=arc, capture_paths=files)
        row = self.row(baseline, "tile-trend")
        self.assertEqual(row["status"], "unresolved")
        receipt = {k: row[k] for k in ("dashboard_id", "element_id", "state_id", "source_query_id", "source_query_sha256", "query_fingerprint")}
        receipt.update(evidence_mode=self.spec["context"]["evidence_mode"], sql_path=sql.relative_to(arc).as_posix(), sql_sha256=row["archive_sql"]["sha256"],
                       context=P.effective_context(self.spec["context"], row["requested_state"], query("q-trend")), receipt_reference="independently recorded SQL request")
        file = self.root / "receipts.json"
        def write():
            file.write_bytes(F.encoded({"schema_version": P.RECEIPTS, "archive_manifest_sha256": baseline["report"]["archive_manifest_sha256"], "rows": [receipt]}))
        write()
        verified = P.build_plan(self.spec, archive=arc, archive_receipts=file, capture_paths=files)
        self.assertFalse(verified["requests"])
        self.assertEqual(self.row(verified, "tile-trend")["evidence"]["receipt_sha256"], F.raw_sha(file.read_bytes()))
        receipt["evidence_mode"] = "manual_transfer"
        write()
        self.assertTrue(P.build_plan(self.spec, archive=arc, archive_receipts=file, capture_paths=files)["requests"])
        receipt["evidence_mode"] = self.spec["context"]["evidence_mode"]
        receipt["context"]["observed_user_id"] = "other"
        write()
        self.assertTrue(P.build_plan(self.spec, archive=arc, archive_receipts=file, capture_paths=files)["requests"])

    def test_local_api_wrapper_supports_known_inputs_without_metadata_call(self):
        req = next(iter(P.build_plan(self.spec)["requests"].values()))
        wrapped = {"kind": "looker_dashboard_export", "schema_version": 1, "api_version": "4.0", "dashboard": dashboard(),
                   "queries": [query("q-trend")]}
        cap = C.import_api(req, F.encoded(wrapped), self.root / "offline", allow_source_read=True)
        self.spec["dashboards"][0]["element_ids"] = ["tile-trend"]
        p = P.build_plan(self.spec, capture_paths=[cap["output"]])
        self.assertTrue(all(r.get("compilations") for r in p["requests"].values()))
        self.assertEqual(len(p["requests"]), 2)

    def test_local_partial_inventory_requests_named_missing_dependency(self):
        req = next(iter(P.build_plan(self.spec)["requests"].values()))
        wrapper = {"kind": "looker_dashboard_export", "schema_version": 1, "api_version": "4.0",
                   "dashboard": dashboard(), "queries": [query("q-table")]}
        cap = C.import_api(req, F.encoded(wrapper), self.root / "offline-deps", allow_source_read=True)
        self.spec["dashboards"][0].update(element_ids=["tile-trend", "tile-kpi"], cases=[])
        p = P.build_plan(self.spec, capture_paths=[cap["output"]])
        self.assertEqual(len(p["requests"]), 1)
        for tile, reason in (("tile-trend", "retrieve_saved_query_by_id"), ("tile-kpi", "retrieve_saved_look_by_id")):
            row = self.row(p, tile)
            self.assertEqual(row["reason"], reason)
            self.assertIn(row["request_file"], p["requests"])

    def test_matching_interrupted_capture_is_resumed_from_retained_checkpoint(self):
        self.spec["dashboards"][0].update(element_ids=["tile-trend"], cases=[])
        inventory = self.inventory()
        planned = P.build_plan(self.spec, capture_paths=[inventory])
        req = next(iter(planned["requests"].values()))
        def transport(method, url, *args):
            if urlsplit(url).path.endswith("/run/sql"):
                return 429, {"retry-after": "60"}, b""
            return self.source(method, url, *args)
        cap = C.capture(req, self.root / "throttled", token=ACCESS, transport=transport, now=NOW,
                        allow_source_read=True, allow_source_compile=True)
        self.assertEqual(cap["status"], "partial")
        after = P.build_plan(self.spec, capture_paths=[inventory, cap["output"]])
        self.assertFalse(after["requests"])
        row = self.row(after, "tile-trend")
        self.assertEqual(row["reason"], "resume_partial_capture")
        self.assertEqual(row["retained_checkpoints"][0]["capture_hash"], cap["capture"]["content_hash"])

    def test_discover_and_opt_into_bounded_single_control_cases(self):
        req = next(iter(P.build_plan(self.spec)["requests"].values()))
        native = dashboard()
        native["dashboard_filters"][0]["ui_config"] = {"options": ["West", "East", "North", "North", "South"]}
        wrapper = {"kind": "looker_dashboard_export", "schema_version": 1, "api_version": "4.0",
                   "dashboard": native, "queries": [query("q-trend")]}
        cap = C.import_api(req, F.encoded(wrapper), self.root / "offline-options", allow_source_read=True)
        scope = self.spec["dashboards"][0]
        scope["element_ids"] = ["tile-trend"]
        def build():
            return P.build_plan(self.spec, capture_paths=[cap["output"]])
        before = build()
        self.assertEqual(len(before["requests"]), 2)
        self.assertEqual([r["selection"] for r in before["report"]["control_options"]],
                         ["default", "reviewed_case", "unselected", "unselected"])
        scope["auto_control_limit"] = 1
        after = build()
        self.assertEqual(len(after["requests"]), 3)
        self.assertEqual([r["selection"] for r in after["report"]["control_options"]],
                         ["default", "reviewed_case", "from_control_options", "unselected"])

    def test_invalid_archive_sql_conflict_and_gap_identity(self):
        self.spec["dashboards"][0].update(element_ids=["tile-trend"], cases=[])
        files = [self.inventory()]
        arc, sql = self.archive()
        query_def = query("q-trend")
        def pin(raw):
            sql.write_bytes(raw)
            initial = P.build_plan(self.spec, archive=arc, capture_paths=files)
            row = self.row(initial, "tile-trend")
            receipt = {k: row[k] for k in ("dashboard_id", "element_id", "state_id", "source_query_id",
                                           "source_query_sha256", "query_fingerprint")}
            receipt.update(evidence_mode=self.spec["context"]["evidence_mode"], sql_path=sql.relative_to(arc).as_posix(), sql_sha256=F.raw_sha(raw),
                           context=P.effective_context(self.spec["context"], row["requested_state"], query_def),
                           receipt_reference="fixture receipt")
            path = self.root / "receipt.json"
            path.write_bytes(F.encoded({"schema_version": P.RECEIPTS, "archive_manifest_sha256": initial["report"]["archive_manifest_sha256"],
                                        "rows": [receipt]}))
            return P.build_plan(self.spec, archive=arc, archive_receipts=path, capture_paths=files)
        invalid = pin(b"Error 400")
        self.assertEqual(self.row(invalid, "tile-trend")["archive_sql"]["issue"], "sql_text_required")
        self.assertTrue(invalid["requests"])
        files.extend(self.execute(req) for req in invalid["requests"].values())
        conflict = pin(b"SELECT 7")
        self.assertFalse(conflict["requests"])
        self.assertEqual(self.row(conflict, "tile-trend")["reason"], "conflicting_sql_observations_review_context")
        self.spec["dashboards"][0]["definition_gaps"] = [{"element_id": "typo", "state_id": "default",
            "kind": "unseen_branch", "required_source": "view", "reference": "review"}]
        with self.assertRaisesRegex(ValueError, "definition_gap_outside_scope"):
            P.build_plan(self.spec, capture_paths=files)
        del self.spec["dashboards"][0]["element_ids"]
        with self.assertRaisesRegex(ValueError, "definition_gap_tile_not_in_inventory"):
            P.build_plan(self.spec, capture_paths=files)

    def test_archive_selection_and_path_boundaries_and_offline_cli(self):
        self.spec["dashboards"][0].update(element_ids=["tile-trend"], cases=[])
        arc, _ = self.archive()
        m = arc / "manifest.json"
        value = F.decode(m.read_bytes())
        tiles = value["items"][0]["tiles"]
        tiles.append({"id": "unselected", "sql": "../../trap.sql"})
        m.write_bytes(F.encoded(value))
        p = P.build_plan(self.spec, archive=arc)
        self.assertEqual(self.row(p, "tile-trend")["status"], "unresolved")
        f = self.root / "intake.json"
        f.write_bytes(F.encoded(self.spec))
        cmd = [sys.executable, "-I", "-S", "-B", str(SCRIPT), "--request", str(f), "--archive", str(arc), "--directory", str(self.root / "private")]
        out = subprocess.run(cmd, capture_output=True, check=True, text=True)
        self.assertTrue(Path(json.loads(out.stdout)["output"]).is_file())
        tiles[0]["sql"] = "../../escape.sql"
        m.write_bytes(F.encoded(value))
        with self.assertRaisesRegex(ValueError, "path_rejected"):
            P.build_plan(self.spec, archive=arc)


if __name__ == "__main__":
    unittest.main()
