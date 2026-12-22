"""Custom visual gates on the real dashboard review path and dependency-free SVG/date regressions."""
import copy
import importlib.util
import json
from pathlib import Path
from runpy import run_path
import sys
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree


read_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['read_utf8']

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


existing = module("chart_review_fixture", Path(__file__).with_name("test_dashboard_render.py"))
R = existing.R
HERE = R.HERE
RUN_NODE = None  # Set only by validate_source with an explicit runtime selection.


class CustomReview(unittest.TestCase):
    def setUp(self):
        self.base = existing.RenderReview("test_two_widths_and_exact_saved_query_and_html")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.root, self.spec = self.base.root, self.base.spec
        state = self.base.readback
        tile = state["state"]["queryPresentations"]["data"]["1"]
        tile["query"] = {**tile["query"],"fields":["day","n"]}
        tile["visConfig"] = {"visConfig":{"visType":"omni-custom-vis","config":{"module":"original-fixture"}}}
        self.spec["readback"] = self.base.pin("chart-state",state)
        self.chart = R.CUSTOM.binding(tile,"1",R.chart_api())
        self.fixture = {"schema_version":"chart-probe.v1","query_sha256":self.chart["query_sha256"],
                        "field_metadata_ref":"typed local fixture", "runtime_profile_sha256":"c"*64,
                        "field_types":{"day":"DATE","n":"number"},"probe":{"axis_field":"day","value_field":"n"},
                        "rows":[{"day":"2026-08-12","n":11},{"day":"2026-08-14","n":7340},
                                {"day":"2026-08-16","n":12}],
                        "expected_labels":[{"axis":"8/12/2026","value":"11"},{"axis":"8/14/2026","value":"7,340"},
                                           {"axis":"8/16/2026","value":"12"}]}
        self.fixture["field_metadata"] = self.base.pin("chart-field-metadata",{
            "schema_version":"chart-field-metadata.v1","query_sha256":self.chart["query_sha256"],
            "fields":self.fixture["field_types"],"model_ref":"fixture model r1"})
        self.tile = tile
        self.fixture["query_result_evidence"] = self.base.pin("saved-rows",self.fixture["rows"])
        self.audit = R.audit_saved_queries(self.root,self.spec,self.base.runner)
        self.audit["queries"][0]["result_sha256"] = self.fixture["query_result_evidence"]["sha256"]
        self.spec["saved_audit"] = self.base.pin("chart-audit",self.audit)
        self.input = {"fixture":self.base.pin("probe",self.fixture)}
        self.spec["custom_chart_checks"] = {"1":self.input}

    def result(self):
        blockers = []
        rows = R.CUSTOM.checked(R.Evidence(self.root),self.spec,self.base.scope,{"1":self.tile},{"1"},R.chart_api(),blockers)
        return rows[0],blockers

    def observations(self):
        cases = R.custom_chart_requests(self.root,self.spec,"1")["jobs"]
        self.assertEqual(len(cases),3)
        self.assertEqual({case["input_shape"] for case in cases},{"iso-day"})
        self.assertIn("America/Chicago",{case["zone"] for case in cases})
        self.assertEqual(set(cases[0]["sample_indices"]),{0,1,2})
        rows = [{"schema_version":"chart-render-observation.v1","request":case,"drawn_renderer":"omni-custom-vis",
                 "observed_zone":case["zone"],"runtime":{"engine":"isolated-dom","version":"fixture-1",
                 "profile_sha256":"c"*64},"fallback":False,"marks":[
                 {"row_index":i,"coordinate":i,"axis_coordinate":i,"tooltip":value,"tick":value["axis"]}
                 for i,value in enumerate(self.fixture["expected_labels"])]} for case in cases]
        self.input["offline"] = [self.base.pin("obs-chart-"+str(i),r) for i,r in enumerate(rows)]
        return rows

    def test_query_success_and_table_fallback_do_not_pass(self):
        self.assertIn("custom_chart_render_unobserved:1",self.result()[1])
        rows = self.observations()
        self.assertEqual(self.result(),({**self.chart,"offline":"verified","post_publish_hover":"unobserved"},
                                       ["custom_chart_hover_unobserved:1"]))
        rows[0]["drawn_renderer"] = "table"
        self.input["offline"][0] = self.base.pin("table",rows[0])
        self.assertIn("custom_chart_render_failed:1",self.result()[1])
        self.input["offline"] = self.input["offline"][1:]
        self.assertIn("custom_chart_render_unobserved:1",self.result()[1])
        self.input["offline"].append(self.input["offline"][0])
        with self.assertRaisesRegex(ValueError,"duplicate_stale"):
            self.result()

    def test_diagnostics_hold_saved_rows_unclassified_inputs_and_external_resources_before_host(self):
        host = Mock()
        def held(reason):
            self.input["fixture"] = self.base.pin("diagnostic", self.fixture)
            result = R.collect_custom_chart(self.root, self.spec, "1", host)
            self.assertEqual(result, {"status":"held", "reason":reason, "observations":[]})
            self.assertFalse(host.mock_calls)

        self.fixture["data_origin"] = "synthetic"
        held("synthetic_probe_required")  # A label cannot make saved evidence synthetic.
        del self.fixture["query_result_evidence"], self.fixture["data_origin"]
        held("synthetic_probe_required")
        self.fixture["data_origin"] = "synthetic"
        self.fixture["rows"][0]["extra"] = "unexpected"
        held("synthetic_probe_required")
        del self.fixture["rows"][0]["extra"]
        for renderer, config in (
            ("vegalite", {"spec": json.dumps({"layer":[{"data":{"url":"relative.csv"}}]})}),
            ("vegalite", {"spec":{"transform":[{"from":{"data":{"url":{"signal":"link"}}}}]}}),
            ("vegalite", {"spec":{"hconcat":[{"encoding":{"href":{"field":"next"}}}]}}),
            ("vegalite", {"spec":{"mark":{"type":"image"}}}),
            ("vegalite", {"spec":{"layer":[{"data":{"values":[{"n":42}]}}]}}),
            ("vegalite", {"spec":{"datasets":{"other":[{"n":42}]}}}),
            ("omni-custom-vis", {"module":"export default () => fetch('/data')"}),
            ("omni-custom-vis", {"module":"import remote from 'https://example.invalid/chart.js'"}),
            # URL strings only. The host must never receive a request for these probes.
            ("vegalite", {"spec":{"data":{"url":"https://cdn.jsdelivr.net/npm/vega@5/package.json"}}}),
            ("omni-custom-vis", {"module":"import 'https://cdn.jsdelivr.net/npm/vega@5'"}),
            ("omni-custom-vis", {"module":"import 'https://cdn.jsdelivr.net/npm/vega-lite@5'"}),
            ("omni-custom-vis", {"module":"import 'https://cdn.jsdelivr.net/npm/vega@5.33.1'"}),
        ):
            with self.subTest(config=config):
                self.tile["visConfig"]["visConfig"] = {"visType":renderer, "config":config}
                self.spec["readback"] = self.base.pin("chart-state", self.base.readback)
                held("external_chart_resources_disabled")
        self.assertFalse(R.CUSTOM.external_resource({"spec":json.dumps({
            "$schema":"https://vega.github.io/schema/vega-lite/v5.json",
            "layer":[{"data":{"name":"probe"}}, {"data":{"values":[{}]}}]})}))

    def test_diagnostic_approval_cannot_substitute_for_exact_dependency_pins(self):
        def check(profile):
            request = {"renderer":"vegalite", "runtime_profile_sha256":R.digest(profile)}
            return R.CUSTOM.pinned_runtime(profile, request, R.digest)
        pin = {"version":"1.2.3", "sha256":"a"*64}
        profile = {"vega":pin, "vega-lite":pin}
        self.assertTrue(check(profile))
        self.assertFalse(check({"vega":pin}))
        for version in ("5", "5.33", "latest", "^5.33.1", "~5.23.0", "*"):
            with self.subTest(version=version):
                self.assertFalse(check({**profile, "vega":dict(pin, version=version)}))
        for transitive in ({"version":"1.2.3"}, dict(pin, sha256="invalid"), {"approved":True}):
            self.assertFalse(check({**profile, "vega-functions":transitive}))

    def test_diagnostic_requires_fresh_host_capability_and_sends_minimal_synthetic_probe(self):
        del self.fixture["query_result_evidence"]
        profile = {"browser": {"version": "1.2.3.4", "sha256": "a"*64}}
        self.fixture["runtime_profile_sha256"] = R.digest(profile)
        self.fixture["data_origin"] = "synthetic"
        self.input["fixture"] = self.base.pin("diagnostic", self.fixture)
        def collect(host):
            return R.collect_custom_chart(self.root, self.spec, "1", host)
        legacy = Mock(spec=["authorize", "render_chart"])
        legacy.authorize.return_value = True
        self.assertEqual(collect(legacy)["status"], "held")
        legacy.render_chart.assert_not_called()
        host = Mock()
        for invalid in (None, True, {"approved":True}):
            host.acquire_offline_chart.return_value = invalid
            self.assertEqual(collect(host)["status"], "held")

        workers = []
        def acquire(scope):
            self.assertEqual((scope["network"], scope["isolation"], scope["data_origin"]),
                             ("denied", "local-credential-free", "synthetic"))
            self.assertNotIn("rows", scope["request"])
            def render(request, config, payload):
                self.assertEqual(scope["request"], request)
                self.assertEqual(request["config_sha256"], R.digest(config))
                self.assertEqual(request["runtime_profile_sha256"], R.digest(profile))
                self.assertEqual(scope["payload_sha256"], R.digest(payload))
                self.assertEqual(set(payload), {"rows", "probe", "field_types", "data_origin"})
                self.assertEqual(payload["rows"], self.fixture["rows"])
                return {"request":request, "runtime":{"engine":"isolated-dom", "version":"1.2.3.4",
                                                     "profile_sha256":R.digest(profile)}}
            worker = Mock(side_effect=render, binding_sha256=R.digest(scope), runtime_profile=profile)
            workers.append(worker)
            return worker

        for bad in (None, {**profile, "vega":{"version":"5.33.1", "sha256":"b"*64}}):
            invalid = Mock(runtime_profile=bad)
            def issue(scope):
                invalid.binding_sha256 = R.digest(scope)
                return invalid
            host.acquire_offline_chart.side_effect = issue
            self.assertEqual(collect(host)["status"], "held")
            invalid.assert_not_called()
        host.acquire_offline_chart.side_effect = acquire
        self.assertEqual(collect(host)["status"], "collected")
        self.assertEqual(len(workers), 3)
        host.acquire_offline_chart.side_effect = None
        host.acquire_offline_chart.return_value = workers[0]
        self.assertEqual(collect(host)["status"], "held")
        for worker in workers:
            worker.assert_called_once()

    def test_vega_observation_must_match_approved_engine_versions_and_bytes(self):
        profile = {"vega": {"version":"1.2.3","sha256":"a"*64},
                   "vega-lite": {"version":"2.3.4","sha256":"b"*64}}
        self.tile["visConfig"]["visConfig"] = {"visType":"vegalite","config":{"spec":{"mark":"point"}}}
        self.spec["readback"] = self.base.pin("chart-state", self.base.readback)
        del self.fixture["query_result_evidence"]
        self.fixture.update(data_origin="synthetic", runtime_profile_sha256=R.digest(profile))
        self.input["fixture"] = self.base.pin("vega-diagnostic", self.fixture)
        host = Mock()
        expected = {"engine":"vega-scenegraph","version":"1.2.3/2.3.4","profile_sha256":R.digest(profile)}
        def issue(scope):
            return Mock(binding_sha256=R.digest(scope), runtime_profile=profile,
                        return_value={"request":scope["request"], "runtime":observed})
        host.acquire_offline_chart.side_effect = issue
        for change in ({"version":"1.2.4/2.3.4"}, {"engine":"isolated-dom"}, {"profile_sha256":"d"*64}, {}):
            observed = {**expected, **change}
            result = R.collect_custom_chart(self.root, self.spec, "1", host)
            if change:
                self.assertEqual(result, {"status":"held", "reason":"offline_runtime_mismatch", "observations":[]})
            else:
                self.assertEqual(result["status"], "collected")

    def test_hover_requires_native_point_same_candidate_and_query(self):
        scope = {**self.chart,**self.base.scope,"readback_sha256":self.spec["readback"]["sha256"]}
        tip = self.fixture["expected_labels"][1]
        known = self.base.pin("known",{**scope,"schema_version":"chart-hover-query-row.v1","zone":"America/Chicago",
                "expected_tooltip":tip,"row":self.fixture["rows"][1],
                "query_result_evidence":self.base.pin("saved-rows",self.fixture["rows"])})
        rec = {**scope,"schema_version":"chart-hover.v1","method":"native_point_hover","zone":"America/Chicago",
               "known_row":known,"observation_evidence":self.base.pin("hover-log",{
                   **scope,"schema_version":"looker-chart-hover-observation.v1","method":"native_point_hover",
                   "zone":"America/Chicago","tooltip":tip}),
               "tooltip":tip, "fallback":False,"drawn_renderer":"omni-custom-vis"}
        class Observer:
            allowed = False
            def authorize(self, request):
                return self.allowed and request["operation"] == "observe_published_point"
            def hover_point(self, request):
                assert "expected_tooltip" not in request
                return rec
        observer = Observer()
        held = R.collect_custom_hover(self.root,self.spec,"1",known,observer)
        self.assertEqual(held["status"],"unobserved")
        observer.allowed = True
        actual = R.collect_custom_hover(self.root,self.spec,"1",known,observer)
        self.input["hover"] = self.base.pin("hover",actual)
        self.assertEqual(self.result()[0]["post_publish_hover"],"verified")
        raw = R.Evidence(self.root).document(actual["observation_evidence"])
        bad = self.base.pin("bad-hover",{**raw,"tooltip":{**tip,"axis":"8/15/2026"}})
        self.input["hover"] = self.base.pin("contradictory-hover",{**actual,"observation_evidence":bad})
        self.assertEqual(self.result()[0]["post_publish_hover"],"failed")
        self.input["hover"] = self.base.pin("fallback-hover",{**rec,"drawn_renderer":"table"})
        self.assertEqual(self.result()[0]["post_publish_hover"],"failed")
        self.input["hover"] = self.base.pin("wrong-hover",{**rec,"candidate_sha256":"b"*64})
        with self.assertRaisesRegex(ValueError,"hover_revision"):
            self.result()

    def test_render_gate_is_in_normal_dashboard_review(self):
        # Refresh existing data lane for the new published readback before exercising its chart gate.
        b = self.base
        audit = self.audit
        self.spec["saved_audit"] = b.pin("new-audit",audit)
        q = json.loads((self.root/self.spec["qualification"]["path"]).read_bytes())
        old = json.loads((self.root/q["data"]["evidence"]["path"]).read_bytes())
        old["cases"][0]["query_sha256"] = self.chart["query_sha256"]
        q["data"]["evidence"] = b.pin("new-data",{**old,"readback_sha256":self.spec["readback"]["sha256"]})
        self.spec["qualification"] = b.pin("updated-qualification",q)
        self.assertIn("custom_chart_render_unobserved:1",R.review(self.root,self.spec)["blockers"])
        self.observations()
        report = R.review(self.root,self.spec)
        self.assertEqual(report["custom_charts"][0]["offline"],"verified")
        self.assertIn("source_renderer_mismatch:sales:cp1", report["blockers"])

    def test_stale_config_or_wrong_runtime_holds(self):
        rows = self.observations()
        rows[0]["runtime"]["profile_sha256"] = "9"*64
        self.input["offline"][0] = self.base.pin("wrong-runtime",rows[0])
        self.assertEqual(self.result()[0]["offline"],"failed")
        self.tile["visConfig"]["visConfig"]["config"]["module"] = "replaced"
        with self.assertRaisesRegex(ValueError,"duplicate_stale"):
            self.result()

    def test_copied_incorrect_labels_and_conflicting_saved_query_rows_cannot_pass(self):
        self.fixture["expected_labels"][1]["axis"]="8/15/2026"
        self.input["fixture"]=self.base.pin("probe-bad-label",self.fixture)
        self.observations()
        self.assertEqual(self.result()[0]["offline"],"failed")
        self.fixture["expected_labels"][1]["axis"]="8/14/2026"
        self.fixture["rows"][1]["n"]=7341
        self.fixture["expected_labels"][1]["value"]="7,341"
        self.input["fixture"]=self.base.pin("probe-bad-row",self.fixture)
        self.observations()
        self.assertIn("custom_chart_saved_rows_unverified:1",self.result()[1])

    def test_looker_query_requires_long_form_pivot_fields(self):
        def typed(query):
            return R.CUSTOM.typed_fixture(R.Evidence(self.root),self.input["fixture"],self.chart,looker_query=query)
        self.assertEqual(typed({"fields":["n"],"pivots":["day"]}),self.fixture)
        with self.assertRaisesRegex(ValueError,"long_pivots"):
            typed({"fields":["n"],"pivots":["missing"]})
        with self.assertRaisesRegex(ValueError,"field_types"):
            typed({"fields":["missing"]})

    def test_looker_formats_derive_from_calendar_and_instant(self):
        self.fixture["probe"]["tick_format"] = "%b %-d"
        self.assertEqual(R.CUSTOM._axis_label("2026-08-14",self.fixture,tick=True),"Aug 14")
        self.fixture["field_types"]["day"]="TIMESTAMP"
        self.fixture["timestamp_zone"]="UTC"
        self.fixture["probe"]["timestamp_format"]="en-US"
        self.assertEqual(R.CUSTOM._axis_label("2026-08-14T23:30:00Z",self.fixture),"08/14/2026, 23:30:00 UTC")

    def test_tick_only_shift_and_distinct_renderer_contracts(self):
        rows = self.observations()
        marks = rows[0]["marks"]
        marks[1]["tick"]="8/15/2026"
        self.input["offline"][0] = self.base.pin("bad-tick",rows[0])
        self.assertEqual(self.result()[0]["offline"],"failed")
        vega={**self.chart,"renderer":"vegalite"}
        jobs=R.CUSTOM.requests(self.fixture,vega,"abc",looker=True)
        self.assertEqual({r["input_shape"] for r in jobs},{"utc-midnight-date"})
        self.assertEqual(len(R.CUSTOM.requests(self.fixture,vega,"abc")),9)
        record={"drawn_renderer":"vegalite","marks":marks,"ticks":[{"day":"2026-08-14","label":"8/15/2026"}]}
        self.assertFalse(R.CUSTOM.samples_ok(record,self.fixture,[0,1,2],looker=True))
        record["ticks"][0]["label"]="8/14/2026"
        self.assertTrue(R.CUSTOM.samples_ok(record,self.fixture,[0,1,2],looker=True))

    def test_protected_unchanged_external_chart_keeps_unrelated_candidate_eligible(self):
        before = copy.deepcopy(self.base.readback)
        declared = copy.deepcopy(self.base.scope)
        declared["phase"] = "candidate"
        target = {k:v for k,v in declared["target"].items() if k != "revision"}
        inventory = R.chart_api()
        old = copy.deepcopy(self.tile)
        old["visConfig"] = {"visConfig":{"visType":"vegalite","config":inventory.rules().stamp_config(
            {"spec":{"mark":"line","encoding":{}}})}}
        prior = {"tiles":{"1":{**inventory.entry(old),"origin":"generated"}}}
        payload = {"queryPresentations":{"data":{"7":{"type":"query"}}}}
        backend = Mock()
        backend.TARGET, backend.CHARTS = tuple(target),inventory
        backend.prior_target.return_value = prior
        backend.reviewed_bindings = R._load("ownership_build", HERE / "dashboard_rebuild.py").reviewed_bindings
        skipped = [{"placement":[p[k] for k in ("element_id","layout_id","placement_id")],
                    "query_key":"1","result":"externally_managed_preserved"} for p in self.base.placements]
        build = {"schema_version":"dashboard-native-build.v1","target":target,
                 "document_sha256":R.digest(before["state"]),"revision":before["target"]["revision"],
                 "pins":{"payload":self.base.pin("unrelated-changes",payload),
                         "fidelity":self.spec["fidelity"], "bindings":self.spec["bindings"]},
                 "report":{"generated_custom_keys":[],"operations":skipped}}
        anchors = {"published":self.base.pin("current-publication",before),"build":self.base.pin("compiled",build)}
        def exemptions(state):
            with patch.object(R,"_load",return_value=backend):
                return R.preserved_external_charts(self.root,R.Evidence(self.root),anchors,declared,state,self.spec)
        self.assertEqual(exemptions(before["state"]),{"1"})
        backend.freeze_check.assert_called_with(self.root,build,anchors["build"],declared["candidate_sha256"])
        blockers = []
        rows = R.CUSTOM.checked(R.Evidence(self.root),self.spec,declared,{"1":self.tile},{"1"},inventory,blockers,
                                preserved_external=exemptions(before["state"]))
        self.assertEqual((rows[0]["offline"],blockers),("preserved_external_static_only",[]))
        # A first enrollment can retain the same unclaimed, unmarked published code tile.
        backend.prior_target.return_value = None
        self.assertEqual(exemptions(before["state"]), {"1"})
        backend.prior_target.return_value = prior
        prior["tiles"]["1"] = {**inventory.entry(self.tile), "origin":"generated"}
        self.assertEqual(exemptions(before["state"]), set())
        prior["tiles"]["1"] = {**inventory.entry(old), "origin":"generated"}
        changed = copy.deepcopy(before["state"])
        changed["queryPresentations"]["data"]["1"]["query"]["limit"] = 1
        self.assertEqual(exemptions(changed),set())
        payload["queryPresentations"]["data"]["1"] = copy.deepcopy(self.tile)
        build["pins"]["payload"] = self.base.pin("rewritten-external",payload)
        anchors["build"] = self.base.pin("rewrite-build",build)
        self.assertEqual(exemptions(before["state"]),set())
        backend.freeze_check.side_effect = ValueError("unfrozen")
        with self.assertRaisesRegex(ValueError,"unfrozen"):
            exemptions(before["state"])

    @unittest.skipIf(sys.platform == 'win32', 'Packaged Omni CLI adapter unavailable on native Windows; use the host version preview')
    def test_frozen_preserved_tile_is_distinguished_from_a_generated_replica(self):
        self._frozen_preservation(managed=False)

    if sys.platform == 'win32':
        def test_managed_frozen_preservation(self):
            self._frozen_preservation(managed=True)

    def _frozen_preservation(self, *, managed):
        stage = module("renderer_ownership_fixture", Path(__file__).with_name("test_native_stage_gate.py"))
        rebuild = R._load("render_registry", HERE / "dashboard_rebuild.py")
        configs = (
            ({"chartType":"markdown", "visConfig":{"visType":"markdown","config":{"markdown":"Analyst note"}}}, False),
            ({"chartType":"kpi", "visConfig":{"visType":"omni-kpi","config":{
                "markdownConfig":[{"type":"markdown","config":{"text":"Analyst note"}}]}}}, False),
            ({"chartType":"table", "visConfig":{"visType":"omni-table","config":{}}}, True),
        )
        lifecycle = stage.NativeStageGateTests()
        self.addCleanup(lifecycle.doCleanups)
        engagement = lifecycle.fixture("dashboard", managed=managed)
        if managed:
            self.assertIsNotNone(engagement.adapter._managed)
        base = self.base
        base.engagement(root=engagement.root)
        root, spec = base.root, base.spec
        template = json.loads((root/spec["bindings"]["path"]).read_bytes())
        owner = {"query_keys":["1"],"container_keys":["cp1","cp2"],"settings":[],"control_ids":[],
                 "metadata":[],"tab_order":False,"control_order":False}
        base.pin("owned",owner)
        artifacts, cases = [], []
        for i, (config, enrolled) in enumerate(configs):
            name = f"preserve-{i}"
            target = {**base.scope["target"], "document_id":name}
            dest = {k:v for k,v in target.items() if k != "revision"}
            state = copy.deepcopy(base.readback["state"])
            tile = state["queryPresentations"]["data"]["1"]
            if enrolled:
                old_tile = {**rebuild.CHARTS.entry(tile), "origin":"reviewed_native"}
                base.pin(rebuild.STATE, {"schema_version":"dashboard-build-index.v1",
                                         "assets":{"prior":{"target":dest,"tiles":{"1":old_tile}}}})
            tile["visConfig"] = config
            before = base.pin(name+"-before", {**base.readback,"target":target,"state":state})
            bindings = {**template,"target":dest,"revision":target["revision"],"document_sha256":R.digest(state)}
            binding_pin = base.pin(name+"-bindings", bindings)
            native_target = stage.native.TargetConfig(dest["origin"],"profile",name,"draft","model",dest["owner_id"],None)
            inspection = {"target":stage.native.asdict(native_target),"state":state}
            inspection["snapshot_sha256"] = stage.native.digest(inspection)
            payload, build = stage.native._compile_visual(root,native_target,inspection,"fidelity",binding_pin["path"],"owned")
            self.assertFalse(payload.get("queryPresentations",{}).get("data",{}))
            emitted = stage.native._store_visual(root,f"deliverables/{name}.json",payload,build)
            for p in (emitted["payload"], emitted["visual_build"]):
                data = (root/p).read_bytes()
                artifacts.append({"path":p,"sha256":R.P.digest(data),"bytes":len(data)})
            cases.append((target,state,binding_pin,{"published":before,"build":artifacts[-1]}))

        with stage.P.trusted_stage_provider(engagement.gates.host):
            engagement.gates.through()
            frozen = stage.P.stage_record(root, {"stage":"candidate","iteration_id":"preserve-external",
                                          "builders":["engineer"],"artifacts":[a["path"] for a in artifacts]})
        signature = frozen["candidate_sha256"]
        for target, state, binding_pin, anchors in cases:
            for phase in ("candidate","published"):
                with self.subTest(document=target["document_id"], phase=phase):
                    base.scope.update(target=target, phase=phase, candidate_sha256=signature)
                    spec.update(base.scope)
                    spec["bindings"] = binding_pin
                    spec["readback"] = base.pin("after",{**base.scope,"state":state})
                    spec["saved_audit"] = base.pin("saved",R.audit_saved_queries(root,spec,base.runner))
                    base.refresh_observations()
                    spec["custom_chart_baseline"] = anchors
                    result = R.review(root,spec)
                    self.assertEqual(result["blockers"], [])
                    self.assertEqual({r["renderer"]["status"] for r in result["tiles"]},{"preserved_external"})
                    del spec["custom_chart_baseline"]
                    self.assertIn("source_renderer_mismatch:sales:cp1",R.review(root,spec)["blockers"])

    def test_offline_renderer_port_contracts(self):
        if RUN_NODE is None:
            self.skipTest("Node runtime not selected")
        RUN_NODE([str(Path(__file__).resolve().with_name("custom_chart_render_port.mjs"))], "America/Chicago")

    def test_real_utc_midnight_objects_place_svg_marks_and_titles_on_the_query_day(self):
        if RUN_NODE is None:
            self.skipTest("Node runtime not selected")
        # Original fixture produces an SVG in an existing Node runtime. Inspect its actual bar centers and titles
        # with the standard XML reader. This regression exercises neither the vendor runtime nor a tenant.
        path = HERE.parent.parent / "omni-bi-engineer/scripts/custom_chart_dates.js"
        script = """
            import {shapedRows} from 'HARNESS';
            import {readFileSync} from 'node:fs';
            const fixture = JSON.parse(readFileSync(0,'utf8'));
            HELPERS
            const before = process.argv[1] === 'before';
            const rows = shapedRows(fixture, process.argv[2]);
            const svg = rows.map(r => {
              const day = before ? new Date(r.day) : oaaCalendarDate(r.day);
              const x = Date.UTC(day.getFullYear(),day.getMonth(),day.getDate())/86400000;
              return '<rect x="'+(x-0.5)+'" width="1" height="'+r.n+'"><title>'+
                     (day.getMonth()+1)+'/'+day.getDate()+'/'+day.getFullYear()+'|'+r.n.toLocaleString('en-US')+
                     '</title></rect>';
            });
            console.log('<svg>'+svg.join('')+'</svg>');
        """.replace("HARNESS",(HERE / "dashboard_render_custom.mjs").as_uri()).replace("HELPERS",read_utf8(path))
        def render(before,shape,zone):
            result = RUN_NODE(["--input-type=module","-e",script,"before" if before else "after",shape],
                              zone,json.dumps(self.fixture).encode())
            return [(float(node.get("x")) + float(node.get("width"))/2, node.findtext("title"))
                    for node in ElementTree.fromstring(result)]
        from datetime import date
        expected = [((date.fromisoformat(row["day"]) - date(1970,1,1)).days,l["axis"]+"|"+l["value"])
                    for row,l in zip(self.fixture["rows"],self.fixture["expected_labels"])]
        bad = render(True,"utc-midnight-date","America/Chicago")
        self.assertEqual(bad[1],(expected[1][0]-1,"8/13/2026|7,340"))
        for zone in R.CUSTOM.DATE_ZONES:
            for shape in R.CUSTOM.DATE_SHAPES:
                self.assertEqual(render(False,shape,zone),expected,(zone,shape))


