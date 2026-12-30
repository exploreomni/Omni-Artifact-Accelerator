"""Local, public entrypoint and scoped-host contracts with original synthetic data."""
import copy
import importlib.util
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

fixture_spec=importlib.util.spec_from_file_location('parity_capture_fixture', Path(__file__).with_name('test_looker_capture.py'))
fixtures=importlib.util.module_from_spec(fixture_spec)
fixture_spec.loader.exec_module(fixtures)
C,F,NOW,ROOT,ACCESS=(fixtures.C,fixtures.F,fixtures.NOW,fixtures.ROOT,fixtures.ACCESS)
Transport,dashboard,query,reply,request=(fixtures.Transport,fixtures.dashboard,fixtures.query,fixtures.reply,fixtures.request)

SCRIPT=ROOT/'skills/omni-artifact-translator/scripts/looker_parity.py'
spec=importlib.util.spec_from_file_location('parity_example_tests',SCRIPT)
A=importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
M,R=A.M,A.R
pre_spec=importlib.util.spec_from_file_location('preflight_parity_fixture',ROOT/'skills/omni-artifact-accelerator/scripts/migration_preflight.py')
PF=importlib.util.module_from_spec(pre_spec)
pre_spec.loader.exec_module(PF)


class Scoped(Transport):
    def __call__(self, method, url, token, body, maximum, timeout):
        path=urlsplit(url).path
        if path.endswith('/run/sql'):
            return 200,{'content-type':'text/plain'},b'SELECT catalog_item, quantity FROM reviewed_fixture'
        if '/dashboards/' in path and '/render_tasks/' not in path:
            d=dashboard()
            for e in d['dashboard_elements']:
                e['listen']={'Site':'stock.site'}
            return reply(d)
        if '/queries/' in path and '/run/' not in path:
            q=query(path.rsplit('/',1)[1])
            for k in ('limit','sorts','pivots','dynamic_fields','total','row_total'):
                q.pop(k,None)
            if getattr(self,'pivot',False) and q['id']=='q-trend':
                q['pivots']=['stock.site']
                q['dynamic_fields']=[{'table_calculation':'lag_units',
                                      'expression':'pivot_offset('+chr(36)+'{stock.available}, -1)'}]
            return reply(q)
        return super().__call__(method,url,token,body,maximum,timeout)


class Reads:
    def __init__(self, preflight):
        self.pre=preflight
        self.calls=[]
        self.allowed=True
        self.reserved=set()
    def authorize(self, auth):
        self.auth=auth
        return self.allowed
    def reserve(self, key, auth):
        if key in self.reserved:
            return False
        self.reserved.add(key)
        return True
    def request(self, side, method, path, body):
        self.calls.append((side,method,path,body))
        if path.endswith('/sql_queries'):
            return 200,b'{"slug":"chosen"}'
        if side=='source':
            return 200,b'Site,Qty\nBay,1\nBay,1\nRidge,2\n'
        return 200,b'Location,Count\nRidge,2.001\nBay,1\nBay,1\n'
    def observe(self,side,auth,file):
        identity={k:auth['target'][k] for k in ('instance_url','model_id','branch_id')} if side=='target' else {
            'instance_url':auth['source_instance'],'observed_user_id':auth['source_user_id']}
        return {**identity,'model_revision':'fixture-main-revision','raw_row_count':3,'effective_row_limit':None,'completeness_reference':'independent unbounded fixture count','principal_ref':self.pre['principals'][side]['principal_ref'],'scope_sha256':F.sha(self.pre['access_scopes']),
                'filters_observed':True,'watermark':'same snapshot','timezone':'UTC','complete':True,'at_limit':False,
                'request_sha256':auth['target_request_sha256'] if side=='target' else auth['compiled_sql_sha256'],
                'observation_reference':'original synthetic scope and workload observation'}


