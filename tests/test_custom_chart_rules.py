"""Original dependency-free fixtures for calendar-day fidelity and scoped code-chart generation."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

BASE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('visual_for_chart_rules', BASE / 'skills/omni-bi-engineer/scripts/dashboard_visual_native.py')
VIS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(VIS)
C = VIS.CHART_RULES
FIELDS = {'activity.day':'DATE','activity.quantity':'number','activity.when':{'type':'timestamp','display_zone':'UTC'}}
VEGA = {'mark':'bar','encoding':{'x':{'type':'temporal','field':'activity.day'},
        'y':{'field':'activity.quantity','type':'quantitative'},'tooltip':[{'field':'activity.when','type':'temporal'}]}}


class RulesTest(unittest.TestCase):
    def test_looker_uses_projected_day_before_underlying_timestamp_and_keeps_source_lineage(self):
        key = "orders.created_at[date]"
        spec = {"mark":"bar","encoding":{"x":{"field":key,"type":"temporal"}}}
        fields = {key:{"type":"timestamp","display_zone":"UTC"}}
        def compile_x(looker):
            return C.prepare_config("vegalite",{"spec":spec},fields,"calendar",looker=looker)["spec"]["encoding"]["x"]
        self.assertEqual(compile_x(True)["field"],"oaa_date_0")
        self.assertEqual(compile_x(False)["field"],"oaa_instant_0")
        fields[key]["timeframe"] = "hour"
        with self.assertRaisesRegex(ValueError,"unverified"):
            compile_x(True)
        text = {"mark":"point","encoding":{"x":{"field":"day","type":"nominal"}}}
        for kind, expected in (("string","safe"), ({"type":"string","looker_type":"date"},"unsafe")):
            self.assertEqual(C.lint_chart("vegalite",text,{"day":kind},looker=True)["status"],expected)
        self.assertEqual(C.lint_chart("vegalite",text,{"day":{"type":"string","looker_type":"date"}})["status"],"safe")

    def test_looker_mixed_column_reads_and_existing_local_dates(self):
        def report(snippet,looker=True):
            return C.lint_chart("omni-custom-vis",{"module":C.JS_HELPERS+"\n"+snippet},{"day":"date"},looker=looker)
        mixed='const ok = oaaCalendarDate(row.day);\nconst bad = Date.parse(ctx.column("day")[0]);'
        self.assertEqual(report(mixed)["status"],"unsafe")
        self.assertEqual(report(mixed,False)["status"],"safe")
        for code in ('Date.parse("2026-08-14")','new Date(str)','Date.parse(ctx . column("day")[0])'):
            snippet = 'const ok = oaaCalendarDate(row.day);\n'+code
            self.assertEqual(report(snippet)["status"],"unsafe")
            with self.assertRaisesRegex(ValueError,'"line":2'):
                C.prepare_config("omni-custom-vis",{"module":snippet},{"day":"date"},"tile",looker=True)
        self.assertEqual(report('new Date(ctx.data[0]["day"])')["status"],"unsafe")
        self.assertEqual(report('oaaCalendarDate(ctx.column("day")[0])')["status"],"safe")
        self.assertEqual(report('oaaCalendarDate(row.day); const raw=ctx.column(key);')["status"],"unknown")
        local='const parts = String(row.day).split("-").map(Number); const d = new Date(parts[0], parts[1]-1, parts[2]);'
        self.assertEqual(report(local)["status"],"safe")
        self.assertEqual(report(local.replace("parts[1]-1","parts[1]"))["status"],"unsafe")
        self.assertEqual(report('new Date(String(row.day).replace(/-/g, "/"))')["status"],"safe")
        local='const s=String(row.day); const [y,m,d]=s.split("-").map(Number); return new Date(y,m-1,d);'
        self.assertEqual(report(local)["status"],"safe")
        self.assertEqual(report(local+" Date.parse(s);")["status"],"unsafe")
        self.assertEqual(report(local.replace("m-1","m+1"))["status"],"unsafe")
        with self.assertRaisesRegex(ValueError,"lint_failed"):
            C.prepare_config("omni-custom-vis",{"module":local},{"day":"date"},"chart",looker=True)
        self.assertEqual(report('String(row.day)')["status"],"unsafe")

    def test_looker_bound_types_preserve_date_and_enforce_zone(self):
        case = {"columns":[{"target":"day","type":"date"}]}
        binding = {"query_key":"sales","model_reference":"review","model_fields":{"day":"string"},
                   "code_chart":{"renderer":"vegalite","config":{"spec":{"mark":"point",
                                 "encoding":{"x":{"field":"day","type":"nominal"}}}}}}
        with self.assertRaisesRegex(ValueError,"lint_failed"):
            VIS.prepare_bound_chart(binding,case,["day"])
        cfg=C.prepare_config("vegalite",{"spec":VEGA},FIELDS,"orders",looker=True)
        cfg["spec"]["usermeta"]["timestamp_zones"]["activity.when"]="Asia/Tokyo"
        self.assertEqual(C.lint_chart("vegalite",cfg,FIELDS,looker=True)["status"],"unknown")
        self.assertEqual(C.lint_chart("vegalite",cfg,FIELDS)["status"],"safe")

    def test_looker_late_label_lint_at_build_and_in_nested_vega_audit(self):
        axis={'labelExpr':'timeFormat(datetime(year(datum.value),month(datum.value),date(datum.value) + 1), "%b %d")'}
        spec={'layer':[{'mark':'bar','encoding':{'x':{'field':'day','type':'temporal','axis':axis}}}]}
        fields={'day':'DATE'}
        with self.assertRaisesRegex(ValueError,'date.label_offset.*sales'):
            C.prepare_config("vegalite",spec,fields,"sales",looker=True)
        compiled=C.prepare_config("vegalite",spec,fields,"sales")
        self.assertEqual(C.lint_chart("vegalite",compiled,fields)["status"],"safe")
        error=C.lint_chart("vegalite",compiled,fields,looker=True)["findings"][0]
        self.assertEqual((error["code"],error["path"]),("date.label_offset","/layer/0/encoding/x/axis/labelExpr"))
        axis['labelExpr']='timeFormat(datum.value, "%b %d")'
        C.prepare_config("vegalite",spec,fields,"sales",looker=True)
        bad={'mark':'line','transform':[{'calculate':'\n toDate(datum["day"])','as':'wrong'}]}
        f=C.lint_chart("vegalite",bad,fields,source="sales",looker=True)["findings"][0]
        self.assertEqual((f["source"],f["line"],f["path"]),("sales",2,"/transform/0/calculate"))

    def test_looker_timestamp_needs_its_own_declared_zone(self):
        for zone in ("America/Chicago","UTC","Asia/Tokyo"):
            code='const label=oaaTimestampLabel(row.when, "'+zone+'");'
            fields={"when":{"type":"timestamp","display_zone":zone}}
            if zone=="Asia/Tokyo":
                with self.assertRaisesRegex(ValueError,"timestamp.unverified"):
                    C.prepare_config("omni-custom-vis",{"module":code},fields,"clock",looker=True)
            else:
                C.prepare_config("omni-custom-vis",{"module":code},fields,"clock",looker=True)
            C.prepare_config("omni-custom-vis",{"module":code},fields,"clock")

    def test_dates_and_instants_in_native_js_runtime(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Existing Node runtime unavailable')
        script = C.JS_HELPERS + r"""