class SyntheticRuntimeBroker:
    """Exercise the evidence judge. This does not qualify an installed renderer."""
    mode = "simulation"

    def __init__(self):
        self.jobs = []
        self.tamper = lambda reply: None
        self.valid = True

    def runtime_manifest(self):
        return {name:dict(version="1.2.3.4" if name=="chromium" else "1.2.3",closure_sha256="a"*64) for name in
                ("node","vega","vega-lite","playwright-core","chromium")}

    def dependency_review(self, scope):
        from datetime import datetime, timedelta, timezone
        policy = module('chart_test_policy', HERE / 'dependency_review.py')
        now = datetime.now(timezone.utc)
        return dict(scope_sha256=policy.digest(scope), reviewed_at=now.isoformat(),
                    expires_at=(now + timedelta(minutes=1)).isoformat(), verdict="cleared",
                    open_advisories=0, evidence={k:policy.digest(k) for k in policy.EVIDENCE})

    def measured_dependencies(self, scope):
        return [v["closure_sha256"] for _,v in sorted(self.runtime_manifest().items())]

    def authorize_dependency(self, binding):
        from datetime import datetime, timedelta, timezone
        return dict(binding, decision="approved", reference="synthetic",
                    expires_at=(datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat())

    def reserve_isolated(self, binding):
        from contextlib import nullcontext
        self.binding = binding
        return nullcontext(self)

    def verify_capture(self,reply):
        return self.valid

    def run(self,job):
        self.jobs.append(copy.deepcopy(job))
        req, fixture = job["request"], job["fixture"]
        vega = req["renderer"] == "vegalite"
        runtime = dict(engine="vega-scenegraph" if vega else "isolated-dom",
                       version="1.2.3/1.2.3" if vega else "1.2.3.4", profile_sha256=req["runtime_profile_sha256"])
        ticks = [dict(day=r["day"],label=l["axis"]) for r,l in zip(fixture["rows"],fixture["expected_labels"])]
        marks = [dict(row_index=i, coordinate=i,axis_coordinate=i,tooltip=copy.deepcopy(l),tick=l["axis"])
                 for i,l in enumerate(fixture["expected_labels"])]
        if job["variant"]=="early":
            for mark in marks:
                mark["coordinate"] -= 1
            marks[1]["tooltip"]["axis"] = "8/13/2026"
        if job["variant"]=="offset":
            ticks[1]["label"] = "8/15/2026"
        observed = dict(request=req,runtime=runtime,drawn_renderer=req["renderer"],ticks=ticks,marks=marks,
                        observed_zone="America/Chicago",fallback=False,schema_version="chart-render-observation.v1",
                        instants=[r["day"]+" 23:30:00 UTC" for r in fixture["rows"]])
        reply = dict(binding=self.binding,observation=observed)
        self.tamper(reply)
        return reply


class LookerRuntimeGate(unittest.TestCase):
    project = dict(mode="migration",surfaces=["dashboard"],surface_routing={"source_platform":"looker"})

    def test_synthetic_profile_has_corrected_controls_distinct_instants_and_dst(self):
        broker = SyntheticRuntimeBroker()
        result = R.qualify_looker_runtime(self.project,broker)
        self.assertEqual((result["status"],result["completed"]),("rehearsal",9))
        self.assertEqual({j["day"] for j in broker.jobs},{"2026-03-08","2026-08-14","2026-11-01"})
        self.assertEqual(len(set(result["observations"])),9)
        for job in broker.jobs:
            req = job["request"]
            self.assertEqual(req["zone"],"America/Chicago")
            self.assertEqual(req["sample_indices"],[0,1,2])
            self.assertEqual(job["fixture"]["data_origin"],"synthetic")
            self.assertEqual(job["fixture"]["rows"][1]["n"],7340)
            self.assertEqual(job["fixture"]["rows"][1]["instant"],job["day"]+"T23:30:00Z")
            if req["renderer"]=="vegalite":
                self.assertEqual(req["input_shape"],"utc-midnight-date")
                transforms = job["spec"]["transform"]
                self.assertEqual("utcyear" in transforms[0]["calculate"],job["variant"]!="early")
                self.assertTrue(any("utcFormat" in t["calculate"] for t in transforms[1:]))
            else:
                self.assertEqual(req["input_shape"],"iso-day")
                self.assertIsNone(job["spec"])

    def test_current_review_and_measured_closure_required_before_reservation(self):
        for method in ("dependency_review", "authorize_dependency", "measured_dependencies"):
            broker = SyntheticRuntimeBroker()
            setattr(broker, method, Mock(return_value=None))
            broker.reserve_isolated = Mock()
            result = R.qualify_looker_runtime(self.project, broker)
            self.assertEqual(result["reason"], "dependency_review_required")
            broker.reserve_isolated.assert_not_called()

    def test_missing_invalid_and_unapproved_runtime_does_not_qualify(self):
        self.assertEqual(R.qualify_looker_runtime(self.project,None)["status"],"held")
        broker = SyntheticRuntimeBroker()
        for project in (dict(self.project,mode="refactor"),dict(self.project,surfaces=["app"]),
                        dict(self.project,surface_routing=dict(source_platform="sigma"))):
            self.assertEqual(R.qualify_looker_runtime(project,broker)["status"],"held")
        broker.runtime_manifest = lambda: {"node":{}}
        self.assertEqual(R.qualify_looker_runtime(self.project,broker)["status"],"held")
        self.assertEqual(broker.jobs,[])
        broker = SyntheticRuntimeBroker()
        broker.valid = False
        self.assertEqual(R.qualify_looker_runtime(self.project,broker)["status"],"held")

    def test_unpinned_closure_or_unsafe_input_is_held_before_reservation(self):
        for name,version in (("node","latest"),("vega","^5.0.0"),("vega-lite","5"),
                             ("playwright-core","1.2.x"),("chromium","test")):
            with self.subTest(name=name):
                broker = SyntheticRuntimeBroker()
                profile = broker.runtime_manifest()
                profile[name]["version"] = version
                broker.runtime_manifest = Mock(return_value=profile)
                broker.reserve_isolated = Mock()
                self.assertEqual(R.qualify_looker_runtime(self.project,broker)["status"],"held")
                broker.reserve_isolated.assert_not_called()
        for check, refusal in (("diagnostic_input",None),("external_resource",True)):
            with self.subTest(check=check), patch.object(R.CUSTOM,check,return_value=refusal):
                broker = SyntheticRuntimeBroker()
                broker.reserve_isolated = Mock()
                self.assertEqual(R.qualify_looker_runtime(self.project,broker)["status"],"held")
                broker.reserve_isolated.assert_not_called()

    def test_wrong_controls_fail_even_if_runtime_returns_a_well_shaped_record(self):
        for change in (lambda r:r.update(observed_zone="UTC"), lambda r:r["marks"][1].update(coordinate=0),
                       lambda r:r["ticks"][1].update(label="8/15/2026"),
                       lambda r:r["marks"][1]["tooltip"].update(value="7341"),
                       lambda r:r["runtime"].update(profile_sha256="1"*64),
                       lambda r:r.update(instants=[]), lambda r:r["request"].update(input_shape="iso-day")):
            broker = SyntheticRuntimeBroker()
            broker.tamper = lambda reply: change(reply["observation"])
            result = R.qualify_looker_runtime(self.project,broker)
            self.assertEqual((result["status"],result["completed"]),("held",0))
        for control in ["offset","early"]:
            broker = SyntheticRuntimeBroker()
            def mask(reply):
                if broker.jobs[-1]["variant"]==control:
                    reply["observation"]["marks"].clear()
            broker.tamper = mask
            self.assertEqual(R.qualify_looker_runtime(self.project,broker)["status"],"held")


if __name__ == "__main__":
    unittest.main()