class Parity(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.transport=Scoped()
        req=request(); req.update(queries=[],renders=[],expected_manifest={'reference':'fixture','completeness':'partial','objects':[]})
        cap=C.capture(req,self.root/'source',token=ACCESS,transport=self.transport,now=NOW,allow_source_read=True)
        self.assertEqual(cap['status'],'complete',cap['capture']['gaps'])
        self.cap=cap['capture']
        self.capfile=Path(cap['output'])
    def pin(self,path):
        return {'path':path.relative_to(self.root).as_posix(),'sha256':F.raw_sha(path.read_bytes())}
    def file(self,name,obj):
        p=self.root/name
        p.write_bytes(F.encoded(obj))
        return self.pin(p)
    def mapping(self):
        r=A.plan(self.cap,['tile-trend'])['cases'][0]
        self.assertIsNone(r['reason'])
        compiled=C.capture(r['compile_request'],self.root/'compile',token=ACCESS,transport=self.transport,now=NOW,
                           allow_source_read=True,allow_source_compile=True)
        self.assertEqual(compiled['status'],'complete',compiled['capture']['gaps'])
        target={'instance_url':'https://target.example.invalid','model_id':'reviewed-model','topic':'catalog','table':'catalog','branch_id':None}
        self.intake={'schema':'migration-preflight-request.v1','source_mode':'retained_capture',
                     'source_capture_sha256':self.pin(self.capfile)['sha256'],
                     'source_origin':self.cap['request']['source_instance'],'target_origin':target['instance_url'],
                     'target_model_id':target['model_id'],
                     'access_mappings':[{'key':'site','source':'section','target':'area'}]}
        for side,attr,name in [('source','section','reviewed-viewer'),('target','area','subject-b')]:
            self.intake[side]={'principal_ref':name,'evidence_ref':'fixture identity '+side,'groups':['g'],
                     'attributes':{attr:{'visible_members':['one','two'],'value':'two areas','predicate':'fixture access '+side,'complete':True}}}
        self.intake['source']['origin']=self.cap['request']['source_instance']
        self.intake['target'].update(origin=target['instance_url'],model_id=target['model_id'])
        pre=PF.assess(self.intake,{})
        self.assertTrue(pre['parity_ready'],pre['findings'])
        self.host=Reads(pre)
        self.key=r['binding_id']
        def profile(headers,names):
            return {'format':'csv','headers':headers,'columns':[{'ordinal':i,'field':n} for i,n in enumerate(names)],'null_token':None}
        item={'compilation':self.pin(Path(compiled['output'])), 'profiles':{'source':profile(['Site','Qty'],['site','qty']),
           'target':profile(['Location','Count'],['location','count'])},'columns':[
             {'source':'site','target':'location','source_field':'stock.site','target_field':'catalog.location','type':'string'},
             {'source':'qty','target':'count','source_field':'stock.available','target_field':'catalog.count','type':'number','absolute_tolerance':'0.01','basis':'fixture display precision'}],
           'freshness':self.file('load.json',{'as_of':'2026-01-03','max_lag_days':1,'base_table_inventory_complete':True,
             'source_query_sha256':r['source_query_sha256'],'base_tables':[{'table':'records','latest':'2026-01-03',
             'owner':'warehouse-owner','capture_ref':'reviewed max date'}]}),
           'mapping':{'fields':{'stock.site':'catalog.location','stock.available':'catalog.count'},
             'filter_map':{'stock.site':{'source_value':'West & North',
                         'target_filter':{'field':'catalog.location','type':'string','op':'equals','value':'West & North'}}}}}
        return {'schema_version':'looker-parity-spec.v1','scope':['tile-trend'],'capture':self.pin(self.capfile),
                'target':target,'preflight':self.file('access.json',pre),'cases':{self.key:item},
                'topic_defaults':self.file('defaults.json',{'target':target,'profile':A.PROFILE,'filter_contract':{'version':'fixture-v1','reference':'observed filtered fixture','supported':['boolean','string/EQUALS']},'filters':[
                    {'field':'catalog.ready','type':'boolean','op':'equals','value':True}]})}
    def test_nested_evidence_pins_are_portable_and_remain_strict(self):
        folder = self.root / 'nested folder'
        folder.mkdir()
        path = folder / 'example file.json'
        pin = self.file('nested folder/example file.json', {'id':'example'})
        self.assertEqual(pin['path'],'nested folder/example file.json')
        self.assertEqual(A.pinned(self.root,pin),(path,path.read_bytes()))
        for bad in (str(path), '/absolute', '../file', 'a/../file', 'a//file', r'a\file', 'C:/file'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'private_relative_pin_required'):
                A.pinned(self.root,dict(pin,path=bad))
        with self.assertRaisesRegex(ValueError,'evidence_pin_changed'):
            A.pinned(self.root,dict(pin,sha256='0'*64))
        if sys.platform != 'win32':
            (folder/'link').symlink_to(path)
            with self.assertRaisesRegex(ValueError,'symlink_path_rejected'):
                A.pinned(self.root,dict(pin,path='nested folder/link'))

    def test_runner_to_cli_cross_platform_comparison_and_scope_drift(self):
        manifest=self.mapping()
        spec_path=self.root/'compare-spec.json'
        out=self.root/'run'
        self.host.allowed=False
        with self.assertRaisesRegex(ValueError,'scope_not_granted'):
            A.run_bound(self.root,manifest,self.key,self.host,out)
        self.assertFalse(out.exists())
        unrestricted={**self.intake,'access_model':'confirmed_unrestricted','access_mappings':[]}
        for side in ('source','target'):
            unrestricted[side]={**self.intake[side],'unrestricted_evidence_ref':'independent '+side}
        ready=PF.assess(unrestricted,{})
        A.eligible(ready,self.cap,self.pin(self.capfile)['sha256'])
        del ready['principals']['target']['unrestricted_evidence_ref']
        with self.assertRaisesRegex(ValueError,'unrestricted_observations_required'):
            A.eligible(ready,self.cap,self.pin(self.capfile)['sha256'])
        other={**self.intake,'source_capture_sha256':'9'*64}
        wrong=PF.assess(other,{})
        with self.assertRaisesRegex(ValueError,'preflight_does_not_cover_original_capture'):
            A.eligible(wrong,self.cap,self.pin(self.capfile)['sha256'])
        for field in ('instance_url','model_id'):
            other_target={**manifest['target'],field:'wrong-destination'}
            with self.assertRaisesRegex(ValueError,'target_origin_or_model_differs'):
                A.eligible(self.host.pre,
                           self.cap,self.pin(self.capfile)['sha256'],other_target)
        self.host.allowed=True
        A.run_bound(self.root,manifest,self.key,self.host,out)
        self.assertEqual(len(self.host.calls),3)
        self.assertEqual(self.host.calls[0][3]['sql'],'SELECT catalog_item, quantity FROM reviewed_fixture')
        wire=self.host.calls[-1][3]
        self.assertNotIn('branchId',wire); self.assertIn('catalog.ready',wire['query']['filters'])
        item=manifest['cases'][self.key]
        item['observation']=self.pin(out/'observation.json')
        self.file(spec_path.name,manifest)
        proc=subprocess.run([sys.executable,'-I','-S','-B',str(SCRIPT),'compare','--spec',str(spec_path),'--directory',str(self.root/'checked')],
                            capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        report=json.loads((self.root/'checked/compare.json').read_bytes())
        self.assertEqual(report['status'],'matched',report)
        self.assertEqual(report['cases'][0]['arithmetic']['matched_rows'],3)
        self.assertEqual(report['evidence_mode'],'synthetic_fixture')
        self.assertFalse(report['native_acceptance'])
        original = {p.name:p.read_bytes() for p in out.iterdir()}
        self.assertIn('execution-intent.json',original)
        with self.assertRaisesRegex(A.F.CaptureError,'^evidence_already_exists$'):
            A.run_bound(self.root,manifest,self.key,self.host,out)
        self.assertEqual(len(self.host.calls),3)
        self.assertEqual({p.name:p.read_bytes() for p in out.iterdir()},original)
        saved=(out/'observation.json').read_bytes()
        changed=json.loads(saved); changed['observations']['target']['runtime']['principal_ref']='other'
        item['observation']=self.file('run/observation.json',changed)
        self.file(spec_path.name,manifest)
        self.assertIn('target_effective_access_differs',A.compare(spec_path)['cases'][0]['cause'])
        changed['observations']['target']['runtime']['at_limit']=True
        item['observation']=self.file('run/observation.json',changed)
        self.file(spec_path.name,manifest)
        self.assertIn('narrow both',A.compare(spec_path)['cases'][0]['next_action'])
    def test_every_merge_component_pinned_and_compile_guard(self):
        p=A.plan(self.cap,['tile-merged','tile-note'])
        row=p['cases'][0]
        self.assertEqual(row['merge_component'],{'merge_id':'merge-1','ordinal':0})
        self.assertIn('merge_reconciliation',[h['kind'] for h in p['assets'][0]['builder_handoff']])
        c=C.capture(row['compile_request'],self.root/'merge-sql',token=ACCESS,transport=self.transport,now=NOW,
                    allow_source_compile=True,allow_source_read=True)
        self.assertEqual(c['status'],'complete',c['capture']['gaps'])
        changed=copy.deepcopy(row['compile_request']); changed['compilations'][0]['merge_component']['ordinal']=7
        with self.assertRaisesRegex(ValueError,'component_changed'):
            C.validate_scope(changed,A.indexed_capture(self.cap)[0],self.cap['source']['dependencies'])
        with self.assertRaisesRegex(ValueError,'selected_scope'):
            A.plan(self.cap,['out-of-scope'])
    def test_csv_duplicate_headers_and_tolerance_matching(self):
        p={'format':'csv','headers':['Store','Total','Total'],'null_token':'NULL','columns':[
          {'ordinal':0,'field':'store'},{'ordinal':1,'field':'units','pivot':{'month':'one'}},
          {'ordinal':2,'field':'units','pivot':{'month':'two'}}]}
        r=R.rows(b'Store,Total,Total\nA,0,NULL\nA,1,4\n',p,F.decode)
        self.assertEqual([x['units'] for x in r],['0',None,'1','4'])
        cols=[{'source':k,'target':k,'type':'number','absolute_tolerance':1,'basis':'precision'} for k in ('x','y')]
        self.assertEqual(R.compare_rows([{'x':1,'y':1},{'x':2,'y':2}],[{'x':2,'y':2},{'x':3,'y':3}],cols)['matched_rows'],2)
        self.assertEqual(R.compare_rows([{'x':1,'y':1}]*2,[{'x':1,'y':1}],cols)['missing_rows'],1)
        with self.assertRaisesRegex(ValueError,'duplicate_pivot_measure'):
            p['columns'][2]['pivot']['month']='one'; R.rows(b'Store,Total,Total\nA,4,5\n',p,F.decode)
    def test_typed_filters_fidelity_and_diagnosis(self):
        def f(kind,op,**extra):
            row={'field':'x','type':kind,'op':op,**extra}; return M.filters([row],A.PROFILE)['x']
        self.assertEqual(f('date','is_null'),{'type':'null','is_negative':False})
        self.assertEqual(f('date','before',value='1900-01-01')['right_side'],'1900-01-01')
        self.assertEqual(f('boolean','equals',value=False),{'type':'boolean','is_negative':True,'treat_nulls_as_false':False})
        self.assertEqual(f('number','gte',value=1)['filters'][1]['kind'],'LESS_THAN')
        self.assertEqual(f('string','not_empty')['filters'][0],{'type':'null','is_negative':True})
        with self.assertRaisesRegex(ValueError,'null_filter_has_value'):
            f('date','is_null',value='1900-01-01')
        rgb='#124871'
        vis=M.visual_spec({'fields':['f2','f1'],'dynamic_fields':[{'table_calculation':'prior','expression':'pivot_offset(\u0024{f1}, -2)'}]},
             {'vis_config':{'series_labels':{'f2':'Displayed'},'conditional_formatting':[{'color':rgb},{'fields':[]}]}})
        self.assertEqual(vis['column_order'],['f2','f1'])
        self.assertEqual(vis['source_headers']['f2'],'Displayed')
        self.assertEqual([x['applies_to'] for x in vis['conditional_rules']],['all_numeric','none'])
        self.assertEqual(vis['table_calculations'][0]['target_expression'],'OMNI_PIVOT_OFFSET(\u0024{f1}, 0, -2)')
        self.assertEqual(A.health({'operation':'explore','status':404}),'unavailable_or_not_visible')
        self.assertEqual(A.health({'operation':'compile','status':403,'confirmed_definition_error':'missing_source_field'}),'source_access_denied')
        self.assertFalse(A.cutoff_tie([{'v':1}],[{'v':2}],[{'source':'v','target':'v','type':'number'}],
          {'key':'v','descending':True,'limit':1,'source':[{'v':1}],'target':[{'v':2}],'reference':'boundary run'}))

    def test_checked_palette_header_rule_order_and_limited_narrowing(self):
        element={'vis_config':{'column_order':['a','b'],'color_application':{'collection_id':'co'},
            'series_colors':{'b':'#113355'},'conditional_formatting':[{'name':'all'},{'fields':[]},{'fields':['b']}],
            'series_labels':{'b':'Ordered units'}}}
        v=M.visual_spec({'fields':['a','b']},element)
        meta={'fields':{'a':{'target':'d.name','label':'Place','type':'string'},
                        'b':{'target':'d.qty','label':'Amount','type':'number'}},
              'palette_catalog':{'co':['#112233','#445566']},'reference':'observed source palette'}
        mapped=M.fidelity(v,meta)
        self.assertEqual(mapped['palette_colors'],['#112233','#445566'])
        self.assertEqual([x['label'] for x in mapped['columns']],['Place','Ordered units'])
        self.assertEqual(mapped['columns'][1]['rules_first_match_wins'],[{'name':'all'},{'fields':['b']}])
        self.assertEqual(mapped['columns'][0]['rules_first_match_wins'],[])
        v['filters']={'d':'before 2026-05-01','ok':'No'}
        meta['fields'].update(d={'target':'d.date','type':'date','label':'Date'},
                              ok={'target':'d.ready','type':'boolean','label':'Ready'})
        self.assertEqual([r['target_control'] for r in M.fidelity(v,meta)['controls']],['date_or_date_range','yes_no'])
        self.assertIsNone(M.pivot_offset('opaque_custom_expression()'))
        cap=copy.deepcopy(self.cap)
        cap['request']['state']['filters']['Site']='Bay,Ridge'
        key=A.plan(cap,['tile-trend'])['cases'][0]['binding_id']
        smaller=A.narrow(cap,key,'Site',['Bay'])
        self.assertFalse(smaller['full_population_verified'])
        self.assertEqual(smaller['request']['compilations'][0]['filter_overrides'],{'stock.site':'Bay'})
        with self.assertRaisesRegex(ValueError,'strict_subset'):
            A.narrow(cap,key,'Site',['Outside'])
    def test_proven_ties_stale_base_tables_and_broken_source(self):
        columns=[{'source':'id','target':'id','type':'string'},{'source':'score','target':'score','type':'number'}]
        x,y,z=[{'id':i,'score':1} for i in ('a','b','c')]
        proof={'key':'score','descending':True,'limit':1,'reference':'captured full boundary',
               'source':[x,y],'target':[x,y]}
        self.assertTrue(A.cutoff_tie([x],[y],columns,proof))
        self.assertFalse(A.cutoff_tie([x],[z],columns,proof))
        manifest=self.mapping()
        scope=A.plan(self.cap,['tile-trend'])['cases'][0]
        class MaxHost:
            def authorize(self,request):return request['operation']=='read_table_date_maxima'
            def latest_date(self,t,field,auth):return {'table':t,'date_field':field,'latest':'2025-01-02','capture_ref':'max-date evidence'}
        pin=self.file('lineage.json',{'source_query_sha256':scope['source_query_sha256'],'as_of':'2026-01-01',
                    'max_lag_days':10,'base_table_inventory_complete':True,'base_tables':[
                   {'table':'tableA','date_field':'dt','owner':'owner','lineage_reference':'captured lineage A'},
                   {'table':'tableB','date_field':'dt','owner':'owner','lineage_reference':'captured lineage B'}]})
        A.collect_watermarks(self.root,manifest,self.key,pin,MaxHost(),self.root/'dates',observed_today=M.day('2026-01-01'))
        item=manifest['cases'][self.key]
        item['freshness']=self.pin(self.root/'dates/freshness.json')
        A.run_bound(self.root,manifest,self.key,self.host,self.root/'run')
        item['observation']=self.pin(self.root/'run/observation.json')
        self.file('spec.json',manifest)
        report=A.compare(self.root/'spec.json')['cases'][0]
        self.assertEqual(report['suggested_end_exclusive'],'2025-01-03')
        self.assertEqual(report['base_tables'][1]['owner'],'owner')
        self.assertIn('stale_base_tables_rerun_both_in_last_loaded_window',report['cause'])
        failure={'element_id':'tile-trend','source_query_id':'q-trend','binding_id':self.key,'merge_component':None,
                 'capture_sha256':manifest['capture']['sha256'],'status':404,'operation':'explore','observation_reference':'actual operator read'}
        item['source_failure']=self.file('fail.json',failure)
        self.file('spec.json',manifest)
        self.assertFalse(A.compare(self.root/'spec.json')['retirement_candidate'])
        failure.update(authorized_visibility=True,confirmed_definition_error='removed_explore',
                       independent_definition_check='separate authorized model inventory')
        item['source_failure']=self.file('fail.json',failure)
        self.file('spec.json',manifest)
        retired=A.compare(self.root/'spec.json')
        self.assertTrue(retired['retirement_candidate'])
        self.assertFalse(retired['source_retirement_authorized'])
    def test_unknown_filter_capability_and_branch_drift(self):
        manifest=self.mapping()
        item=manifest['cases'][self.key]
        path=self.root/'defaults.json'
        defaults=json.loads(path.read_bytes())
        defaults['filter_contract']['supported']=['string/EQUALS']
        manifest['topic_defaults']=self.file('defaults.json',defaults)
        with self.assertRaisesRegex(ValueError,'unsupported_target_filter_shape'):
            A.run_bound(self.root,manifest,self.key,self.host,self.root/'capability-failed')
        self.assertFalse(self.host.calls)
        with self.assertRaisesRegex(ValueError,'filter_semantics_changed'):
            M.verify_source_filter('>= 18',{'field':'a','type':'number','op':'gte','value':8})
        with self.assertRaisesRegex(ValueError,'unsupported_literal_filter'):
            M.verify_source_filter('A,B',{'field':'a','type':'string','op':'equals','value':'A,B'})

    def test_pivot_query_includes_three_operand_calc_and_original_csv(self):
        manifest=self.mapping()
        table=copy.deepcopy(A.indexed_capture(self.cap)[1]['query','q-trend'])
        table.update(pivots=['stock.site'],dynamic_fields=[{'table_calculation':'lag_units','expression':'pivot_offset(\u0024{stock.available}, -1)'}])
        row=A.plan(self.cap,['tile-trend'])['cases'][0]
        defaults=json.loads((self.root/'defaults.json').read_bytes())
        defaults['filter_contract']['supported'].append('Omni.OMNI_PIVOT_OFFSET/3')
        body=A.target_request(row,manifest['cases'][self.key]['mapping'],manifest['target'],defaults,table,{'stock.site':'West & North'})
        self.assertEqual(body['query']['fields'][-1],'lag_units')
        operands=body['query']['calculations'][0]['sql_expression']['operands']
        self.assertEqual([operands[0]['field_name'],operands[1]['value'],operands[2]['value']],['catalog.count',0,-1])
        native=A.pivot_csv_request({'request':{'method':'GET','path':'/api/4.0/queries/selected/run/sql?force_production=true','body':None}})
        self.assertTrue(native['path'].startswith('/api/4.0/queries/selected/run/csv?'))
        self.assertIn('server_table_calcs=true',native['path'])
        table['dynamic_fields'][0]['expression']='unknown_custom_formula()'
        with self.assertRaisesRegex(ValueError,'unsupported_table_calculation_expression'):
            A.target_request(row,manifest['cases'][self.key]['mapping'],manifest['target'],defaults,table,{'stock.site':'West & North'})

    def test_original_pivot_csv_through_both_executions_and_field_coverage(self):
        self.transport.pivot=True
        saved=C.capture(self.cap['request'],self.root/'pivot-source',token=ACCESS,transport=self.transport,
                        now=NOW,allow_source_read=True)
        self.cap,self.capfile=saved['capture'],Path(saved['output'])
        manifest=self.mapping()
        defaults=json.loads((self.root/'defaults.json').read_bytes())
        defaults['filter_contract']['supported'].append('Omni.OMNI_PIVOT_OFFSET/3')
        manifest['topic_defaults']=self.file('defaults.json',defaults)
        item=manifest['cases'][self.key]
        item['columns'].append({'source':'lag','target':'prior','source_field':'lag_units',
                                'target_field':'lag_units','type':'number'})
        for side,dim,measure,calc in [('source','site','qty','lag'),('target','location','count','prior')]:
            item['profiles'][side]={
                'format':'csv','headers':['Units','Lag','Units','Lag'],'null_token':'NULL',
                'columns':[{'ordinal':i,'field':field,'pivot':{dim:loc}} for i,(field,loc) in enumerate(
                    [(measure,'Bay'),(calc,'Bay'),(measure,'Ridge'),(calc,'Ridge')])]}
        class PivotReads(Reads):
            def request(self,side,method,path,body):
                if 'server_table_calcs=true' in path or side=='target':
                    self.calls.append((side,method,path,body))
                    return 200,b'Units,Lag,Units,Lag\n1,NULL,2,1\n'
                return super().request(side,method,path,body)
            def observe(self,side,auth,pin):
                result=super().observe(side,auth,pin)
                result.update(raw_row_count=1)
                if side=='source':
                    result['pivot_csv_request_sha256']=auth['pivot_csv_request_sha256']
                return result
        host=PivotReads(self.host.pre)
        out=self.root/'pivot-run'
        A.run_bound(self.root,manifest,self.key,host,out)
        self.assertEqual(len(host.calls),4)
        self.assertIn('server_table_calcs=true',host.calls[2][2])
        self.assertTrue((out/'source-sql-runner.csv').exists())
        item['observation']=self.pin(out/'observation.json')
        self.file('pivot.json',manifest)
        record=A.compare(self.root/'pivot.json')['cases'][0]
        self.assertEqual(record['status'],'matched',record)
        self.assertEqual(record['arithmetic']['matched_rows'],2)
        item['columns'].pop()
        self.file('pivot.json',manifest)
        self.assertIn('incomplete_projected_field_crosswalk',str(A.compare(self.root/'pivot.json')['cases'][0]['cause']))

    def test_redacted_mismatch_diagnosis_distinguishes_duplicates_from_numeric_changes(self):
        manifest=self.mapping()
        self.host.request_original=self.host.request
        private_label='Confidential example label'
        def request(side,method,path,body):
            status,raw=self.host.request_original(side,method,path,body)
            if path.endswith('/sql_queries'):
                return status,raw
            if side=='source':
                data='Site,Qty\n{0},1\n{0},1\nRidge,2\n'.format(private_label)
            else:
                data='Location,Count\n{0},1\nRidge,2\nRidge,2\n'.format(private_label)
            return 200,data.encode()
        self.host.request=request
        out=self.root/'mismatch'
        A.run_bound(self.root,manifest,self.key,self.host,out)
        item=manifest['cases'][self.key]
        item['observation']=self.pin(out/'observation.json')
        path=self.root/'checked.json'
        self.file(path.name,manifest)
        case=A.compare(path)['cases'][0]
        self.assertEqual(case['status'],'mismatch',case)
        self.assertEqual(case['cause'],'only_exact_duplicate_multiplicities_differ')
        observed=case['arithmetic']['diagnostics']
        self.assertEqual(observed['shared_exact_row_counts_changed'],2)
        self.assertFalse(observed['cause_established'])
        self.assertNotIn(private_label,json.dumps(observed))

        # Retain the rest of the native-shaped observation; a changed result requires a new file pin.
        target=out/'target.csv'
        write_utf8(target, 'Location,Count\n{0},1\n{0},1\nRidge,17.987654321\n'.format(private_label))
        obs=json.loads((out/'observation.json').read_bytes())
        obs['observations']['target']['file']={'path':target.name,'sha256':self.pin(target)['sha256']}
        item['observation']=self.file('mismatch/observation-v2.json',obs)
        self.file(path.name,manifest)
        case=A.compare(path)['cases'][0]
        self.assertEqual(case['cause'],'numeric_distributions_differ_within_comparable_groups',case)
        observed=case['arithmetic']['diagnostics']
        self.assertEqual(observed['numeric_values_outside_tolerance']['columns'],[{'ordinal':1,'groups':1}])
        self.assertEqual(observed['equal_size_nonnumeric_groups_checked'],2)
        self.assertNotIn(private_label,json.dumps(observed))
        self.assertNotIn('17.987654321',json.dumps(observed))
        self.assertFalse(observed['cause_established'])

    def test_map_projection_requires_both_numeric_coordinate_columns_for_parity(self):
        class MapSource(Scoped):
            def __call__(self, method, url, token, body, maximum, timeout):
                path=urlsplit(url).path
                if path.endswith('/run/sql'):
                    return 200,{'content-type':'text/plain'},b'SELECT site, units, lat, lon FROM map_fixture'
                if path.endswith('/queries/q-trend'):
                    q=query('q-trend')
                    for name in ('limit','sorts','pivots','dynamic_fields','total','row_total'):
                        q.pop(name,None)
                    q['fields'].append('stock.point')
                    q['vis_config']={'type':'looker_map','point_color_mode':'value'}
                    return reply(q)
                return super().__call__(method,url,token,body,maximum,timeout)
        self.transport=MapSource()
        capture=C.capture(self.cap['request'],self.root/'map',token=ACCESS,transport=self.transport,
                          now=NOW,allow_source_read=True)
        self.cap,self.capfile=capture['capture'],Path(capture['output'])
        spec=self.mapping()
        item=spec['cases'][self.key]
        coords={'latitude':'catalog.lat','longitude':'catalog.lon'}
        item['mapping']['fields']['stock.point']=coords
        def read(side,method,path,body):
            status,data=original(side,method,path,body)
            if not path.endswith('/sql_queries'):
                data=b''.join(row+b','+addition+b'\n' for row,addition in zip(
                    data.splitlines(),[b'Lat,Lon',b'41,-81',b'41,-81',b'41,-81']))
            return status,data
        original=self.host.request
        self.host.request=read
        for profile in item['profiles'].values():
            profile['headers'].extend(['Lat','Lon'])
            profile['columns'].extend([{'ordinal':2,'field':'lat'},{'ordinal':3,'field':'lon'}])
        out=self.root/'observed'
        A.run_bound(self.root,spec,self.key,self.host,out)
        self.assertEqual(self.host.calls[-1][3]['query']['fields'][-2:],list(coords.values()))
        item['observation']=self.pin(out/'observation.json')
        path=self.root/'map.json'
        for key in ('lat','lon'):
            item['columns'].append({'source':key,'target':key,'source_field':'stock.point',
                                    'target_field':'catalog.'+key,'type':'number'})
            self.file(path.name,spec)
            result=A.compare(path)
            self.assertEqual(result['status']=='matched',key=='lon',result)
        item['columns'][-1]['type']='string'
        self.file(path.name,spec)
        self.assertNotEqual(A.compare(path)['status'],'matched')

    def test_legacy_rebuilt_on_routes_the_entire_tile_to_combined_comparison(self):
        spec = self.mapping()
        spec.update(scope=['tile-merged'],cases={})
        cases = A.plan(self.cap,spec['scope'])['cases']
        for marker in ('combined_query', ['region','month'], True):
            with self.subTest(marker=marker):
                spec['cases'][cases[0]['binding_id']] = {'mapping':{'merge':{'rebuilt_on':marker}}}
                self.file('legacy-merge.json',spec)
                result = A.compare(self.root/'legacy-merge.json')
                self.assertEqual(result['cases'],[])
                self.assertEqual(result['merged_results'][0]['cause'],'missing_or_invalid_merged_evidence')
                self.assertEqual(result['merged_result_reconciliation_required'],['tile-merged'])
                with self.assertRaisesRegex(ValueError,'use_merged_result_comparison'):
                    A.run_bound(self.root,spec,cases[-1]['binding_id'],self.host,self.root/'no-run')
        self.assertFalse(self.host.calls)
        with self.assertRaisesRegex(ValueError,'without_source_merge_lineage'):
            A.rebuilt_ids(spec,[{**cases[0],'merge_component':None}])
        spec['cases'][cases[0]['binding_id']]['mapping']['merge']['rebuilt_on'] = ''
        with self.assertRaisesRegex(ValueError,'invalid_rebuilt_merge_marker'):
            A.rebuilt_ids(spec,cases)

    def test_rebuilt_merge_uses_combined_result_and_holds_on_missing_access_or_rows(self):
        spec=self.mapping()
        spec.update(scope=['tile-merged'],cases={})
        path=self.root/'verify-merge.json'
        plan=A.plan(self.cap,spec['scope'])
        components=plan['cases']
        eid='tile-merged'
        for c in components:
            spec['cases'][c['binding_id']]={'mapping':{'merge':{'rebuilt':True}}}
        self.file(path.name,spec)
        missing=A.compare(path)
        self.assertEqual(missing['cases'],[])
        self.assertEqual(missing['merged_result_reconciliation_required'],[eid])
        self.assertEqual(missing['merged_results'][0]['status'],'inconclusive')
        with self.assertRaisesRegex(ValueError,'use_merged_result_comparison'):
            A.run_bound(self.root,spec,components[0]['binding_id'],self.host,self.root/'no-run')
        target=spec['target']
        key='merged-q'
        query={'fields':['region','quantity']}
        readback=self.file('merged-readback',{'phase':'candidate','candidate_sha256':'c'*64,'target':{
            'origin':target['instance_url'],'folder_id':'folder','document_id':'candidate','revision':'v3',
            'owner_id':'owner'},'state':{'queryPresentations':{'data':{key:{'query':query}}}}})
        item={'schema_version':'rebuilt-merge-comparison.v1','element_id':eid,'capture_sha256':spec['capture']['sha256'],
              'components':[{k:c[k] for k in ('binding_id','merge_component','source_query_sha256')} for c in components],
              'model_target':target,'preflight_sha256':spec['preflight']['sha256'],'state_sha256':plan['state_sha256'],
              'readback':readback,'query_key':key,'columns':[
                  {'source':'region','target':'area','type':'string'}, {'source':'qty','target':'quantity','type':'number'}]}
        merge_id=components[0]['merge_component']['merge_id']
        merge=A.indexed_capture(self.cap)[1]['merge_query',merge_id]
        source_request=F.sha({'merge':merge,'state':self.cap['request']['state']})
        for side,records in [('source',[{'region':'West','qty':3}]),('target',[{'area':'West','quantity':3}])]:
            runtime={'principal_ref':self.host.pre['principals'][side]['principal_ref'],
                     'scope_sha256':F.sha(self.host.pre['access_scopes']),'filters_observed':True,
                     'watermark':'same cut','timezone':'UTC','complete':True,'at_limit':False,'raw_row_count':1,
                     'observation_reference':'fixture-run','grain':['area'],'unmatched_rows':0,'totals':{'qty':3}}
            if side=='source':
                runtime.update(instance_url=self.cap['request']['source_instance'],
                               observed_user_id=self.cap['source']['identity']['observed_user_id'],request_sha256=source_request)
            else:
                runtime.update(**{k:target[k] for k in ('instance_url','model_id','branch_id')},request_sha256=F.sha(query))
            observation={'element_id':eid,'method':'source_merged_result' if side=='source' else 'run_saved_query',
                         'preflight_sha256':spec['preflight']['sha256'],'state_sha256':plan['state_sha256'],
                         'readback_sha256':readback['sha256'],'query_key':key,
                         'rows':self.file(side+'-combined-rows',records),'profile':{'format':'json'},'runtime':runtime}
            item[side]=self.file(side+'-merged-obs',observation)
        def verify():
            spec['rebuilt_merges']={eid:self.file('merged-spec',item)}
            self.file(path.name,spec)
            return A.compare(path)
        report=verify()
        self.assertEqual(report['status'],'matched',report)
        self.assertEqual(report['merged_results'][0]['component_count'],len(components))
        observation['runtime']['scope_sha256']='d'*64
        item['target']=self.file('wrong-access',observation)
        self.assertEqual(verify()['merged_results'][0]['status'],'inconclusive')
        observation['runtime']['scope_sha256']=F.sha(self.host.pre['access_scopes'])
        observation['rows']=self.file('wrong-rows',[{'area':'West','quantity':4}])
        item['target']=self.file('different-output',observation)
        self.assertEqual(verify()['merged_results'][0]['status'],'mismatch')
