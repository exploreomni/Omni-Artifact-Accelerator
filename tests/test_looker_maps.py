"""Synthetic Looker native-map bindings. The example channels are fixtures, not an Omni API contract."""
import copy
import importlib.util
from pathlib import Path
import unittest


def load(name, skill):
    path = Path(__file__).resolve().parents[1] / 'skills' / skill / 'scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


L = load('looker_parity', 'omni-artifact-translator')
R = load('dashboard_render', 'omni-artifact-accelerator')
D = R.VISUAL
TARGET = {'instance_url':'https://example.test','model_id':'model','table':'places','topic':'places','branch_id':None}
DEFAULTS = {'target':TARGET,'filters':[],'profile':L.PROFILE,
            'filter_contract':{'version':'v','reference':'fixture','supported':[]}}
DASH = {'id':'db','dashboard_layouts':[{'id':'desk','dashboard_layout_components':[
    {'id':'slot','dashboard_element_id':'tile'}]}]}


def pin(example):
    example['sha256'] = D.fingerprint({k:v for k,v in example.items() if k not in ('observation_ref','sha256')})
    return example


class PointMaps(unittest.TestCase):
    def setUp(self):
        self.fields = {
            'site.point':{'type':'location','target':{'latitude':'places.lat','longitude':'places.lon'},'label':'Point'},
            'site.label':{'type':'string','role':'dimension','target':'places.name','label':'Name'},
            'site.cost':{'type':'number','role':'measure','target':'places.cost','label':'Cost'},
            'site.units':{'type':'number','role':'measure','target':'places.units','label':'Units'},
            'site.region':{'type':'string','role':'dimension','target':'places.region','label':'Region'}}
        self.cfg = {'type':'looker_google_map','point_color_mode':'value','hidden_fields':['site.cost'],
                    'column_order':['site.label','site.region','site.units']}
        self.channels = {'lat':'places.lat','lon':'places.lon',
                         'tooltip':['places.name','places.region','places.units'],
                         'color':{'field':{'name':'places.units'}}}
        self.example = pin({'observation_ref':'reviewed synthetic example',
            'vis_config':{'chartType':'map','visConfig':{'visType':'basic','config':{'channels':self.channels}}},
            'paths':{role:['channels',k] for role,k in zip(('latitude','longitude','tooltip','color'),self.channels)}})
        self.binding = {'element_id':'tile','layout_id':'desk','placement_id':'slot','binding_id':'q',
                        'query_key':'1','container_key':'parent','model_reference':'reviewed model',
                        'model_fields':{'places.lat':'number','places.lon':'number'},'map_example':self.example}
        self.node = {'instanceKey':'parent','metadata':{'attachedQueryKey':'1'},'children':[{'id':'1','as':'chart'}]}

    def prepare(self):
        element = {'id':'tile','type':'vis'}
        query = {'fields':list(self.fields),'vis_config':self.cfg}
        meta = {'fields':self.fields,'palette_catalog':{},'reference':'source metadata'}
        self.case = {'binding_id':'q',**L.M.fidelity(L.M.captured_visual(query,element),meta)}
        self.visual = L.V.presentation(DASH,element,[('q',query,meta)])
        mapping = {'fields':{k:L.M.location_fields(k,v) if v['type']=='location' else v['target']
                             for k,v in self.fields.items()},'filter_map':{}}
        self.query = L.target_request({},mapping,TARGET,DEFAULTS,query,{})['query']
        self.original = {'type':'query','query':copy.deepcopy(self.query)}
        self.state = {'queryPresentations':{'data':{'1':self.original}},'containers':[self.node]}

    def compile(self, protected=()):
        source = {'dashboard_id':'db','capture_sha256':'a'*64}
        fidelity = {**source,'schema_version':'looker-dashboard-fidelity.v1',
                    'assets':[{'element_id':'tile','visual_parity':self.visual,'cases':[self.case]}]}
        bindings = {**source,'schema_version':'dashboard-native-bindings.v1','placements':[self.binding]}
        own = {'query_keys':['1'],'container_keys':['parent']}
        payload,report = D.compile_visual(fidelity,bindings,own,self.state,R._container_nodes,
                                          protected_query_keys=protected)
        if protected:
            self.assertEqual(payload,{})
            return self.original,report
        tile = payload['queryPresentations']['data']['1']
        self.assertEqual(tile['query'],self.query)
        self.assertEqual(report['generated_custom_keys'],[])
        return tile,report

    def review(self, tile):
        return R._renderer_review(self.visual,self.binding,tile,self.node,False,[self.case])

    def test_location_sql_is_resolved_by_source_reference_and_never_executed(self):
        loc = self.fields['site.point']
        target = loc.pop('target')
        loc.update(location_sql={'latitude':'${TABLE}.LAT ;;','longitude':'${site.east}'},
                   coordinate_fields={'site.LAT':'places.lat','site.east':'places.lon'})
        self.prepare()
        self.assertEqual(self.query['fields'][:2],list(target.values()))
        self.assertEqual(self.review(self.compile()[0])['status'],'matched')
        loc['location_sql']='${LAT}, ${east}'
        self.assertEqual(L.M.location_fields('site.point',loc),target)
        loc['target'] = dict(target,latitude='places.other')
        with self.assertRaisesRegex(ValueError,'conflicting_location'):
            self.prepare()
        loc['location_sql']='coalesce(${LAT},0),${east}'
        with self.assertRaisesRegex(ValueError,'direct_location_sql'):
            self.prepare()

    def test_native_interaction_check_binds_saved_point_map_and_observed_motion(self):
        self.prepare()
        tile,_ = self.compile()
        tiles={'a':{'native_key':'1','renderer':self.review(tile)}}
        spec={'readback':{'sha256':'r'}}
        scope={'phase':'candidate','target':TARGET,'candidate_sha256':'c'}
        obs={**scope,'schema_version':'looker-point-map-observation.v1','tile_key':'1',
             'readback_sha256':'r','config_sha256':R.digest(tile['visConfig']),'query_sha256':R.digest(tile['query']),
             'street_basemap':True,'before':{'center':[10,20],'zoom':7},'after':{'center':[11,21],'zoom':8}}
        def check():
            blockers=[]
            evidence=type('Captured',(),{'document':lambda self,pin:obs})()
            R._map_checks(evidence,spec,scope,{'1':tile},tiles,blockers)
            return blockers
        self.assertEqual(check(),['map_interaction_unobserved:1'])
        spec['map_checks']={'1':{'sha256':'example'}}
        self.assertEqual(check(),[])
        obs['after']['zoom']=7
        self.assertEqual(check(),['map_interaction_mismatch:1'])
        obs['after']['zoom']=8
        obs['query_sha256']='another query'
        self.assertEqual(check(),['map_interaction_mismatch:1'])

    def test_native_points_and_visible_tooltips_with_flat_readback(self):
        for kind in ('looker_map','looker_google_map'):
            self.cfg['type'] = kind
            self.prepare()
            self.assertEqual(self.query['fields'],['places.lat','places.lon','places.name','places.cost',
                                                   'places.units','places.region'])
            self.assertEqual([v['coordinate'] for v in self.case['columns'] if v.get('hidden') and 'coordinate' in v],
                             ['latitude','longitude'])
            tile,report = self.compile()
            self.assertEqual(tile['resultConfig']['hiddenColumns'],['places.lat','places.lon','places.cost'])
            self.assertEqual(tile['visConfig']['chartType'],'map')
            self.assertEqual(report['renderer_decisions'][0]['map_binding']['tooltips'],self.channels['tooltip'])
            self.assertEqual(self.review(tile)['status'],'matched')
            inner = tile['visConfig']['visConfig']
            inner.update(inner.pop('config'))
            self.assertEqual(self.review(tile)['status'],'matched')
            inner['channels']['tooltip'].append('places.lat')
            self.assertEqual(self.review(tile)['status'],'mismatch')

    def test_numeric_dimension_fallback_and_fixed_color(self):
        self.fields['site.units']['role'] = 'dimension'
        self.prepare()
        self.assertEqual(self.review(self.compile()[0])['status'],'matched')
        self.cfg.update(point_color_mode='fixed',point_color='#337788')
        self.channels['color'] = '#337788'
        pin(self.example)
        self.prepare()
        tile,_ = self.compile()
        self.assertEqual(self.review(tile)['status'],'matched')
        tile['resultConfig']['hiddenColumns'].clear()
        self.assertEqual(self.review(tile)['status'],'mismatch')

    def test_visible_measure_order_takes_precedence_over_numeric_dimensions(self):
        self.cfg.update(hidden_fields=[],column_order=['site.region','site.units','site.cost','site.label'])
        self.channels['tooltip'] = ['places.region','places.units','places.cost','places.name']
        pin(self.example)
        self.prepare()
        self.assertEqual(self.review(self.compile()[0])['status'],'matched')
        self.fields['site.units']['role'] = 'dimension'
        self.prepare()
        with self.assertRaisesRegex(ValueError,'map_color_binding_mismatch'):
            self.compile()
        self.channels['color'] = 'places.cost'
        pin(self.example)
        self.assertEqual(self.review(self.compile()[0])['status'],'matched')
        del self.fields['site.units']['role']
        self.prepare()
        with self.assertRaisesRegex(ValueError,'qualify_source_map_settings'):
            self.compile()

    def test_reuse_one_pinned_template_without_mutation(self):
        self.example['reference_fields'] = {'latitude':'places.lat','longitude':'places.lon',
            'tooltip':list(self.channels['tooltip']),'color':{'field':'places.units'}}
        pristine = copy.deepcopy(pin(self.example))
        for view in ('shops','cities'):
            for row in self.fields.values():
                if isinstance(row['target'],dict):
                    row['target'] = {'latitude':view+'.x','longitude':view+'.y'}
                else:
                    row['target'] = view+'.'+row['target'].split('.')[1]
            self.binding['model_fields'] = {view+'.x':'number',view+'.y':'number'}
            self.prepare()
            tile,_ = self.compile()
            channels = tile['visConfig']['visConfig']['config']['channels']
            self.assertEqual(channels['lat'],view+'.x')
            self.assertEqual(channels['tooltip'],[view+'.name',view+'.region',view+'.units'])
            self.assertEqual(channels['color']['field']['name'],view+'.units')
            self.assertEqual(self.review(tile)['status'],'matched')
            self.assertEqual(self.example,pristine)
        self.channels['label'] = self.channels.pop('lat')
        self.example['paths']['latitude'][-1] = 'label'
        pin(self.example)
        with self.assertRaisesRegex(ValueError,'map_example_paths'):
            self.compile()

    def test_require_bound_verified_native_template_and_frozen_query(self):
        self.prepare()
        self.channels['color'] = 'places.cost'
        with self.assertRaisesRegex(ValueError,'reviewed_native_map_example_required'):
            self.compile()
        pin(self.example)
        with self.assertRaisesRegex(ValueError,'map_color_binding_mismatch'):
            self.compile()
        self.channels['color'] = 'places.units'
        self.channels['tooltip'].append('places.cost')
        pin(self.example)
        with self.assertRaisesRegex(ValueError,'map_tooltip_binding_mismatch'):
            self.compile()
        self.channels['tooltip'].pop()
        self.channels['module'] = 'untrusted'
        pin(self.example)
        with self.assertRaisesRegex(ValueError,'map_example_must_be_passive_native_config'):
            self.compile()
        self.channels.pop('module')
        self.example['vis_config']['visConfig']['visType'] = 'vegalite'
        pin(self.example)
        with self.assertRaisesRegex(ValueError,'map_example_must_be_passive_native_config'):
            self.compile()
        self.example['vis_config']['visConfig']['visType'] = 'basic'
        pin(self.example)
        self.binding['model_fields']['places.lat'] = 'string'
        with self.assertRaisesRegex(ValueError,'numeric_model_coordinates_required'):
            self.compile()
        self.binding['model_fields']['places.lat'] = 'number'
        self.original['query']['fields'].pop(0)
        with self.assertRaisesRegex(ValueError,'prepare_map_query_fields_before_visual_freeze'):
            self.compile()

    def test_unknown_mode_holds_and_analyst_chart_stays_intact(self):
        self.cfg['point_color_mode'] = 'unknown'
        self.prepare()
        with self.assertRaisesRegex(ValueError,'qualify_source_map_settings'):
            self.compile()
        self.original['visConfig'] = {'visConfig':{'visType':'omni-custom-vis'}}
        pristine = copy.deepcopy(self.original)
        tile,report = self.compile(['1'])
        self.assertEqual(tile,pristine)
        self.assertEqual(report['operations'][0]['result'],'externally_managed_preserved')

    def test_region_fallback_is_a_hold_even_if_scoped_table_matches(self):
        self.binding.pop('map_example')
        self.fields.pop('site.point')
        self.cfg.pop('point_color_mode')
        for kind in ('looker_map','looker_google_map','looker_geo_choropleth'):
            self.cfg['type'] = kind
            self.prepare()
            tile,report = self.compile()
            self.assertEqual(tile['visConfig']['visConfig']['visType'],'omni-table')
            self.assertTrue(any(v.get('reason')=='region_map_requires_native_example' for v in report['operations']))
            self.assertEqual(self.review(tile)['status'],'unresolved')

    def test_coordinate_projection_requires_explicit_map_and_distinct_names(self):
        for kind,lat in [('looker_bar','places.lat'),('looker_map','places.lon'),('looker_map','LAT()')]:
            query = {'fields':['site.point'],'vis_config':{'type':kind}}
            mapping = {'fields':{'site.point':{'latitude':lat,'longitude':'places.lon'}},'filter_map':{}}
            with self.assertRaisesRegex(ValueError,'single_map_location_required|qualified_map_coordinate_fields_required'):
                L.target_request({},mapping,TARGET,DEFAULTS,query,{})
