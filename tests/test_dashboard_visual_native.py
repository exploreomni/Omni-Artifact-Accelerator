"""Source-only regression for compiling reviewed dashboard settings and private draft previews."""
import copy
import importlib.util
import json
from pathlib import Path
from runpy import run_path
import sys
import tempfile
import unittest
from unittest.mock import patch

write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-bi-engineer/scripts/omni_native.py'
spec = importlib.util.spec_from_file_location('native_visual_test_adapter', SCRIPT)
N = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = N
spec.loader.exec_module(N)


def op(rule, name, value, scope='presentation'):
    return {'rule_id':rule,'property':name,'value':value,'scope':scope,'source_paths':['/query/vis_config/'+name]}


class VisualTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.target = N.TargetConfig('https://tenant.example','private','doc','draft','model','member',None)
        self.state = {'queryPresentations':{'data':{'1':{'name':'One','type':'query','topicName':'items',
            'query':{'fields':['items.period','items.amount'],'filters':{'items.access':{'values':['restricted']}}}}},
            'order':['1']},'controls':{'data':{'scope':{'values':['restricted']}},'order':['scope']},
            'containers':[{'instanceKey':'place','metadata':{'attachedQueryKey':'1'},'children':[
                {'id':'1','as':'metadata','format':'name','instanceKey':'title'},
                {'id':'1','as':'chart','instanceKey':'chart'}]}]}
        self.own = {'query_keys':['1'],'container_keys':['place','title'],'settings':[],'control_ids':[],
                    'metadata':[],'tab_order':False,'control_order':False}
        self.inspect = {'target':N.asdict(self.target),'state':self.state}
        self.inspect['snapshot_sha256'] = N.digest(self.inspect)
        self.binding = {'element_id':'e','layout_id':'l','placement_id':'p','container_key':'place','query_key':'1',
                        'category_field':'items.period','series_fields':['items.amount']}
        self.dest = {'document_id':'doc','origin':'https://tenant.example','folder_id':'folder','owner_id':'member'}
        self.bindings = {'schema_version':'dashboard-native-bindings.v1','target':self.dest,'dashboard_id':'source',
                         'capture_sha256':'a'*64,'revision':'r1','document_sha256':N.digest({}),
                         'placements':[self.binding]}
        self.presentation = {'schema_version':'looker-visual-presentation.v1','placements':[self.binding],
                             'operations':[op('CH-1','chart.type','column'),op('CH-7','axis.x.grid',False)]}
        self.fid = {'schema_version':'looker-dashboard-fidelity.v1','dashboard_id':'source','capture_sha256':'a'*64,
                    'assets':[{'element_id':'e','visual_parity':self.presentation}]}

    def write(self,name,obj):
        write_utf8(self.root/name, json.dumps(obj))

    def build(self):
        self.write('f.json',self.fid)
        self.write('b.json',self.bindings)
        self.write('o.json',self.own)
        return N._compile_visual(self.root,self.target,self.inspect,'f.json','b.json','o.json')

    def test_preserves_query_and_controls_and_observes_flat_readback(self):
        payload, record = self.build()
        expected = N.expected_state(self.state,payload,self.own)
        tile=expected['queryPresentations']['data']['1']
        self.assertEqual(tile['query'],self.state['queryPresentations']['data']['1']['query'])
        self.assertEqual(expected['controls'],self.state['controls'])
        self.assertFalse(tile['visConfig']['visConfig']['config']['x']['axis']['grid']['enabled'])
        self.assertNotIn('manual',tile['visConfig']['visConfig']['config']['series'][0])
        actual=copy.deepcopy(expected)
        inner=actual['queryPresentations']['data']['1']['visConfig']['visConfig']
        inner.update(inner.pop('config'))
        candidate={'ownership':self.own,'expected_state':expected,'visual_build':True}
        self.assertTrue(N.readback_matches(candidate,actual))
        del inner['x']
        self.assertFalse(N.readback_matches(candidate,actual))
        self.assertFalse(record['report']['native_render_verified'])
        a=N._store_visual(self.root,'payload.json',payload,record)
        self.assertEqual(a,N._store_visual(self.root,'payload.json',payload,record))

    def test_republish_preserves_an_analyst_custom_chart_and_allows_a_separate_owned_tile(self):
        # The last receipt saw standard charts. An analyst converted one after publication.
        tools = N._rebuild_tools()
        data = self.state['queryPresentations']['data']
        data['2'] = copy.deepcopy(data['1'])
        self.state['queryPresentations']['order'].append('2')
        previous = {'target': self.dest, 'tiles': tools.CHARTS.publication_tiles(self.state, None, (), data, 'old')}
        (self.root / 'evidence').mkdir()
        tools._save(self.root, {'source':previous})
        external = {'visConfig':{'visType':'omni-custom-vis','config':{'module':'analyst code', 'manifest':{}}}}
        data['1']['visConfig'] = external
        self.own['query_keys'].append('2')
        self.own['container_keys'].append('another')
        second = dict(self.binding, placement_id='p2', query_key='2', container_key='another')
        self.presentation['placements'].append(second)
        self.bindings['placements'].append(second)
        self.state['containers'].append({'instanceKey':'another','metadata':{'attachedQueryKey':'2'}})
        self.inspect['snapshot_sha256'] = N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        payload, build = self.build()
        self.assertEqual(set(payload['queryPresentations']['data']), {'2'})
        self.assertTrue(any(op['result']=='externally_managed_preserved' for op in build['report']['operations']))
        expected = N.expected_state(self.state,payload,self.own)
        self.assertEqual(expected['queryPresentations']['data']['1']['visConfig'], external)
        self.assertTrue(N.VISUAL.published_matches(self.state,payload,expected,self.own))
        with self.assertRaisesRegex(N.NativeError,'reviewed visual compiler'):
            N._check_uncompiled_chart_patch({'queryPresentations':{'data':{'1':data['2']}}}, self.state)

    def test_source_only_chart_type_still_compiles_native_and_missing_binding_holds(self):
        self.presentation['operations'] = [op('CH-7','axis.x.grid',False)]
        self.presentation['settings'] = [{'path':'/components/query-a/query/vis_config/type','value':'looker_column','effective':True}]
        payload,rec = self.build()
        tile=payload['queryPresentations']['data']['1']
        decision=rec['report']['renderer_decisions'][0]
        self.assertEqual((decision['source_type'],decision['renderer']),('column','basic'))
        self.assertTrue(N.VISUAL.renderer_matches(decision,tile))
        self.binding.pop('category_field')
        with self.assertRaisesRegex(ValueError,'requires_reviewed_series_fields_and_category_field'):
            self.build()

    def test_renderer_holds_conflicting_unsupported_or_ambiguous_source_types(self):
        row=lambda key,v: {'path':'/components/'+key+'/query/vis_config/type','value':v,'effective':True}
        self.presentation['settings']=[row('one','single_value')]
        with self.assertRaisesRegex(ValueError,'conflicting_source_renderer'):
            self.build()
        self.presentation['operations']=[]
        self.presentation['settings']=[row('one','looker_column'),row('two','looker_grid')]
        with self.assertRaisesRegex(ValueError,'displayed_source_binding'):
            self.build()
        self.binding['binding_id']='one'
        self.assertEqual(self.build()[1]['report']['renderer_decisions'][0]['source_type'],'column')
        self.presentation['settings']=[row('one','unknown_future_chart')]
        with self.assertRaisesRegex(ValueError,'qualify_native_renderer'):
            self.build()
        self.presentation['settings']=[]
        with self.assertRaisesRegex(ValueError,'capture_source_visualization_type'):
            self.build()

    def test_kpi_must_have_an_editable_bound_number_even_for_flattened_readback(self):
        self.presentation['operations']=[op('KP-1','chart.type','single_value')]
        old=self.state['queryPresentations']['data']['1']
        old['visConfig']={'chartType':'kpi','visConfig':{'visType':'omni-kpi','markdownConfig':[
            {'type':'markdown','id':'static','config':{'markdown':'**123**'}}]}}
        tools = N._rebuild_tools()
        previous = tools.CHARTS.publication_tiles(self.state,None,(),{'1'},'older-builder')
        self.assertEqual(previous['1']['origin'],'reviewed_native')
        (self.root/'evidence').mkdir()
        tools._save(self.root,{'source':{'target':self.dest,'tiles':previous}})
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        payload,r=self.build()
        decision=r['report']['renderer_decisions'][0]
        self.assertFalse(N.VISUAL.renderer_matches(decision,old))
        actual=payload['queryPresentations']['data']['1']
        self.assertTrue(N.VISUAL.renderer_matches(decision,actual))
        actual['visConfig']['visConfig'].update(actual['visConfig']['visConfig'].pop('config'))
        self.assertTrue(N.VISUAL.renderer_matches(decision,actual))
        self.assertEqual(actual['query'],old['query'])
        actual['visConfig']['visConfig']['markdownConfig'][0]['config']['field']['field']['name']='unbound'
        self.assertFalse(N.VISUAL.renderer_matches(decision,actual))

    def test_native_chart_requires_real_axis_bindings_and_kpi_comparison(self):
        payload,record=self.build()
        tile=payload['queryPresentations']['data']['1']
        decision=record['report']['renderer_decisions'][0]
        tile['visConfig']['visConfig']['config']['series']=[]
        self.assertFalse(N.VISUAL.renderer_matches(decision,tile))
        self.presentation['operations']=[op('KP-1','chart.type','single_value'),op('KP-2','kpi.comparison','progress')]
        with self.assertRaisesRegex(ValueError,'distinct_reviewed_comparison_field'):
            self.build()
        self.binding['comparison_field']='items.period'
        payload,record=self.build()
        tile=payload['queryPresentations']['data']['1']
        decision=record['report']['renderer_decisions'][0]
        self.assertTrue(N.VISUAL.renderer_matches(decision,tile))
        tile['visConfig']['visConfig']['config']['markdownConfig'].pop()
        self.assertFalse(N.VISUAL.renderer_matches(decision,tile))

    def test_pie_with_source_inner_radius_remains_native(self):
        self.presentation['operations']=[op('CH-1','chart.type','pie'),op('CH-13','chart.inner_radius',45)]
        payload,record=self.build()
        tile=payload['queryPresentations']['data']['1']
        decision=record['report']['renderer_decisions'][0]
        self.assertEqual(decision['renderer'],'basic')
        self.assertTrue(N.VISUAL.renderer_matches(decision,tile))

    def test_text_requires_source_evidence_and_queried_tiles_cannot_use_it_as_a_renderer(self):
        settings=[{'path':'/element/type','value':'text'}]
        self.presentation.update(settings=settings,operations=[])
        with self.assertRaisesRegex(ValueError,'capture_source_visualization_type'):
            self.build()
        self.binding['query_key']=None
        self.state['containers'][0]={'instanceKey':'place','type':'inline-text','content':'Rendered source text'}
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        payload,rec=self.build()
        self.assertEqual(payload,{})
        self.assertEqual(rec['report']['renderer_decisions'],[])
        self.presentation['settings']=[]
        with self.assertRaisesRegex(ValueError,'supply_source_text_evidence'):
            self.build()

    def test_table_and_kpi_roundtrip(self):
        for kind, extra in [('table',op('TB-7','table.size_to_fit',True)),('single_value',op('KP-1','kpi.title','A label'))]:
            with self.subTest(kind=kind):
                self.presentation['operations']=[op('CH-1','chart.type',kind),extra,
                                                 op('LY-1','tile.title_visible',False,'container')]
                payload,_=self.build()
                config=payload['queryPresentations']['data']['1']['visConfig']['visConfig']['config']
                if kind=='table':
                    self.assertEqual(config['tableType'],'stretch')
                else:
                    self.assertEqual(config['markdownConfig'][0]['config']['field']['label']['value'],'A label')
                self.assertEqual([x['instanceKey'] for x in payload['containers'][0]['children']],['chart'])

    def test_unowned_source_missing_and_semantic_operation(self):
        self.presentation['operations'].append(op('FL-3','tile.not_null',True,'semantic'))
        _,report=self.build()
        self.assertEqual(len(report['report']['requires_semantic_or_behavioral_review']),1)
        self.own['query_keys']=[]
        with self.assertRaisesRegex(ValueError,'wrong_query_placement'):
            self.build()
        self.own['query_keys']=['1']
        self.bindings['capture_sha256']='b'*64
        with self.assertRaisesRegex(ValueError,'source_binding'):
            self.build()

    def test_shared_query_referenced_by_unowned_inline_chart(self):
        self.state['containers'].append({'instanceKey':'external','type':'query','as':'chart','id':'1'})
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        with self.assertRaisesRegex(ValueError,'unreviewed_placement'):
            self.build()

    def test_published_matches_only_frozen_cosmetics_and_preserves_types(self):
        self.presentation['operations'].append(op('LY-1','tile.title_visible',False,'container'))
        self.state['settings']={'fixture':False}
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        payload,_=self.build()
        observed=N.expected_state(self.state,payload,self.own)
        tile=observed['queryPresentations']['data']['1']
        config=tile['visConfig']['visConfig']
        config.update(config.pop('config'))
        m=N.VISUAL.published_matches
        self.assertTrue(m(self.state,payload,observed,self.own))
        self.assertTrue(m(self.state,{},self.state,self.own))
        changed=copy.deepcopy(self.state)
        changed['settings']['fixture']=0
        self.assertFalse(m(self.state,{},changed,self.own))
        tile['query']['filters']={'items.access':{'values':['different valid scope']}}
        self.assertFalse(m(self.state,payload,observed,self.own))
        changed_payload=copy.deepcopy(payload)
        changed_payload['queryPresentations']['data']['1']['query']=tile['query']
        self.assertFalse(m(self.state,changed_payload,observed,self.own))
        changed_payload=copy.deepcopy(payload)
        changed_payload['containers'][0]['metadata']['permission']='wide'
        observed=N.expected_state(self.state,changed_payload,self.own)
        self.assertFalse(m(self.state,changed_payload,observed,self.own))

    def test_captured_looker_fields_with_different_topic_names(self):
        loader=importlib.util.spec_from_file_location('visual_source_fixture',Path(__file__).with_name('test_looker_parity.py'))
        fixture=importlib.util.module_from_spec(loader)
        loader.loader.exec_module(fixture)
        f=fixture.fixtures
        dash=f.dashboard()
        layout=dash['dashboard_layouts'][0]['dashboard_layout_components']
        layout.append({'id':'display','dashboard_element_id':'tile-trend','width':6,'height':3})
        req=f.request()
        req.update(renders=[],queries=[],expected_manifest={'reference':'fixture','completeness':'partial','objects':[]})
        original=f.query
        field_map={'stock.site':{'target':'items.period','label':'Site','type':'string'},
                   'stock.available':{'target':'items.amount','label':'Amount','type':'number'}}
        metadata={'fields':field_map,'palette_catalog':{},'reference':'reviewed existing Topic',
                  'presentation':{'category_field':'stock.site','pivot_values':['literal.pivot']}}
        for kind in ('column','grid'):
            def query(qid):
                q=original(qid)
                if qid=='q-trend':
                    q.pop('dynamic_fields',None)
                    q['total']=False
                    q['pivots']=[]
                    cfg={'type':'looker_'+kind}
                    if kind=='column':
                        cfg.update(series_labels={'stock.available':'stock.site'},
                                   y_axes=[{'orientation':'right','label':'stock.available','series':[{'id':'stock.available'}]}],
                                   series_colors={'stock.available':'#123456'})
                    else:
                        cfg.update(column_order=['stock.available','stock.site'],hidden_fields=['stock.site'],
                                   conditional_formatting=[{'type':'greater than','value':7,'fields':['stock.available'],
                                                            'background_color':'#001122'}])
                    q['vis_config']=cfg
                return q
            with self.subTest(kind=kind), patch.object(f,'dashboard',return_value=dash), patch.object(f,'query',side_effect=query):
                result=f.C.capture(req,self.root/kind,token=f.ACCESS,transport=f.Transport(),now=f.NOW,allow_source_read=True)
                cap=result['capture']
                self.assertEqual(result['status'],'complete')
                case=fixture.A.plan(cap,['tile-trend'])['cases'][0]['binding_id']
                capfile=Path(result['output'])
                self.write('metadata.json',metadata)
                def pin(path):
                    return {'path':path.relative_to(self.root).as_posix(),'sha256':f.F.raw_sha(path.read_bytes())}
                cap_pin=pin(capfile)
                self.fid=fixture.A.dashboard_fidelity(self.root,{'capture':cap_pin,'scope':['tile-trend'],
                                         'metadata':{case:pin(self.root/'metadata.json')}})
                self.bindings.update(dashboard_id=f.DID,capture_sha256=cap_pin['sha256'])
                self.binding.update(element_id='tile-trend',layout_id='layout1',placement_id='display',binding_id=case)
                payload,report=self.build()
                tile=payload['queryPresentations']['data']['1']
                self.assertEqual(tile['query'],self.state['queryPresentations']['data']['1']['query'])
                cfg=tile['visConfig']['visConfig']['config']
                if kind=='column':
                    self.assertEqual(cfg['series'][0]['yAxis'],'y2')
                    self.assertEqual(cfg['series'][0]['mark']['_mark_color'],'#123456')
                    self.assertEqual(cfg['series'][0]['title']['value'],'stock.site')
                    self.assertEqual(cfg['y2']['axis']['title']['value'],'stock.available')
                    self.assertEqual(cfg['x']['axis']['sort']['field'],'items.amount')
                else:
                    self.assertEqual(tile['resultConfig']['columnOrder'],['items.amount','items.period'])
                    self.assertEqual(tile['resultConfig']['hiddenColumns'],['items.period'])
                    self.assertEqual(cfg['conditionalFormatters'][0]['selection']['field'],'items.amount')
        color={'property':'series.colors','value':{'literal.pivot':'#009911','items.amount':'#110022'}}
        evidence={'series_overrides':[{'source_series':'literal.pivot','target_field':None},
                                      {'source_series':'stock.available','target_field':'items.amount'}]}
        self.assertTrue(N.VISUAL.native_fields_match(color,['items.amount'],evidence))
        self.assertFalse(N.VISUAL.native_fields_match(color,['other.amount'],evidence))
        self.assertFalse(N.VISUAL.native_fields_match(color,['items.amount','literal.pivot'],evidence))

    def test_native_table_rules_and_progress_kpi(self):
        self.presentation['operations']=[op('TB-2','chart.type','grid'),
            op('TB-4','table.conditional_formatting',[{'type':'greater than','value':8,'background_color':'#123456',
                                                      'fields':['items.amount']}])]
        payload,_=self.build()
        chart=payload['queryPresentations']['data']['1']['visConfig']['visConfig']['config']
        self.assertEqual(chart['conditionalFormatters'][0]['rule']['value'],8)
        self.binding['comparison_field']='items.period'
        self.presentation['operations']=[op('KP-1','chart.type','single_value'),op('KP-2','kpi.comparison','progress_percentage')]
        payload,_=self.build()
        cfg=payload['queryPresentations']['data']['1']['visConfig']['visConfig']['config']['markdownConfig']
        self.assertEqual(cfg[1]['type'],'progress')
        self.assertEqual(cfg[1]['config']['comparison']['field']['name'],'items.period')

    def test_owned_native_note_slot_and_known_legend_title_only(self):
        payload,_ = self.build()
        reference = copy.deepcopy(payload['queryPresentations']['data']['1'])
        reference['visConfig']['visConfig']['config']['legend'] = {'title':'Volume'}
        self.state['queryPresentations']['data']['2']=reference
        self.state['queryPresentations']['order'].append('2')
        self.own['query_keys'].append('2')
        self.own['container_keys'].append('note')
        self.binding['note_container_key']='note'
        self.state['containers'][0]['children'].append({'type':'inline-text','instanceKey':'note','content':''})
        self.binding['qualifications']=[{'property':'chart.legend_title','rule_id':'CH-15',
            'reference_key':'2','reference_tile_sha256':N.digest(reference),'observation_ref':'reference',
            'value_sha256':N.digest('Volume'),'paths':[['legend','title']]}]
        self.presentation['operations'] += [op('CH-15','chart.legend_title','Volume'),
            op('TX-6','tile.note',dict(text='One\nTwo',display='below',state='expanded'),'container')]
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        out,record=self.build()
        config=out['queryPresentations']['data']['1']['visConfig']['visConfig']['config']
        self.assertEqual(config['legend'],{'title':'Volume'})
        self.assertEqual(out['containers'][0]['children'][-1]['content'],'One\nTwo')
        self.assertFalse(record['report']['generated_custom_keys'])
        self.presentation['operations'][-1]['value']['display']='hover'
        self.binding.pop('qualifications')
        out,record=self.build()
        self.assertNotIn('containers',out)
        self.assertEqual([r['result'] for r in record['report']['operations'][-2:]],['requires_review']*2)

    def test_captured_renderer_qualification_and_exact_state(self):
        self.presentation['operations'].append(op('CH-8','chart.band_spacing',0.2))
        payload,_=self.build()
        reference=copy.deepcopy(payload['queryPresentations']['data']['1'])
        config=reference['visConfig']['visConfig']['config']
        # An arbitrary key illustrates a tenant-qualified renderer setting. Never infer it for other values.
        config['x']['axis'].update(observedBandParameter=0.39)
        self.state['queryPresentations']['data']['2']=reference
        self.state['queryPresentations']['order'].append('2')
        self.own['query_keys'].append('2')
        self.binding['qualifications']=[{'property':'chart.band_spacing','rule_id':'CH-8',
            'reference_key':'2','reference_tile_sha256':N.digest(reference),'observation_ref':'operator-render-1',
            'value_sha256':N.digest(0.2),'paths':[['x','axis','observedBandParameter']]}]
        self.inspect['snapshot_sha256']=N.digest({k:v for k,v in self.inspect.items() if k!='snapshot_sha256'})
        out,record=self.build()
        self.assertEqual(out['queryPresentations']['data']['1']['visConfig']['visConfig']['config']['x']['axis']['observedBandParameter'],0.39)
        self.assertEqual(record['report']['operations'][-1]['result'],'compiled')
        self.binding['qualifications'][0]['reference_tile_sha256']='b'*64
        with self.assertRaisesRegex(ValueError,'reference_tile_or_fields_changed'):
            self.build()

    @unittest.skipIf(sys.platform == 'win32', 'Packaged Omni CLI adapter unavailable on native Windows; use the host version preview')
    def test_frozen_unreviewed_draft_requires_real_preview_authorization(self):
        self._frozen_preview(managed=False)

    if sys.platform == 'win32':
        def test_managed_frozen_preview(self):
            self._frozen_preview(managed=True)

    def _frozen_preview(self, *, managed):
        stage_spec=importlib.util.spec_from_file_location('visual_stage_fixture',Path(__file__).with_name('test_native_stage_gate.py'))
        stage=importlib.util.module_from_spec(stage_spec)
        stage_spec.loader.exec_module(stage)
        lifecycle=stage.NativeStageGateTests()
        self.addCleanup(lifecycle.doCleanups)
        f=lifecycle.fixture('dashboard', managed=managed)
        adapter=f.adapter
        adapter.state=self.state
        self.bindings['target']['origin']=adapter.target.base_url
        self.binding['binding_id']='primary'
        snapshot=adapter.inspect
        def inspect():
            observed=snapshot()
            del observed['snapshot_sha256']
            observed['target']=N.asdict(adapter.target)
            observed['snapshot_sha256']=N.digest(observed)
            return observed
        adapter.inspect=inspect
        self.root=f.root
        self.write('f.json',self.fid)
        self.write('b.json',self.bindings)
        self.write('o.json',self.own)
        candidate_path='deliverables/visual.json'
        with stage.P.trusted_stage_provider(f.gates.host), patch.object(adapter,'_visual_destination'):
            f.gates.through()
            adapter.compile_visual('f.json','b.json','o.json',candidate_path)
            stage.P.stage_record(f.root,{'stage':'candidate','iteration_id':'draft-proof','builders':['engineer'],
                'artifacts':[candidate_path,candidate_path+'.build.json']})
            native_id=adapter.prepare(candidate_path,['source.json'],'semantic.json','o.json','design-ref')['candidate_sha256']
            with self.assertRaises(ValueError):
                adapter.execute(native_id,'release')
            with self.assertRaisesRegex(ValueError,'confirm private destination'):
                adapter.preview(native_id,lambda binding:{'authorized':True})
            def authorize(binding):
                return {'authorized':True,'binding_sha256':N.digest(binding),
                        'private_draft_verified':True,'reference':'qualified-host'}
            if managed:
                adapter.stage_host.allow = False
                with self.assertRaisesRegex(ValueError,'authorization must cover the exact write'):
                    adapter.preview(native_id,authorize)
                adapter.stage_host.allow = True
            self.assertEqual(adapter.patch_count,0)
            def cli(args,body=None,**kwargs):
                if args[0:2]==['documents','v2-patch-draft-by-identifier'] and body is not None:
                    self.assertEqual(args[2:],['doc','draft'])
                    adapter.patch_count+=1
                    self.state['queryPresentations']['data'].update(copy.deepcopy(body['queryPresentations']['data']))
                    return {'identifier':'doc','draftIdentifier':'draft'}
                return original(args,body,**kwargs)
            original=adapter._cli
            with patch.object(adapter,'_cli',cli):
                receipt=adapter.preview(native_id,authorize)
            self.assertEqual(receipt['status'],'readback_matched')
            self.assertFalse(receipt['published'])
            with self.assertRaisesRegex(ValueError,'already has a write intent'):
                adapter.preview(native_id,lambda binding:{})
            self.assertEqual(adapter.patch_count,1)

    def test_folder_owner_revision_rechecked_from_transport(self):
        adapter=object.__new__(N.NativeAdapter)
        adapter.target=self.target
        record={'identifier':'doc','folder':{'id':'folder'},'owner':{'id':'member'},'hasDashboard':True,
                'deleted':False,'updatedAt':'r1'}
        adapter._rest=lambda *args:(200,{},N.encoded({'records':[record]}))
        adapter._cli=lambda args:{}
        adapter._visual_destination(self.bindings)
        for key,value in [('updatedAt','newer'),('folder',{'id':'moved'}),('owner',{'id':'different'})]:
            with self.subTest(key=key), patch.dict(record,{key:value}):
                with self.assertRaisesRegex(N.NativeError,'drifted'):
                    adapter._visual_destination(self.bindings)
        adapter._cli=lambda args:{'changed':True}
        with self.assertRaisesRegex(N.NativeError,'content drifted'):
            adapter._visual_destination(self.bindings)


if __name__=='__main__':
    unittest.main()