const day = oaaCalendarDate;
const ymd = x => [x.getFullYear(),x.getMonth()+1,x.getDate(),x.getHours()].join("-");
for (const s of ["2026-08-14","2024-02-29","2026-03-08","2026-11-01"]) {
  const instant = new Date(s + "T00:00:00Z");
  for (const val of [s, instant, instant.getTime()]) {
    const expected = s.split("-").map(Number).join("-") + "-0";
    if (ymd(day(val)) !== expected) throw Error(s);
  }
}
for (const val of [null,undefined,NaN,false,true,"",{},[],new Date("invalid"),"02/29/2025",
                   "2025-02-29","2026-13-01","2026-01-01T23:30:00Z",1749486661,0.1]) {
  if(day(val) !== null) throw Error("accepted invalid DATE " + val);
}
const ts = oaaTimestamp("2026-08-14T23:30:00Z");
if (ts.toISOString() !== "2026-08-14T23:30:00.000Z") throw Error("lost instant");
if (oaaTimestamp("2026-08-14")!==null || oaaTimestamp(null)!==null) throw Error("missing instant");
if (!oaaTimestampLabel(ts,"America/Chicago").includes("18:30:00")) throw Error("wrong timestamp timezone");
if (!oaaTimestampLabel(ts,"UTC").includes("23:30:00")) throw Error("wrong timestamp timezone");
"""
        for zone in ('America/Chicago','Asia/Tokyo','UTC'):
            env = {k:v for k,v in os.environ.items() if k not in ('NODE_OPTIONS','NODE_PATH')}
            subprocess.run([node,'-e',script],env={**env,'TZ':zone},check=True,capture_output=True)

    def test_rewrites_data_channels_filters_tooltip_and_leaves_timestamp_an_instant(self):
        chart = copy.deepcopy(VEGA)
        chart['transform'] = [{'filter':{'field':'activity.day','valid':True}}]
        compiled = C.prepare_config('vegalite',{'spec':chart},FIELDS,'asset-key')
        output = compiled['spec']
        self.assertEqual(output['encoding']['x']['field'], output['transform'][0]['as'])
        self.assertEqual(output['encoding']['x']['type'],'temporal')
        self.assertEqual(output['encoding']['y']['field'],r'activity\.quantity')
        self.assertEqual(output['transform'][-1]['filter']['field'],output['encoding']['x']['field'])
        self.assertEqual(output['encoding']['tooltip'][0]['field'],output['transform'][2]['as'])
        self.assertIn('utcFormat',output['transform'][2]['calculate'])
        self.assertEqual(output['usermeta']['timestamp_zones'],{'activity.when':'UTC'})
        self.assertEqual(C.verified_marker('vegalite',compiled)['helper_version'],C.HELPER_VERSION)
        compiled['unknown']=42
        self.assertIsNone(C.verified_marker('vegalite',compiled))
        with self.assertRaisesRegex(ValueError,'qualified_zone'):
            C.prepare_config('vegalite',{'spec':chart},{**FIELDS,'activity.when':'TIMESTAMP'},'asset-key')

    def test_unsafe_cast_unqualified_metadata_and_nominal_dates_reported(self):
        fields={'event.day':{'type':'timestamp','timeframe':'[date]'}}
        for expr in ('toDate(datum["event.day"])','timeFormat(datum["event.day"],"%x")'):
            spec={'transform':[{'calculate':expr,'as':'shift'}],'mark':'line',
                  'encoding':{'x':{'field':'shift','type':'nominal'}}}
            result=C.lint_chart('vegalite',{'spec':json.dumps(spec)},fields,source='doc/key')
            self.assertEqual(result['status'],'unsafe')
            self.assertEqual(result['findings'][0]['source'],'doc/key')
            self.assertIn('/transform/0',result['findings'][0]['path'])
            with self.assertRaisesRegex(ValueError,'lint_failed'):
                C.prepare_config('vegalite',{'spec':spec},fields,'doc/key')
        bad={'mark':'point','encoding':{'x':{'field':'event.day','timeUnit':'yearmonthdate','type':'temporal'}}}
        self.assertEqual(C.lint_chart('vegalite',bad,fields)['findings'][0]['code'],'date.unsafe_timeunit')
        self.assertEqual(C.lint_chart('vegalite',bad,{})['status'],'unknown')

    def test_js_lint_tracks_aliases_and_opaque_user_code(self):
        fields={'day':'date'}
        good = 'const result = oaaCalendarDate(r["day"]);'
        obj=C.prepare_config('omni-custom-vis',{'module':good,'manifest':{'key':'value'}},fields,'source-file')
        self.assertEqual(C.lint_chart('omni-custom-vis',obj,fields)['status'],'safe')
        bad = 'const raw = r.day;\nconst wrong = new Date(raw);'
        report=C.lint_chart('omni-custom-vis',{'module':bad},fields,source='module.js')
        self.assertEqual(report['status'],'unsafe')
        self.assertEqual(report['findings'][0]['line'],2)
        opaque=C.lint_chart('omni-custom-vis',{'module':'return rows[fieldName]'},fields)
        self.assertEqual(opaque['status'],'unknown')
        with self.assertRaisesRegex(ValueError,'lint_failed'):
            C.prepare_config('omni-custom-vis',{'module':good+'\n'+bad},fields,'source')

    def test_fold_palette_axes_and_explicit_renderer_limits(self):
        fields={'a.b':'number','c.d':'number','s0':'number'}
        spec={'mark':'bar','transform':[{'fold':['a.b','c.d']}],'encoding':{
            'x':{'field':'key','type':'nominal'},
            'y':{'field':'value','type':'quantitative','axis':{'title':'Revenue','titleAngle':270,'format':'$,.2f'}}}}
        output=C.prepare_config('vegalite',{'spec':spec},fields,'tile')['spec']
        fold=next(t['fold'] for t in output['transform'] if 'fold' in t)
        self.assertEqual(fold,['s1','s2'])
        self.assertIn('a.b',output['transform'][-1]['calculate'])
        axis=output['layer'][0]['encoding']['y']['axis']
        self.assertNotIn('titleAngle',axis)
        self.assertEqual(axis['labelExpr'],'"$" + format(datum.value, ",.2f")')
        self.assertEqual(output['layer'][1]['mark'],{'type':'text','angle':270})
        self.assertEqual(output['layer'][1]['encoding']['text']['value'],'Revenue')

    def build(self,code,protected=(), *, source_type='scatter', features=None):
        query={'fields':list(FIELDS)}
        state={'containers':[{'instanceKey':'node','metadata':{'attachedQueryKey':'key'}}],
               'queryPresentations':{'data':{'key':{'type':'query','query':query}}}}
        placement={'element_id':'e','layout_id':'l','placement_id':'p','query_key':'key','container_key':'node',
                   'series_fields':['activity.quantity'],'category_field':'activity.day','code_chart':code,
                   'model_fields':FIELDS,'model_reference':'topic-capture'}
        bindings={'schema_version':'dashboard-native-bindings.v1','dashboard_id':'source','capture_sha256':'a'*64,
                  'placements':[placement]}
        op={'rule_id':'CH-1','scope':'presentation','property':'chart.type','value':source_type}
        if features is None:
            features={'trend_lines/0/regression_type':'polynomial'}
        settings=[{'path':'/components/bound/query/vis_config/'+key,'value':val,'effective':True}
                  for key,val in {'type':source_type,**features}.items()]
        fidelity={**bindings,'schema_version':'looker-dashboard-fidelity.v1','assets':[{'element_id':'e',
            'visual_parity':{'schema_version':'looker-visual-presentation.v1','placements':[placement],'operations':[op],'settings':settings}}]}
        own={'query_keys':['key'],'container_keys':['node']}
        return VIS.compile_visual(fidelity,bindings,own,state,lambda items:{i['instanceKey']:i for i in items},
                                  protected_query_keys=protected)

    def test_normal_compiler_native_first_and_owned_exceptions(self):
        request={'need':'scatter','native_sufficient':True}
        payload,report=self.build(request)
        self.assertEqual(payload['queryPresentations']['data']['key']['visConfig']['visConfig']['visType'],'basic')
        self.assertFalse(report['generated_custom_keys'])
        request.update(need='specialized_scatter',native_sufficient=False,native_capability='Native scatter layering',
                       reason='Source has an independently scaled inset',interaction_tradeoff='Requires explicit drill affordance',
                       renderer='vegalite',chart_type='custom',config={'spec':VEGA})
        payload,report=self.build(request)
        self.assertEqual(payload['queryPresentations']['data']['key']['visConfig']['visConfig']['visType'],'vegalite')
        self.assertEqual(report['generated_custom_keys'],['key'])
        self.assertEqual(report['code_chart_reasons']['key']['need'],'specialized_scatter')
        self.assertEqual(report['code_chart_reasons']['key']['pivot_input'],'long')
        self.assertIn('legend', report['code_chart_reasons']['key']['legend_behavior'])
        payload,report=self.build(request,['key'])
        self.assertEqual(payload,{})
        self.assertEqual(report['operations'][0]['result'],'externally_managed_preserved')
        request['reason']=''
        with self.assertRaisesRegex(ValueError,'unqualified_native_exception'):
            self.build(request)

    def test_source_features_control_each_looker_exception(self):
        code={'native_sufficient':False,'reason':'Owner requests custom','native_capability':'Reviewed native chart',
              'interaction_tradeoff':'Drill differs','renderer':'vegalite','chart_type':'custom','config':{'spec':VEGA}}
        for source_type,need,features,renderer in [
                ('single_value','progress',{'comparison_type':'progress_percentage'},'omni-kpi'),
                ('column','stacked_panes',{'stacking':'normal'},'basic'),
                ('scatter','specialized_scatter',{},'basic'),('bar','gauge',{},'basic')]:
            with self.subTest(source_type=source_type):
                payload,report=self.build({**code,'need':need},source_type=source_type,features=features)
                tile=payload['queryPresentations']['data']['key']
                self.assertEqual(tile['visConfig']['visConfig']['visType'],renderer)
                self.assertFalse(report['generated_custom_keys'])
                self.assertIsNone(report['renderer_decisions'][0]['custom_exception'])
        axes={'y_axes/'+str(i)+'/series/0/id':'series'+str(i) for i in range(3)}
        _,report=self.build({**code,'need':'additional_axes','axis_count':3},source_type='column',features=axes)
        self.assertEqual(len(report['code_chart_reasons']['key']['source_paths']),3)
        with self.assertRaisesRegex(ValueError,'review_captured_additional_axes'):
            self.build({**code,'need':'additional_axes','axis_count':2},source_type='column',features=axes)

    def test_operator_create_checks_the_actual_body_and_bound_types(self):
        request = {'need':'specialized_scatter','native_sufficient':False,'native_capability':'Native scatter',
                   'reason':'Per-layer scales','interaction_tradeoff':'Provide a substitute drill',
                   'renderer':'vegalite','chart_type':'custom','config':{'spec':VEGA}}
        body,_ = self.build(request)
        binding = {'key':{'model_reference':'qualified-model','model_fields':FIELDS,'source_type':'scatter','code_chart':request}}
        self.assertEqual(C.validate_dashboard_candidate(body,binding)['status'],'ready_for_render_check')
        late = copy.deepcopy(body)
        changed = late['queryPresentations']['data']['key']['visConfig']['visConfig']
        changed['config']['spec']['encoding']['x']['axis']={'labelExpr':'date(datum.value)+1'}
        changed['config'] = C.stamp_config(changed['config'])
        self.assertEqual(C.validate_dashboard_candidate(late,binding,looker=True)['status'],'blocked')
        self.assertEqual(C.validate_dashboard_candidate(late,binding)['status'],'ready_for_render_check')
        self.assertEqual(C.validate_dashboard_candidate(body,{})['status'],'blocked')
        self.assertEqual(C.validate_dashboard_candidate(body,{**binding,'stray':binding['key']})['status'],'blocked')
        inner = body['queryPresentations']['data']['key']['visConfig']['visConfig']['config']
        inner['spec']['transform'][0]['calculate'] = 'toDate(datum["activity.day"])'
        inner.update(C.stamp_config(inner))
        receipt = C.validate_dashboard_candidate(body,binding)
        self.assertEqual(receipt['checks']['key']['status'],'unsafe')
        self.assertEqual(receipt['status'],'blocked')
        self.assertFalse(receipt['publication_authorized'])


if __name__ == '__main__':
    unittest.main()
