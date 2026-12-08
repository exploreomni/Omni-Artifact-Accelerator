"""The optional placement exchange uses candidates as proposals and exact observations as evidence."""
import copy
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import unittest


_fixture_spec = importlib.util.spec_from_file_location("cowork_fixture", Path(__file__).with_name("test_cowork.py"))
fixture = importlib.util.module_from_spec(_fixture_spec)
_fixture_spec.loader.exec_module(fixture)
cowork, ap = fixture.cowork, fixture.ap


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.CoworkTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.root = self.fx.root
        self.target = {"instance_url":"https://example.test","model_id":"shared","branch_id":"dev"}
        self.context = {"base_url":self.target["instance_url"], "model_id":"shared", "branch_id":"dev",
                        "workbook_model_id":None, "model_version_id":"v2", "principal_id":"analyst"}
        self.spec = self.fx.request_spec
        self.spec["route"] = "omni_semantic_reconstruction"
        self.req = self.spec["requirements"][0]
        self.req["expected_cases"][0]["expected"] = 0
        self.p = {"scope":"shared","kind":"field","owner":"model-team","target":self.target,
                  "baseline_revision":"v1","topics":["orders"],"native_candidates":["orders.revenue"],"grain":"order",
                  "access_cases":[{"case_id":"restricted","persona":"limited","expected":"denied"}],
                  "definition":{"field_id":"orders.revenue"}}
        self.req["semantic_placement"] = self.p
        self.native = {"aggregate_type":"sum","sql":"${orders.amount}"}
        self.review = copy.deepcopy(self.fx.review)
        self.sha = ap.digest(ap.canonical(self.native))
        self.review["dictionary"][0].update(definition_sha256=self.sha, selected_for_query=True)
        self.review["metrics"][0]["definition_sha256"] = self.sha

    def request(self):
        self.request_path = self.fx.request()
        self.exchange = self.spec["request_id"]
        self.request_hash = json.loads(self.request_path.read_text())["sha256"]

    def resolution(self):
        ans = {k:self.p[k] for k in ("target","scope","kind","owner","definition","baseline_revision")}
        ans.update(action="change_proposed", candidate_revision="v2", candidate_model_sha256="3"*64,
                   authored_path="orders.view" if self.p["kind"]=="field" else "relationships.yaml",
                   definition_sha256=self.sha, impact={"topics":["orders"],"frontend_asset_ids":["revenue-screen"],
                   "summary":"Review the revenue card."}, validation_refs=["audit/validation.json"])
        if self.p["scope"]=="topic":
            ans["authored_path"]="orders.topic"
        return ans

    def select(self):
        resolutions = self.fx.resolutions(self.request_path)
        self.answer = self.resolution()
        resolutions["requirements"][0]["semantic_placement"]=self.answer
        for req in self.spec["requirements"][1:]:
            resolutions["requirements"].append({"id":req["id"], "status":"unresolved", "explanation":"Evidence pending."})
        response = self.fx.response(self.request_path, self.fx.write_review("candidate.json",self.review), resolutions)
        received = self.fx.receive(self.request_path,response)
        self.assertFalse(received["working_baseline_changed"])
        self.assertFalse(received["impact"]["placement_dependencies"]["ready_assets"])
        cowork.select(self.root,self.exchange)

    def pin(self, name, value):
        path = self.root / "inputs" / (name + ".json")
        path.write_text(json.dumps(value))
        return {"path":path.relative_to(self.root).as_posix(),"sha256":ap.digest(path.read_bytes())}

    def record(self,kind, **data):
        entry={"kind":kind,"request_sha256":self.request_hash,"requirement_id":self.req["id"],
               "target":self.target,"candidate_revision":self.context["model_version_id"],"candidate_model_sha256":"3"*64,
               "principal_id":"analyst","workbook_model_id":None,"source_ref":"capture/fixture",**data}
        if kind=="placement_readback":
            return entry
        field="accounts.id" if self.p["kind"]=="relationship" else self.p["definition"]["field_id"]
        query={"table":"orders","fields":[field,"orders.id"],"join_paths_from_topic_name":"orders"}
        query_ref=kind+"-"+str(getattr(self,"trial_count",0))
        self.trial_count=getattr(self,"trial_count",0)+1
        scope={"query_ref":query_ref,"context":{**self.context,"principal_id":entry["principal_id"]},
               "topic":"orders","effective_model_id":"dev","query_sha256":ap.digest(ap.canonical(query))}
        if kind=="placement_access" and data["observed"]=="denied":
            raw={"kind":"omni_topic_trial_error","status_code":403,"error":"permission denied",**scope}
        else:
            rows=[{field:data.get("observed",0),"orders.id":1}]
            if kind=="placement_grain" and data["row_count"]!=data["distinct_key_count"]:
                rows*=2
            raw={"kind":"omni_topic_trial_result","status":"complete","columns":query["fields"],"rows":rows,**scope}
        entry.update(query_ref=query_ref,query=query,result=self.pin(query_ref,raw))
        if kind=="placement_grain":
            entry["key_fields"]=["orders.id"]
        if kind=="placement_result":
            entry["result_field"]=field
        return entry

    def observations(self):
        path = self.answer["authored_path"]
        body={"measures":{"revenue":self.native}} if self.p["kind"]=="field" else {"relationships":[self.native]}
        if self.p["scope"]=="topic" and self.p["kind"]=="field":
            body={"views":{"orders":body}}
        self.raw = self.record("placement_readback",authored_path=path,scope=self.p["scope"],layer="extension",
                               topic="orders",file_content=body,view_names={path:"orders"},role="billing")
        evidence = {"readback":self.pin("readback",self.raw), "topics":{"orders":{
            "grain":self.pin("grain",self.record("placement_grain",topic="orders",grain="order",row_count=9,distinct_key_count=9)),
            "cases":{"refund":self.pin("result",self.record("placement_result",topic="orders",case_id="refund",observed=0))},
            "access":{"restricted":self.pin("access",self.record("placement_access",topic="orders",case_id="restricted",
                                                                 principal_id="limited",observed="denied"))}}}}
        models={"shared":{"id":"shared","modelKind":"SHARED","connectionId":"warehouse"},
                "dev":{"id":"dev","modelKind":"BRANCH","baseModelId":"shared","modelVersionId":self.context["model_version_id"]}}
        identities={p:self.pin("identity-"+p,{"keyScope":"user","user":{"membershipId":p}}) for p in ["analyst","limited"]}
        self.manifest={"models":self.pin("models",models),"identities":identities,"observed_at":"2020-01-01T00:00:00Z",
                       "schema_version":1,"kind":"semantic_placement_observations","context":self.context,
                       "model_candidate_sha256":"3"*64,"request_sha256":self.request_hash,
                       "requirements":{self.req["id"]:evidence}}
        return self.pin("manifest",self.manifest)

    def live(self, fields, pin, *, topic="orders", name="renamed-card", scope=None):
        return cowork.require_live_placement(self.root,self.exchange,scope or self.context,
                                             [{"consumer_id":name,"topic":topic,"fields":fields}],pin)

    def test_identical_requests_reuse_and_group_without_collapsing_requirements(self):
        other=copy.deepcopy(self.req)
        other.update(id="other-team-check",frontend_asset_ids=["other-card"])
        self.spec["requirements"].append(other)
        self.request()
        packet=json.loads(self.request_path.read_text())
        self.assertEqual(packet["semantic_placement_groups"][0]["frontend_asset_ids"],["other-card","revenue-screen"])
        self.assertCountEqual(packet["semantic_placement_groups"][0]["requirements"],[self.req["id"],other["id"]])
        out=cowork.create_request(self.root,packet["spec_path"],["contracts/metrics.json"])
        self.assertEqual((out["status"],out["sha256"]),("request_reused",packet["sha256"]))
        self.p["grain"]="line"
        with self.assertRaisesRegex(ValueError,"already names different inputs"):
            self.fx.request()

    def test_typed_response_may_release_independent_assets_only_after_native_checks(self):
        other=copy.deepcopy(self.req)
        other.update(id="margin",frontend_asset_ids=["margin-card"])
        other["semantic_placement"]["definition"]={"field_id":"orders.margin"}
        self.spec["requirements"].append(other)
        self.request()
        self.select()
        pin=self.observations()
        result=cowork.verify_placement(self.root,self.exchange,pin["path"])
        self.assertEqual(result["ready_assets"],["revenue-screen"])
        self.assertEqual(result["held_requirements"],{"margin":"unresolved"})
        self.live(["orders.revenue"],pin)
        self.live(["people.count"],None,topic="people")
        with self.assertRaisesRegex(ValueError,"margin"):
            self.live(["orders.margin"],pin)
        with self.assertRaisesRegex(ValueError,"observation_pin_required"):
            self.live(["orders.revenue"],None)
        with self.assertRaisesRegex(ValueError,"live target context changed"):
            self.live(["orders.revenue"],pin,scope={**self.context,"principal_id":"other"})
        (self.root/"inputs/result.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"evidence required"):
            self.live(["orders.revenue"],pin)

    def test_independent_values_grain_access_and_native_definition_must_match(self):
        self.request()
        self.select()
        self.observations()
        evidence=self.manifest["requirements"][self.req["id"]]
        original=copy.deepcopy(evidence)
        for name,content in [
            ("readback",{**self.raw,"file_content":{"measures":{"revenue":{"aggregate_type":"count"}}}}),
            ("grain",self.record("placement_grain",topic="orders",grain="order",row_count=10,distinct_key_count=9)),
            ("cases",self.record("placement_result",topic="orders",case_id="refund",observed=False)),
            ("access",self.record("placement_access",topic="orders",case_id="restricted",principal_id="analyst",observed="denied"))]:
            with self.subTest(name=name):
                evidence.clear()
                evidence.update(copy.deepcopy(original))
                pin=self.pin("alternate",content)
                if name=="readback":
                    evidence["readback"]=pin
                elif name=="grain":
                    evidence["topics"]["orders"][name]=pin
                else:
                    key=next(iter(evidence["topics"]["orders"][name]))
                    evidence["topics"]["orders"][name][key]=pin
                with self.assertRaisesRegex(ValueError,"evidence required"):
                    self.live(["orders.revenue"],self.pin("manifest",self.manifest))

    def test_unbound_numeric_expectation_stays_held(self):
        self.req["expected_cases"][0].pop("expected")
        self.request()
        self.select()
        result=cowork.verify_placement(self.root,self.exchange,self.observations()["path"])
        self.assertIn("case_or_access",result["held_requirements"][self.req["id"]])

    def test_shared_relationship_checks_role_endpoints_cardinality_and_predicate(self):
        self.p.update(kind="relationship",definition={"role":"billing","from_view":"orders","to_view":"accounts",
                "predicate":"${orders.account_id} = ${accounts.id}","join_type":"left_outer","cardinality":"many_to_one"})
        self.native={"join_from_view":"orders","join_to_view":"accounts","on_sql":self.p["definition"]["predicate"],
                     "join_type":"left_outer","relationship_type":"many_to_one"}
        self.sha=ap.digest(ap.canonical(self.native))
        self.request()
        self.select()
        pin=self.observations()
        self.live(["accounts.id"],pin)
        self.live(["orders.unrelated"],None)
        with self.assertRaisesRegex(ValueError,"pin_required"):
            self.live(["accounts.id"],None)
        self.raw["file_content"]["relationships"][0]["relationship_type"]="many_to_many"
        evidence=self.manifest["requirements"][self.req["id"]]
        evidence["readback"]=self.pin("new-readback",self.raw)
        with self.assertRaisesRegex(ValueError,"evidence required"):
            self.live(["orders.revenue","accounts.id"],self.pin("manifest",self.manifest))

    def test_topic_scoped_return_rejects_shared_file_and_respects_unaffected_topic(self):
        self.p["scope"]="topic"
        with self.assertRaisesRegex(ValueError,"exception_reason_required"):
            self.fx.request()
        self.p["exception_reason"]="This screen uses its own definition of refunded orders."
        self.request()
        bad=self.resolution()
        bad["authored_path"]="orders.view"
        resolutions=self.fx.resolutions(self.request_path)
        resolutions["requirements"][0]["semantic_placement"]=bad
        with self.assertRaisesRegex(ValueError,"authored_path"):
            self.fx.response(self.request_path, self.fx.write_review("bad.json",self.review), resolutions)
        self.select()
        pin=self.observations()
        self.live(["orders.revenue"],pin)
        self.live(["orders.revenue"],None,topic="other")

    def test_business_meaning_participates_in_grouping_and_readback(self):
        self.p["definition"]["semantics"]={"field":"orders.amount","aggregate_type":"count"}
        other=copy.deepcopy(self.req)
        other["id"]="incompatible-sum"
        other["semantic_placement"]["definition"]["semantics"]["aggregate_type"]="sum"
        self.spec["requirements"].append(other)
        self.request()
        self.assertEqual(len(json.loads(self.request_path.read_text())["semantic_placement_groups"]),2)
        self.select()
        res=cowork.verify_placement(self.root,self.exchange,self.observations()["path"])
        self.assertIn("semantics_differ",res["held_requirements"][self.req["id"]])

    def test_native_inverse_map_and_model_revision_are_checked(self):
        self.request()
        self.select()
        self.observations()
        self.raw["view_names"]={"orders":"orders.view"}
        self.manifest["requirements"][self.req["id"]]["readback"]=self.pin("inverse-readback",self.raw)
        self.live(["orders.revenue"],self.pin("manifest",self.manifest))
        self.manifest["valid_until"]="2021-01-01T00:00:00Z"
        with self.assertRaisesRegex(ValueError,"observation_expired"):
            self.live(["orders.revenue"],self.pin("manifest",self.manifest))
        del self.manifest["valid_until"]
        models=json.loads((self.root/"inputs/models.json").read_text())
        models["dev"]["modelVersionId"]="foreign"
        self.manifest["models"]=self.pin("stale-models",models)
        with self.assertRaisesRegex(ValueError,"model_version_not_observed"):
            self.live(["orders.revenue"],self.pin("manifest",self.manifest))

    def test_reopen_only_the_exact_recorded_windows_catalog_pointer(self):
        del self.req["semantic_placement"]
        self.request()
        self.fx.receive(self.request_path,self.fx.response(self.request_path))
        selected=cowork.select(self.root,self.exchange)
        path=selected["catalog_path"]
        self.assertEqual(PureWindowsPath(path).as_posix(),path)
        obj=ap.load_project(self.root)[1]
        legacy=str(PureWindowsPath(path))
        obj["dma_import"]["catalog_path"]=legacy
        source=next(row for row in obj["sources"] if row["id"]=="dma-catalog-"+self.exchange)
        source["path"]=legacy
        ap.write_json(self.root/"project.json",obj,replace=True)
        self.live(["orders.id"],None)
        source_pin=ap.routing_helper("dma_topics").current(self.root,obj,ap)[1]
        self.assertEqual(source_pin,{"path":path,"sha256":source["sha256"]})
        with self.assertRaisesRegex(ValueError,"path mismatch"):
            cowork.selected_catalog_path({"dma_import":{**obj["dma_import"],"catalog_path":"../other/catalog.json"}})
        source["sha256"]="f"*64
        ap.write_json(self.root/"project.json",obj,replace=True)
        with self.assertRaisesRegex(ValueError,"registered input changed|registration changed"):
            self.live(["orders.id"],None)

    def test_renamed_filter_and_sort_fields_preserve_placement_dependency(self):
        self.request()
        self.select()
        topics=ap.routing_helper("dma_topics")
        for extra in [{"sorts":[{"column_name":"orders.revenue","sort_descending":True}]},
                      {"filters":{"orders.revenue":{"kind":"EQUALS","type":"number","values":[0]}}}]:
            tile={"type":"query","topicName":"orders","query":{"table":"orders","fields":["orders.id"],**extra}}
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError,"observation_pin_required"):
                self.live(topics.tile_fields(tile),None)

    def test_historical_governed_field_survives_unrelated_delta_until_carried_forward(self):
        original=copy.deepcopy(self.spec)
        self.request()
        self.select()
        first_exchange=self.exchange
        first_unsafe=self.observations()
        raw=json.loads((self.root/"inputs/grain.json").read_text())
        raw_result=json.loads((self.root/raw["result"]["path"]).read_text())
        raw_result["rows"] *= 2
        raw["result"]=self.pin("fanout-result",raw_result)
        self.manifest["requirements"][self.req["id"]]["topics"]["orders"]["grain"]=self.pin("grain-fanout",raw)
        first_unsafe=self.pin("manifest",self.manifest)
        with self.assertRaisesRegex(ValueError,"evidence required"):
            self.live(["orders.revenue"],first_unsafe)
        untyped=copy.deepcopy(self.spec)
        untyped.update(request_id="unrelated-delta")
        del untyped["requirements"][0]["semantic_placement"]
        self.exchange=untyped["request_id"]
        path=self.fx.request(untyped)
        response=self.fx.response(path, self.fx.write_review("delta.json",self.review),name="delta")
        self.fx.receive(path,response)
        cowork.select(self.root,self.exchange)
        self.live(["people.count"],None,topic="people")
        with self.assertRaisesRegex(ValueError,"carry forward.*"+first_exchange):
            self.live(["orders.revenue"],first_unsafe)
        self.assertIn(first_exchange+"/"+self.req["id"],cowork.verify_placement(self.root,self.exchange,None)["held_requirements"])
        self.spec.clear()
        self.spec.update(original)
        self.spec["request_id"]="requalified"
        self.req=self.spec["requirements"][0]
        self.p=self.req["semantic_placement"]
        self.p["baseline_revision"]="v2"
        self.request()
        resolutions=self.fx.resolutions(self.request_path)
        self.answer=self.resolution()
        self.answer.update(action="reused",candidate_revision="v3")
        resolutions["requirements"][0]["semantic_placement"]=self.answer
        response=self.fx.response(self.request_path,self.fx.write_review("next.json",self.review),resolutions,name="next")
        self.fx.receive(self.request_path,response)
        cowork.select(self.root,self.exchange)
        with self.assertRaisesRegex(ValueError,"wrong_request"):
            self.live(["orders.revenue"],first_unsafe)
        self.context["model_version_id"]="v3"
        pin=self.observations()
        self.live(["orders.revenue"],pin)
        self.assertEqual(cowork.verify_placement(self.root,self.exchange,pin["path"])["held_requirements"],{})

    def test_legacy_selected_exchange_without_placement_continues(self):
        del self.req["semantic_placement"]
        self.request()
        self.fx.receive(self.request_path,self.fx.response(self.request_path))
        cowork.select(self.root,self.exchange)
        self.live(["orders.revenue"],None)
        self.assertEqual(cowork.verify_placement(self.root,self.exchange,None)["status"],"no_placement_requested")
