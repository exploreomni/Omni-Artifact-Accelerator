"""Source fixtures exercise acquisition, real translation, render review and freshness without tenant access."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from runpy import run_path
import struct
import subprocess
import sys
import unittest
import zlib


read_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['read_utf8']

ROOT = Path(__file__).resolve().parents[1]


def load(name, directory):
    path = ROOT / "skills" / directory / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = load("dashboard_render", "omni-artifact-accelerator")
L = load("looker_parity", "omni-artifact-translator")
fixture_spec = importlib.util.spec_from_file_location("render_capture_fixture",Path(__file__).with_name("test_looker_capture.py"))
FIX = importlib.util.module_from_spec(fixture_spec)
fixture_spec.loader.exec_module(FIX)
project_spec = importlib.util.spec_from_file_location("render_project_fixture",Path(__file__).with_name("private_project.py"))
projects = importlib.util.module_from_spec(project_spec)
project_spec.loader.exec_module(projects)


def png(width, blank=False):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind+body) & 0xffffffff)
    pattern = bytes([255,243]) if not blank else bytes([255,255])
    row = b"\x00" + pattern*(width//2)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",width,8,8,0,0,0,0)) +
            chunk(b"IDAT",zlib.compress(row*8)) + chunk(b"IEND",b""))


class Runner:
    def __init__(self):
        self.calls = []
    def authorize(self, req):
        return req["operation"] == "run_saved_query"
    def run_saved_query(self, req):
        self.calls.append(copy.deepcopy(req))
        return {**req, "key":req["key"], "status":"succeeded",
                "result_sha256":"c"*64,"query_sha256":R.digest(req["query"])}


class RenderReview(unittest.TestCase):
    def setUp(self):
        self.engagement()

    def engagement(self, linked_filters=False, source_type="single_value", root=None):
        if root is None:
            root = projects.private_project(self)
        self.root = root
        self.scope = {"candidate_sha256":"a"*64, "phase":"published", "target":{
            "origin":"https://analytics.example", "folder_id":"f", "document_id":"d", "owner_id":"lead", "revision":"r7"}}
        self.spec = dict(self.scope)
        self.query = {"fields":["orders.count"],"filters":{"orders.valid":{"is":True}}}
        self.element = {"id":"sales", "type":"vis", "query_id":"q-trend", "title_hidden":True}
        self.query_key = "1"
        if source_type == "text":
            self.element = {"id":"sales", "type":"text", "body_text":"A genuine source note."}
            self.query_key = None
        self.dashboard = {"id":"daily","dashboard_elements":[self.element],"title":"Summary","dashboard_filters":[],
                          "dashboard_layouts":[{"id":"page","dashboard_layout_components":[
                              {"id":"p"+str(n),"dashboard_element_id":"sales","row":n} for n in (1,2)]}]}
        if linked_filters:
            self.dashboard["dashboard_filters"] = [{"name":"Region","type":"field_filter","dimension":"orders.region"},
                {"name":"Store","type":"field_filter","dimension":"orders.store","listens_to_filters":["Region"]}]
            self.element["listen"] = {"Region":"orders.region","Store":"orders.store"}
        dashboard = self.dashboard
        class CaptureTransport(FIX.Transport):
            def __call__(self,method,url,token,body,maximum,timeout):
                if "/dashboards/daily" in url:
                    return FIX.reply(dashboard)
                if "/queries/q-trend" in url:
                    return FIX.reply({"id":"q-trend","model":"inventory","view":"orders","fields":["orders.count"],
                                      "filters":{},"vis_config":{"type":source_type}})
                return super().__call__(method,url,token,body,maximum,timeout)
        req = FIX.request()
        req.update(dashboard_id="daily",views=[],queries=[],renders=[],
                   expected_manifest={"reference":"test","completeness":"partial","objects":[]})
        req["state"].update(filters={},parameters={})
        captured = FIX.C.capture(req,self.root/"source",token=FIX.ACCESS,transport=CaptureTransport(),
                                 now=FIX.NOW,allow_source_read=True)
        self.assertEqual(captured["status"],"complete",captured["capture"]["gaps"])
        capfile = Path(captured["output"])
        self.spec["capture"] = {"path":capfile.relative_to(self.root).as_posix(),"sha256":R.P.digest(capfile.read_bytes())}
        cases = L.plan(captured["capture"],["sales"])["cases"]
        metadata = {"fields":{"orders.count":{"type":"number","label":"Count","target":"orders.count"}},
                    "reference":"source metadata fixture", "palette_catalog":{}}
        recipe = {"capture":self.spec["capture"],"scope":["sales"],
                  "metadata":{case["binding_id"]:self.pin("metadata",metadata) for case in cases}}
        self.spec["fidelity_spec"] = self.pin("recipe",recipe)
        self.fidelity = L.dashboard_fidelity(self.root,recipe)
        self.visual = self.fidelity["assets"][0]["visual_parity"]
        self.spec["fidelity"] = self.pin("fidelity",self.fidelity)
        self.placements = self.visual["placements"]
        self.spec["bindings"] = self.pin("bindings",{
            "schema_version":"dashboard-native-bindings.v1","capture_sha256":self.spec["capture"]["sha256"],
            "dashboard_id":"daily", "placements":[{**p,"query_key":self.query_key,"container_key":"c"+p["placement_id"]} for p in self.placements]})
        self.readback = {**self.scope,"state":{"queryPresentations":{"data":{
            "1":{"type":"query","query":self.query,"visConfig":{"chartType":"kpi","visConfig":{"visType":"omni-kpi",
                 "config":{"markdownConfig":[{"type":"number","id":"value","config":{
                     "field":{"row":"_first","field":{"name":"orders.count","pivotMap":{}}}}}]}}}},
            "7":{"type":"query","query":{"fields":["orders.total"]}}}}, "containers":[
                {"instanceKey":"c"+p["placement_id"], **({"metadata":{"attachedQueryKey":"1"}} if self.query_key
                    else {"type":"inline-text", "text":"A genuine source note."})} for p in self.placements]}}
        self.spec["readback"] = self.pin("state",self.readback)
        self.runner = Runner()
        self.audit = R.audit_saved_queries(self.root, self.spec, self.runner)
        self.spec["saved_audit"] = self.pin("audit",self.audit)
        self.refresh_observations()

    def pin(self, name, value):
        raw = value if isinstance(value, bytes) else json.dumps(value,sort_keys=True).encode()
        (self.root/name).write_bytes(raw)
        return {"path":name,"sha256":hashlib.sha256(raw).hexdigest()}

    def refresh_observations(self):
        self.case_scope = {**self.scope,"capture_sha256":self.spec["capture"]["sha256"],
                           "dashboard_id":"daily","fidelity_sha256":self.spec["fidelity"]["sha256"]}
        qualification = dict(self.case_scope)
        for lane,outcome in (("data",[2,3]),("access",["allowed"])):
            if self.query_key is None:
                qualification[lane] = {"status":"not_applicable"}
                continue
            evidence = {**self.case_scope,"schema_version":"dashboard-equivalence.v1","lane":lane,"cases":[{
                "element_id":"sales","persona":"member","case":"limited records","expected":outcome,"observed":outcome,
                "source_evidence":self.pin("source-"+lane,{"observed":outcome}),
                "target_evidence":self.pin("target-"+lane,{"observed":outcome})}]}
            if lane == "data":
                evidence["readback_sha256"] = self.spec["readback"]["sha256"]
                evidence["cases"][0].update(query_key="1",query_sha256=R.digest(self.query))
            qualification[lane] = {"status":"passed","evidence":self.pin(lane,evidence)}
        self.spec["qualification"] = self.pin("qualification",qualification)
        self.spec["contexts"] = []
        self.observations = []
        for width in R.WIDTHS:
            scope = {"width":width,"page":"page","filters":{},"timezone":"UTC","time_window":"2025",
                     "data_cutoff":"2026-01-01","theme":"light","persona":"viewer"}
            source = self.pin(str(width)+"s.png",png(width))
            target = self.pin(str(width)+"t.png",png(width))
            observation = {**self.case_scope,"source_sha256":source["sha256"],"target_sha256":target["sha256"],
                           "source_context":scope,"target_context":dict(scope), "tiles":[]}
            for i,p in enumerate(self.placements):
                rect = [i*width//2,0,width//2,8]
                row = {**p,"query_key":self.query_key,"container_key":"c"+p["placement_id"],"source_rect":rect,"target_rect":rect,"checks":dict.fromkeys(R.CHECKS,"matched"),
                       "setting_checks":{}, "setting_evidence":{}, "rule_checks":{}}
                for rule,tasks in self.visual["requirements"].items():
                    row["rule_checks"][rule] = dict.fromkeys(tasks,"matched")
                for setting in self.visual["settings"]:
                    if setting["effective"]:
                        path = setting["path"]
                        row["setting_checks"][path] = "matched"
                        if not setting["rule_ids"]:
                            continue
                        row["setting_evidence"][path] = {"rule":setting["rule_ids"][0],"source_value":setting["value"],
                            "method":"paired_render","source_observation":"same visual behavior","target_observation":"same visual behavior"}
                observation["tiles"].append(row)
            self.observations.append(observation)
            self.spec["contexts"].append({"source":source,"target":target,"observation":self.pin("obs"+str(width),observation)})

    def update_obs(self,n):
        self.spec["contexts"][n]["observation"] = self.pin("obs"+str(R.WIDTHS[n]),self.observations[n])

    def test_review_inventory_and_batch_guide_keep_defects_open(self):
        meta = dict(schema='looker-source-status.v1', instance=FIX.request()['source_instance'],
                    scope='selected', captured_at='2026-12-15',model_id='model', model_revision='r7',
                    stale_after_days=10,evidence_sha256='b'*64)
        asset = dict(asset_type='dashboard',asset_id='daily')
        for day, expected in [('04','stale'),('05','current'),('06','current')]:
            meta['observations'] = [dict(asset,source_status='present',last_used='2026-12-'+day,
                                         captured_at=meta['captured_at'])]
            inventory = dict(platform='looker',instance=meta['instance'],scope='selected',
                             captured_at=meta['captured_at'],assets=[asset],looker_review=meta)
            self.spec['source_inventory'] = self.pin('inventory'+day,inventory)
            report = R.review(self.root,self.spec)
            self.assertEqual(report['source_health']['inventory']['usage'],expected)
            self.assertFalse(report['source_health']['retirement_authorized'])
        limit = dict(rule='TB-6',version='verified version',effect='Visible rows only',workaround='Reconcile',
                     evidence={'sha256':'a'*64},decision={'sha256':'b'*64},element_id='sales')
        report.update(platform_limits=[limit])
        second = copy.deepcopy(report)
        second['target']['document_id']='other'
        second.update(status='held',blockers=['total_mismatch'])
        guide = R.batch_guide([report,second])
        self.assertEqual(len(guide['limits']),1)
        self.assertEqual(len(guide['limits'][0]['tiles']),2)
        self.assertIn('total_mismatch',guide['reviews'][1]['blockers'])
        self.assertEqual(guide['status'],'held')
        with self.assertRaisesRegex(ValueError,'duplicate_batch'):
            R.batch_guide([report,report])
        root = self.root / 'Looker review'
        R.P.init(root,'Portfolio','migration','dashboard','none',migration_treatment='preserve',
                 source_platform='looker')
        self.engagement(root=root)
        self.pin('review.json', self.spec)
        command = [sys.executable,'-I','-S','-B',str(R.HERE / 'dashboard_rebuild.py'),
                   '--project',str(root),'review-batch','--spec','review.json','--output','guide.json']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(json.loads(result.stdout)['publication_authorized'])
        self.assertEqual(json.loads(read_utf8(root/'guide.json')),R.batch_guide([R.review(root,self.spec)]))
        duplicate = subprocess.run(command[:-1]+['duplicate.json','--spec','review.json'],capture_output=True)
        self.assertEqual(duplicate.returncode,2)
        self.assertFalse((root/'duplicate.json').exists())

    def test_two_widths_and_exact_saved_query_and_html(self):
        result = R.review(self.root,self.spec)
        self.assertEqual(result["blockers"],[])
        self.assertEqual(result["status"],"verified")
        self.assertEqual(result["element_ids"],["sales"])
        self.assertEqual(self.runner.calls[0]["query"],self.query)
        self.assertEqual([q["key"] for q in result["saved_queries"]],["1","7"])
        self.assertEqual(len(result["tiles"]),2)
        self.assertEqual({t["renderer"]["status"] for t in result["tiles"]}, {"matched"})
        sheet = R.comparison_html(self.root,result,0)
        self.assertEqual(sheet.count("base64,"),2)
        self.assertIn("p2",sheet)
        self.assertIn("1280",sheet)

    def test_identical_observations_cannot_qualify_a_substituted_saved_renderer(self):
        tile = self.readback["state"]["queryPresentations"]["data"]["1"]
        wrong_configs = (
            None,
            {"chartType":"markdown","visConfig":{"visType":"markdown","config":{"markdown":"7,340"}}},
            {"chartType":"kpi","visConfig":{"visType":"omni-kpi","config":{
                "markdownConfig":[{"type":"markdown","config":{"text":"7,340"}}]}}},
            {"chartType":"table","visConfig":{"visType":"omni-table","config":{}}},
            {"chartType":"vegalite","visConfig":{"visType":"vegalite","config":{"spec":{"mark":"bar"}}}},
        )
        for config in wrong_configs:
            with self.subTest(config=config):
                if config is None:
                    tile.pop("visConfig")
                else:
                    tile["visConfig"] = config
                self.spec["readback"] = self.pin("substitution",self.readback)
                self.spec["saved_audit"] = self.pin("audit",R.audit_saved_queries(self.root,self.spec,self.runner))
                self.refresh_observations()
                review = R.review(self.root,self.spec)
                self.assertEqual(review["status"], "held")
                self.assertEqual({row["renderer"]["status"] for row in review["tiles"]}, {"mismatch"})
                self.assertEqual({row["renderer"]["expected"]["source_type"] for row in review["tiles"]}, {"single_value"})
                for p in ("cp1", "cp2"):
                    self.assertIn("source_renderer_mismatch:sales:"+p, review["blockers"])

    def test_correct_saved_chart_must_be_displayed_by_the_selected_placement(self):
        node = self.readback["state"]["containers"][0]
        for display, key in (("table", "1"), ("chart", "7")):
            with self.subTest(display=display, key=key):
                node["children"] = [{"as":display, "id":key, "instanceKey":"display"}]
                self.spec["readback"] = self.pin("readback-layout", self.readback)
                self.spec["saved_audit"] = self.pin("audit",R.audit_saved_queries(self.root,self.spec,self.runner))
                self.refresh_observations()
                review = R.review(self.root,self.spec)
                self.assertIn("source_renderer_mismatch:sales:cp1",review["blockers"])
                self.assertNotIn("source_renderer_mismatch:sales:cp2",review["blockers"])

    def test_source_text_replays_as_native_inline_text(self):
        self.engagement(source_type="text")
        report = R.review(self.root,self.spec)
        self.assertEqual({row["renderer"]["status"] for row in report["tiles"]}, {"source_text"})
        self.assertEqual(report["blockers"], [])

    def test_registered_source_plugin_preserves_one_tile_and_verifies_the_reviewed_rendering(self):
        type_id = 'fixture::range_bands'
        self.engagement(source_type=type_id)
        spec = self.spec
        recipe = json.loads(read_utf8(self.root/spec['fidelity_spec']['path']))
        binding = json.loads(read_utf8(self.root/spec['bindings']['path']))
        registration = {'origin':'looker_manifest','source_instance':FIX.request()['source_instance'],
                        'project':'fixture','visualization':{'id':'range_bands','file':'charts/ranges.js'}}
        pin = self.pin('registered-visualization',registration)
        recipe['custom_visualizations'] = {type_id:pin}
        spec['fidelity_spec'] = self.pin('registered-recipe',recipe)
        self.fidelity = L.dashboard_fidelity(self.root,recipe)
        self.visual = self.fidelity['assets'][0]['visual_parity']
        spec['fidelity'] = self.pin('registered-fidelity',self.fidelity)
        nodes = R._container_nodes(self.readback['state']['containers'])
        own = {'query_keys':['1'],'container_keys':list(nodes)}
        def build(protected=()):
            return R.VISUAL.compile_visual(self.fidelity,binding,own,self.readback['state'],R._container_nodes,
                                           protected_query_keys=protected)
        self.assertIn('chart.custom_visualization',[op['property'] for op in self.visual['operations']])
        with self.assertRaisesRegex(ValueError,'bind_reviewed_custom_renderer'):
            build()
        self.assertEqual(build(['1'])[0],{})
        self.refresh_observations()
        self.assertIn('source_renderer_unresolved:sales:cp1',R.review(self.root,spec)['blockers'])
        case = self.fidelity['assets'][0]['cases'][0]
        code = {'need':'source_plugin',
                'reason':'Retain range behavior','interaction_tradeoff':'Custom hover requires testing',
                'renderer':'omni-custom-vis','chart_type':'custom','source_registration_sha256':pin['sha256'],
                'config':{'module':'export function render(row) { return row["orders.count"]; }',
                          'manifest':{'name':'Reviewed bands'}}}
        for b in binding['placements']:
            b.update(code_chart=code,binding_id=case['binding_id'])
        spec['bindings'] = self.pin('reviewed-plugin',binding)
        code['source_registration_sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'bind_reviewed_custom_renderer'):
            build()
        code['source_registration_sha256']=pin['sha256']
        code['renderer']='vegalite'
        with self.assertRaisesRegex(ValueError,'bind_reviewed_custom_renderer'):
            build()
        code['renderer']='omni-custom-vis'
        prior_query = copy.deepcopy(self.query)
        payload,report=build()
        self.assertEqual(report['generated_custom_keys'],['1'])
        self.assertEqual(report['code_chart_reasons']['1']['registration_sha256'],pin['sha256'])
        tile=payload['queryPresentations']['data']['1']
        self.assertEqual(tile['query'],prior_query)
        self.readback['state']['queryPresentations']['data']['1']=tile
        def review():
            spec['readback']=self.pin('saved-plugin-readback',self.readback)
            spec['saved_audit']=self.pin('new-audit',R.audit_saved_queries(self.root,spec,self.runner))
            self.refresh_observations()
            return R.review(self.root,spec)
        matched=review()
        self.assertEqual({row['renderer']['status'] for row in matched['tiles']},{'matched'})
        self.assertIn('custom_chart_render_unobserved:1',matched['blockers'])
        inner=tile['visConfig']['visConfig']
        inner.update(inner.pop('config'))
        self.assertTrue(R.VISUAL.renderer_matches(report['renderer_decisions'][0],tile,binding['placements'][0],case))
        inner['module'] += ' // Different module'
        self.assertIn('source_renderer_mismatch:sales:cp1',review()['blockers'])
        tile['visConfig']={'chartType':'custom','visConfig':{'visType':'vegalite','config':{'spec':{'mark':'point'}}}}
        self.assertIn('source_renderer_mismatch:sales:cp1',review()['blockers'])
        tile['visConfig']={'chartType':'point','visConfig':{'visType':'basic','config':{}}}
        self.assertIn('source_renderer_mismatch:sales:cp1',review()['blockers'])
        protected=R._renderer_review(self.visual,binding['placements'][0],tile,nodes['cp1'],True,[case])
        self.assertEqual((protected['status'],protected['preserved_external']),('mismatch',True))
        # Evidence from a different source instance, or an edited registration, cannot replay the fidelity receipt.
        self.pin(pin['path'],{**registration,'source_instance':'elsewhere.example'})
        with self.assertRaisesRegex(ValueError,'changed|mismatch'):
            review()

    def test_unqualified_vega_replacement_of_a_standard_bar_is_held(self):
        self.engagement(source_type="looker_bar")
        self.readback["state"]["queryPresentations"]["data"]["1"]["visConfig"] = {
            "chartType":"vegalite","visConfig":{"visType":"vegalite","config":{"spec":{"mark":"bar"}}}}
        bindings = json.loads((self.root/self.spec["bindings"]["path"]).read_bytes())
        for placement in bindings["placements"]:
            placement["code_chart"] = {"need":"gauge", "native_sufficient":False, "reason":"more polish",
                                       "native_capability":"considered", "interaction_tradeoff":"none"}
        self.spec["bindings"] = self.pin("requested-vega", bindings)
        self.spec["readback"] = self.pin("rendered-vega", self.readback)
        self.spec["saved_audit"] = self.pin("audit",R.audit_saved_queries(self.root,self.spec,self.runner))
        self.refresh_observations()
        report = R.review(self.root,self.spec)
        self.assertEqual(report["tiles"][0]["renderer"]["expected"]["renderer"], "basic")
        self.assertIn("source_renderer_mismatch:sales:cp1", report["blockers"])

    def test_compiled_native_payload_reaches_candidate_qa_and_blank_render_holds(self):
        # Use the production compiler and the same frozen companion path consumed by native preparation.
        native_fixture = importlib.util.spec_from_file_location("render_native_fixture",Path(__file__).with_name("test_dashboard_visual_native.py"))
        native_module = importlib.util.module_from_spec(native_fixture)
        native_fixture.loader.exec_module(native_module)
        native = native_module.N
        gate = load("migration_fidelity", "omni-artifact-accelerator")
        before = copy.deepcopy(self.readback["state"])
        before["queryPresentations"]["order"] = ["1","7"]
        target = self.scope["target"]
        config = native.TargetConfig(target["origin"],"fixture",target["document_id"],"draft","model",target["owner_id"],None)
        destination = {k:v for k,v in target.items() if k != "revision"}
        binds = json.loads(read_utf8(self.root/"bindings"))
        binds.update(target=destination, revision=target["revision"])
        pin_scope = []
        for node, b in zip(before["containers"],binds["placements"]):
            b.update(binding_id=self.fidelity["assets"][0]["cases"][0]["binding_id"],series_fields=["orders.count"])
            title_key = "title-"+b["placement_id"]
            node["children"] = [{"id":"1","as":"metadata","format":"name","instanceKey":title_key}]
            pin_scope.extend((node["instanceKey"],title_key))
        # The registered document digest describes this exact pre-build snapshot.
        binds["document_sha256"] = native.digest(before)
        self.spec["bindings"] = self.pin("bindings",binds)
        own = {"query_keys":["1"],"container_keys":pin_scope,"settings":[],"control_ids":[],
               "metadata":[],"tab_order":False,"control_order":False}
        self.pin("ownership",own)
        inspection = {"target":native.asdict(config),"state":before}
        inspection["snapshot_sha256"] = native.digest(inspection)
        payload, receipt = native._compile_visual(self.root,config,inspection,"fidelity","bindings","ownership")
        emitted = native._store_visual(self.root,"payload.json",payload,receipt)
        self.assertEqual(emitted["status"],"compiled")
        paths = [emitted["payload"],emitted["visual_build"]]
        artifacts = []
        for path in paths:
            data = (self.root/path).read_bytes()
            artifacts.append({"path":path,"sha256":R.P.digest(data),"bytes":len(data)})
        frozen = json.loads(read_utf8(self.root/emitted["visual_build"]))
        self.assertEqual(frozen["pins"]["payload"],artifacts[0])
        for key in ("bindings","fidelity"):
            self.assertEqual(frozen["pins"][key]["sha256"],self.spec[key]["sha256"])
        self.assertTrue(any(op["result"]=="compiled" for op in frozen["report"]["operations"]))
        actual = native.expected_state(before,json.loads(read_utf8(self.root/emitted["payload"])),own)
        self.assertEqual(actual["queryPresentations"]["data"]["1"]["query"],self.query)
        self.assertEqual(actual["queryPresentations"]["data"]["7"],before["queryPresentations"]["data"]["7"])
        self.assertEqual(actual["containers"][0]["children"],[])
        self.assertEqual(actual["queryPresentations"]["data"]["1"]["visConfig"]["chartType"],"kpi")
        self.scope.update(phase="candidate",candidate_sha256=gate.G._candidate_hash(artifacts,gate.P))
        self.spec.update(self.scope)
        self.spec["readback"] = self.pin("state",{**self.scope,"state":actual})
        self.spec["saved_audit"] = self.pin("audit",R.audit_saved_queries(self.root,self.spec,Runner()))
        self.refresh_observations()

        source_path = self.spec["capture"]["path"]
        self.pin("baseline",{"schema_version":1,"source_evidence":[source_path],
            "views":[{"id":"summary","title":"Summary","layout":"Repeated KPI","components":["total"],
                      "controls":[],"evidence":[source_path]}],"controls":[],"no_controls_evidence":[source_path],
            "deviations":[],"cases":[{"id":"open","action":"Open","controls":[],"persona":"viewer",
                      "state":{},"outputs":{"total":2},"evidence":[source_path]}]})
        base = gate.baseline(self.root,"baseline",visual=True)
        self.pin("observed-summary",{"total":2})
        self.pin("observations",{"schema_version":1,"baseline_sha256":base["baseline_sha256"],
            "candidate_sha256":self.scope["candidate_sha256"],"controls":[],
            "cases":[{"id":"open","persona":"viewer","state":{},"outputs":{"total":2},"evidence":["observed-summary"]}],
            "dashboard_render_specs":{"daily":"review-spec"}})

        def render_gate():
            self.pin("review-spec",self.spec)
            return gate.parity(self.root,"baseline","observations",self.scope["candidate_sha256"],frozen_artifacts=artifacts)
        result = render_gate()
        self.assertEqual(result["status"],"matched",result["findings"])
        self.assertEqual(result["visual_reviews"],{"daily":"verified"})
        self.assertFalse(result["native_verified"])
        changed = self.pin("blank.png",png(1280,True))
        self.spec["contexts"][0]["target"] = changed
        self.observations[0]["target_sha256"] = changed["sha256"]
        self.update_obs(0)
        held = render_gate()
        self.assertEqual(held["status"],"partial")
        self.assertEqual(held["cases"],[{"case_id":"open","status":"matched"}])
        self.assertEqual(held["findings"][0]["kind"],"dashboard_render_held")
        self.assertIn("sales/p1@1280:new_blank_region",held["findings"][0]["blockers"])

    def test_incomplete_repeated_placements_and_blank_chart_hold(self):
        pair = self.spec["contexts"][0]
        pair["target"] = self.pin("new.png",png(1280,True))
        obs = self.observations[0]
        obs["target_sha256"] = pair["target"]["sha256"]
        obs["tiles"].pop()
        self.update_obs(0)
        result = R.review(self.root,self.spec)
        self.assertEqual(result["status"],"held")
        self.assertIn("sales/p1@1280:new_blank_region",result["blockers"])
        self.assertIn("sales/p2@1280:render_missing",result["blockers"])

    def test_edited_fidelity_cannot_reduce_scope_or_publish_a_prior_revision(self):
        original = self.visual["placements"].pop()
        self.spec["fidelity"] = self.pin("fidelity",self.fidelity)
        with self.assertRaisesRegex(ValueError,"fidelity_changed_from_captured_settings"):
            R.review(self.root,self.spec)
        self.visual["placements"].append(original)
        self.spec["fidelity"] = self.pin("fidelity",self.fidelity)
        self.spec["target"] = {**self.spec["target"],"revision":"next"}
        with self.assertRaisesRegex(ValueError,"stale_or_wrong_target"):
            R.review(self.root,self.spec)

    def test_saved_helpers_errors_settings_fail_closed(self):
        self.audit["queries"].pop()
        self.audit["queries"][0]["query_sha256"] = R.digest({"fields":["orders.count"]})
        self.spec["saved_audit"] = self.pin("audit",self.audit)
        self.observations[0]["tiles"][0]["setting_evidence"] = {}
        self.update_obs(0)
        blockers = R.review(self.root,self.spec)["blockers"]
        self.assertIn("saved_query_unverified:7",blockers)
        self.assertIn("saved_query_unverified:1",blockers)
        self.assertTrue(any("setting_requires_review" in item for item in blockers))

    def test_observations_cannot_hide_wrong_persona_corrupt_png(self):
        self.observations[0]["target_context"]["persona"] = "other"
        self.update_obs(0)
        self.assertIn("render_context_mismatch",R.review(self.root,self.spec)["blockers"])
        self.observations[0]["target_context"]["persona"] = "viewer"
        bad = self.pin("broken.png",png(1280)[:-6])
        self.spec["contexts"][0]["target"] = bad
        self.observations[0]["target_sha256"] = bad["sha256"]
        self.update_obs(0)
        with self.assertRaises(ValueError):
            R.review(self.root,self.spec)

    def test_original_capture_replay_prevents_source_setting_omission(self):
        self.assertTrue(self.visual["settings"])
        self.visual["settings"].pop()
        self.spec["fidelity"] = self.pin("fidelity",self.fidelity)
        with self.assertRaisesRegex(ValueError,"fidelity_changed_from_captured_settings"):
            R.review(self.root,self.spec)

    def test_saved_request_export_carries_hidden_helper_query_and_never_executes(self):
        original_calls = len(self.runner.calls)
        packet = R.saved_query_requests(self.root,self.spec)
        self.assertIs(packet["executed"],False)
        self.assertEqual(len(self.runner.calls),original_calls)
        self.assertEqual([r["query"] for r in packet["requests"]],
                         [self.query,{"fields":["orders.total"]}])
        self.assertTrue(all(r["readback_sha256"] == self.spec["readback"]["sha256"] for r in packet["requests"]))
        linked = {**self.readback["state"]["queryPresentations"]["data"], "8":{"type":"linked"}}
        self.readback["state"]["queryPresentations"]["data"] = linked
        self.spec["readback"] = self.pin("state",self.readback)
        self.assertEqual(R.saved_query_requests(self.root,self.spec)["unresolved_linked_keys"],["8"])

    def test_matched_crop_without_interaction_or_numerical_evidence_cannot_close(self):
        self.engagement(linked_filters=True)
        self.assertIn("sales:FL-1:clear_parent:unverified",R.review(self.root,self.spec)["blockers"])
        qualification = json.loads(read_utf8(self.root/"qualification"))
        qualification["interactions"] = []
        for action in R.ACTIONS["FL-1"]:
            receipt = {**self.case_scope,"element_id":"sales","rule":"FL-1","action":action,"persona":"restricted",
                       "method":"native_interaction","expected":["allowed"],"observed":["allowed"],
                       "evidence":self.pin("record-"+action,b"returned child choices")}
            qualification["interactions"].append(self.pin("interaction-"+action,receipt))
        self.spec["qualification"] = self.pin("qualification",qualification)
        self.assertEqual(R.review(self.root,self.spec)["status"],"verified")
        data = json.loads(read_utf8(self.root/"data"))
        data["cases"][0]["observed"] = [2,5]
        qualification["data"]["evidence"] = self.pin("data",data)
        self.spec["qualification"] = self.pin("qualification",qualification)
        self.assertIn("data_unverified",R.review(self.root,self.spec)["blockers"])

    def test_an_accepted_platform_difference_is_scoped_and_keeps_numeric_gate(self):
        setting = next(row for row in self.visual["settings"] if row["path"] == "/element/title_hidden")
        rule, path = setting["rule_ids"][0], setting["path"]
        q = json.loads(read_utf8(self.root/"qualification"))
        difference = {"element_id":"sales","rule":rule,"path":path,"owner":"document owner","version":"observed renderer",
                      "effect":"duplicate title","workaround":"Use native header","evidence":self.pin("paired-evidence",b"pair digest record")}
        decision = {**difference, **self.case_scope,"schema_version":"dashboard-visual-decision.v1",
                    "decision":"accept","evidence_sha256":difference["evidence"]["sha256"]}
        difference["decision"] = self.pin("decision",decision)
        q["platform_limits"] = [difference]
        for n,observation in enumerate(self.observations):
            for tile in observation["tiles"]:
                tile["setting_checks"][path] = "accepted_difference"
                tile["rule_checks"][rule] = dict.fromkeys(self.visual["requirements"][rule],"accepted_difference")
            self.update_obs(n)
        self.spec["qualification"] = self.pin("qualification",q)
        result = R.review(self.root,self.spec)
        self.assertEqual(result["blockers"],[])
        self.assertEqual(len(result["platform_limits"]),1)
        self.assertIn("duplicate title",R.comparison_html(self.root,result,0))
        q["data"]["status"] = "mismatched"
        self.spec["qualification"] = self.pin("qualification",q)
        self.assertIn("data_unverified",R.review(self.root,self.spec)["blockers"])
        decision["phase"] = "candidate"
        difference["decision"] = self.pin("decision",decision)
        self.spec["qualification"] = self.pin("qualification",q)
        with self.assertRaisesRegex(ValueError,"stale_or_wrong_target"):
            R.review(self.root,self.spec)

    def test_an_old_matched_model_receipt_cannot_verify_another_saved_document(self):
        original = {"schema_version":"looker-parity-receipt.v1","capture_sha256":self.spec["capture"]["sha256"],
                    "dashboard_id":"daily","target":{"instance_url":self.scope["target"]["origin"],
                    "model_id":"model","branch_id":None},"status":"matched",
                    "cases":[{"element_id":"sales","binding_id":"q","status":"matched"}],"retirement_candidate":False}
        source = self.pin("model-parity",original)
        q = json.loads(read_utf8(self.root/"qualification"))
        q["data"] = {"status":"passed","evidence":source}
        self.spec["qualification"] = self.pin("qualification",q)
        held = R.review(self.root,self.spec)
        self.assertIn("data_unverified",held["blockers"])
        self.assertEqual(held["source_health"]["status"],"assessed")
        current = json.loads(read_utf8(self.root/"data"))
        current["source_parity_sha256"] = source["sha256"]
        for field in ("document_id","revision"):
            wrong = copy.deepcopy(current)
            wrong["target"][field] = "older"
            q["data"]["candidate_equivalence"] = self.pin("companion",wrong)
            self.spec["qualification"] = self.pin("qualification",q)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"stale_or_wrong_target"):
                R.review(self.root,self.spec)
        wrong_query = copy.deepcopy(current)
        wrong_query["cases"][0]["query_sha256"] = R.digest({"fields":["some.other_query"]})
        q["data"]["candidate_equivalence"] = self.pin("companion",wrong_query)
        self.spec["qualification"] = self.pin("qualification",q)
        with self.assertRaisesRegex(ValueError,"candidate_equivalence_query_mismatch"):
            R.review(self.root,self.spec)
        q["data"]["candidate_equivalence"] = self.pin("companion",current)
        self.spec["qualification"] = self.pin("qualification",q)
        self.assertEqual(R.review(self.root,self.spec)["status"],"verified")

    def test_source_health_distinguishes_access_and_stale(self):
        self.spec["source_parity"] = self.pin("source-parity",{
            "schema_version":"looker-parity-receipt.v1","capture_sha256":self.spec["capture"]["sha256"],
            "dashboard_id":"daily", "cases":[{"element_id":"sales","binding_id":"q","status":"inconclusive",
                "cause":"source_effective_access_differs"},{"element_id":"sales","binding_id":"q2","status":"inconclusive",
                "gaps":["stale_base_tables_rerun_both_in_last_loaded_window"]},
                {"element_id":"sales","binding_id":"prev","status":"inconclusive","cause":"target_effective_access_differs"},
                {"element_id":"not-scoped","binding_id":"unrelated","status":"source_broken"}],"retirement_candidate":False})
        result = R.review(self.root,self.spec)
        self.assertEqual([v["kind"] for v in result["source_health"]["cases"]],["access_requires_review","stale_source","previous_target_access"])
        self.assertFalse(result["source_health"]["retirement_authorized"])


if __name__ == "__main__":
    unittest.main()
