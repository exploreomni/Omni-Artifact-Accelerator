"""Compile-only acquisition through the real Looker capture entry point (synthetic source)."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

from test_looker_capture import C, F, NOW, ACCESS, Transport, query, reply, request


class CompileSource(Transport):
    def __init__(self):
        super().__init__()
        self.sql_calls = []
        self.raw = b"-- fixture\r\nSELECT 'evidence'\n"
        self.media = "text/plain; charset=utf-8"
        self.http_code = 200
        self.shared_tile = False

    def __call__(self, method, url, token, body, maximum, timeout):
        if urlsplit(url).path.endswith("/run/sql"):
            self.sql_calls.append((method, url, body))
            return self.http_code, {"content-type": self.media}, self.raw
        response = super().__call__(method, url, token, body, maximum, timeout)
        if self.shared_tile and "/dashboards/" in urlsplit(url).path:
            dashboard = F.decode(response[2])
            dashboard["dashboard_elements"][1]["result_maker"]["query_id"] = "q-look"
            return reply(dashboard)
        return response


def binding(binding_id="first", element="tile-kpi", qid="q-look", overrides=None):
    return {
        "binding_id": binding_id, "element_id": element, "source_query_id": qid,
        "expected_baseline_sha256": C.sha(query(qid)),
        "filter_overrides": overrides or {}, "context_reference": "reviewed state",
    }


def compile_request(*rows):
    return {**request(), "queries": [], "renders": [], "source_revision": "fixture-revision",
            "compilations": list(rows) or [binding()]}


class LookerCompilation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.source = CompileSource()

    def capture(self, req, name="capture", **kwargs):
        return C.capture(req, self.root / name, token=ACCESS, transport=self.source, now=NOW,
                         allow_source_read=True, allow_source_compile=True, **kwargs)

    def test_sql_only_bytes_and_effective_request_roundtrip(self):
        req = compile_request(binding(), binding("variation", overrides={"stock.site": "East"}))
        result = self.capture(req)
        self.assertEqual(result["status"], "complete", result["capture"]["gaps"])
        packet = C.check_capture(Path(result["output"]))
        first, varied = packet["compilations"]
        self.assertEqual(self.source.sql_calls[0][:2],
                         ("GET", req["source_instance"] + C.API + "/queries/q-look/run/sql?force_production=true&rebuild_pdts=false"))
        self.assertEqual(self.source.sql_calls[1][0], "POST")
        self.assertEqual({row[0] for row in self.source.calls}, {"GET"})
        self.assertFalse(any("/run/json" in row[1] or "/render_tasks" in row[1] for row in self.source.calls))
        effective = F.decode(self.source.sql_calls[1][2])
        self.assertEqual(effective["filters"], {"stock.site": "East"})
        self.assertEqual(effective["dynamic_fields"], query("q-look")["dynamic_fields"])
        self.assertNotIn("id", effective)
        self.assertEqual(effective["limit"], "500")
        self.assertEqual(varied["request"]["body"], effective)
        self.assertEqual(varied["context"]["observed_user_id"], "user1")
        self.assertEqual(varied["state_sha256"], C.sha(req["state"]))
        self.assertEqual(first["source_query_sha256"], C.sha(query("q-look")))
        self.assertEqual(F.read_pin(self.root / "capture", first["sql_file"]), self.source.raw)
        self.assertFalse(first["effective_access_verified"] or first["result_parity_verified"] or first["source_lookml"])
        tampered = deepcopy(packet)
        tampered["compilations"][0]["source_query_id"] = "elsewhere"
        with self.assertRaises(ValueError):
            C.validate_compilations(tampered)
        (self.root / "capture" / first["sql_file"]["path"]).write_bytes(b"SELECT changed")
        with self.assertRaises(ValueError):
            C.check_capture(Path(result["output"]))

    def test_duplicate_operations_are_reused_only_with_known_context(self):
        req = compile_request(binding(), binding("same"))
        req["max_requests_per_invocation"] = 10
        first = self.capture(req)
        self.assertEqual(first["status"], "partial")
        resumed = self.capture(req, resume=True)
        self.assertEqual(resumed["status"], "complete", resumed["capture"]["gaps"])
        rows = resumed["capture"]["compilations"]
        self.assertEqual(rows[0]["sql_file"], rows[1]["sql_file"])
        self.assertEqual(len(self.source.sql_calls), 1)
        req["source_revision"] = None
        req["max_requests_per_invocation"] = 40
        unpinned = self.capture(req, "unpinned")
        self.assertEqual(unpinned["status"], "complete", unpinned["capture"]["gaps"])
        self.assertEqual(len(self.source.sql_calls), 3)
        req["source_revision"] = "fixture-revision"
        req["state"]["timezone"] = None
        self.assertEqual(self.capture(req, "unknown-time")["status"], "complete")
        self.assertEqual(len(self.source.sql_calls), 5)

    def test_compile_grants_are_separate(self):
        req = compile_request()
        with self.assertRaisesRegex(ValueError, "source_compile_grant_required"):
            C.capture(req, self.root / "other", transport=self.source,
                      allow_source_read=True, allow_source_query=True)
        self.assertEqual(self.source.calls, [])
        for key in ("queries", "renders"):
            mixed = deepcopy(req)
            mixed[key] = request()[key]
            with self.assertRaisesRegex(ValueError, "compile_only_request_required"):
                self.capture(mixed)
        with self.assertRaisesRegex(ValueError, "compile_requires_live_source_capture"):
            C.import_local(req, self.root, self.root / "offline", allow_source_read=True)

    def test_shareable_context_requires_observed_principal_and_known_facts(self):
        req, baseline = compile_request(), query("q-look")
        unobserved = C.compilation_context(req, None, baseline)
        self.assertIsNone(unobserved["observed_user_id"])
        self.assertFalse(C.shareable_compilation_context(unobserved))
        context = C.compilation_context(req, "user1", baseline)
        self.assertTrue(C.shareable_compilation_context(context))
        for key in ("source_revision", "query_timezone"):
            self.assertFalse(C.shareable_compilation_context({**context, key: " Unknown "}))

    def test_mcp_checkpoint_before_next_http_intent_and_exact_resume(self):
        req = compile_request(binding(), binding("variation", overrides={"stock.site": "East"}))
        clock = [1000]
        def transport(method, url, *args):
            result = self.source(method, url, *args)
            if urlsplit(url).path.endswith("/run/sql") and method == "GET":
                clock[0] += 22
            return result
        with patch.object(C.time, "monotonic", side_effect=lambda: clock[0]):
            args = dict(token=ACCESS, transport=transport, now=NOW, allow_source_read=True,
                        allow_source_compile=True, mcp_compile_checkpoint=True)
            root = self.root / "bounded"
            first = C.capture(req, root, **args)
            self.assertEqual(first["status"], "partial")
            state = C.check_capture(Path(first["output"]))
            self.assertIn("mcp_compile_time_checkpoint", state["gaps"])
            pending = state["compile_checkpoint"]["next_operation"]
            self.assertNotIn(pending, [o["key"] for o in state["operations"]])
            self.assertEqual(len(state["compilations"]), 1)
            self.assertEqual(len(self.source.sql_calls), 1)
            final = C.capture(req, root, resume=True, **args)
            self.assertEqual(final["status"], "complete", final["capture"]["gaps"])
            self.assertNotIn("compile_checkpoint", final["capture"])
            self.assertEqual([r[0] for r in self.source.sql_calls], ["GET", "POST"])

    def test_checkpoint_is_opt_in_and_uncertain_compile_stays_blocked(self):
        req = compile_request(binding("changed", overrides={"stock.site": "East"}))
        def uncertain(method, url, *args):
            if method == "POST":
                raise TimeoutError("synthetic ambiguous submission")
            return self.source(method, url, *args)
        with self.assertRaisesRegex(ValueError, "mcp_checkpoint_only_for_compile"):
            C.capture(request(), self.root / "legacy", allow_source_read=True, mcp_compile_checkpoint=True)
        args = dict(token=ACCESS, transport=uncertain, now=NOW, allow_source_read=True,
                    allow_source_compile=True, mcp_compile_checkpoint=True)
        first = C.capture(req, self.root / "uncertain", **args)
        self.assertEqual(first["status"], "blocked")
        self.assertEqual(first["capture"]["operations"][-1]["status"], "ambiguous")
        second = C.capture(req, self.root / "uncertain", resume=True, **args)
        self.assertEqual(first["output"], second["output"])

    def test_slow_identity_read_reports_repeated_checkpoint_without_losing_work(self):
        clock, delay = [0], [23]
        def transport(method, url, *args):
            result = self.source(method, url, *args)
            if urlsplit(url).path.endswith("/user"):
                clock[0] += delay[0]
            return result
        with patch.object(C.time, "monotonic", side_effect=lambda: clock[0]):
            args = dict(token=ACCESS, transport=transport, now=NOW, allow_source_read=True,
                        allow_source_compile=True, mcp_compile_checkpoint=True)
            req, root = compile_request(), self.root / "delayed"
            first = C.capture(req, root, **args)
            self.assertEqual(first["status"], "partial")
            repeated = C.capture(req, root, resume=True, **args)
            self.assertEqual(repeated["status"], "partial")
            self.assertTrue(repeated["capture"]["compile_checkpoint"]["progress_stalled"])
            self.assertEqual(self.source.sql_calls, [])
            delay[0] = 0
            self.assertEqual(C.capture(req, root, resume=True, **args)["status"], "complete")

    def test_two_tiles_can_reference_one_compilation_and_denial_never_runs_query(self):
        self.source.shared_tile = True
        req = compile_request(binding(), binding("repeated", element="tile-trend"))
        result = self.capture(req)
        self.assertEqual(result["status"], "complete")
        rows = C.check_capture(Path(result["output"]))["compilations"]
        self.assertEqual([r["element_id"] for r in rows], ["tile-kpi", "tile-trend"])
        self.assertEqual(rows[0]["sql_file"], rows[1]["sql_file"])
        self.assertEqual(len(self.source.sql_calls), 1)
        self.source.http_code = 403
        denied = self.capture(req, "denied")
        self.assertEqual(denied["status"], "blocked")
        self.assertEqual(len(self.source.sql_calls), 2)
        self.assertFalse(denied["capture"].get("compilations"))
        failure = denied["capture"]["operations"][-1]
        self.assertEqual(failure["http_status"], 403)
        self.assertTrue(failure["path"].startswith(C.API + "/queries/q-look/run/sql?"))
        self.assertTrue(all(method == "GET" and url.startswith(req["source_instance"] + C.API + "/")
                            for method, url, _, _ in self.source.calls))

    def test_wrong_tile_stale_baseline_and_merge_all_fail_before_compile(self):
        stale = binding()
        stale["expected_baseline_sha256"] = "0" * 64
        for i, row in enumerate([stale, binding(qid="q-trend"), binding(element="tile-merged", qid="q-merge")]):
            with self.subTest(row=row):
                result = self.capture(compile_request(row), f"invalid{i}")
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(self.source.sql_calls, [])

    def test_bad_media_error_payload_and_secrets_are_not_sql_evidence(self):
        for i, (media, body) in enumerate([
            ("text/html", b"SELECT 1"), ("application/json", b'{"error":"denied"}'),
            ("text/plain", b"Forbidden"), ("text/plain", b"-- response only"),
            ("text/plain", b"SELECT 'password=confidential'"), ("text/plain", b"\x00SELECT 1"),
        ]):
            self.source.raw, self.source.media = body, media
            result = self.capture(compile_request(), f"rejected{i}")
            self.assertEqual(result["status"], "blocked")
            self.assertFalse(result["capture"].get("compilations"))

    def test_source_drift_blocks_use_and_unsupported_inline_fields_fail(self):
        self.source.drift = True
        result = self.capture(compile_request())
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(len(self.source.sql_calls), 1)
        for field in ("filter_config", "new_behavior"):
            baseline = {**query("q-look"), field: {"unknown": True}}
            row = {**binding(overrides={"stock.site": "East"}), "expected_baseline_sha256": C.sha(baseline)}
            with self.assertRaises(ValueError):
                C.compilation_spec(row, baseline)
