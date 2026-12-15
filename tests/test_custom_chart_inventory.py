"""Exercise ownership and read-only inventory against immutable, synthetic v2 presentations."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    value = importlib.util.module_from_spec(spec)
    sys.modules[name] = value
    spec.loader.exec_module(value)
    return value


R = module('chart_inventory_rebuild_test', 'skills/omni-artifact-accelerator/scripts/dashboard_rebuild.py')
I = R.CHARTS
N = module('chart_inventory_native_test', 'skills/omni-bi-engineer/scripts/omni_native.py')


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.root = Path(self.files.name).resolve() / 'project'
        R.P.init(self.root, 'Charts', 'migration', 'dashboard', 'none', migration_treatment='preserve')
        self.target = dict(origin='https://omni.example', folder_id='folder', document_id='doc', owner_id='lead')
        self.config = {'spec':{'mark':'bar','encoding':{'x':{'field':'calendar_day','type':'temporal'}}}}
        stamped = I.rules().stamp_config(self.config)
        self.tile = {'type':'query','query':{'fields':['calendar_day']},
                     'visConfig':{'visConfig':{'visType':'vegalite','config':stamped}}}
        self.state = {'identifier':'doc','queryPresentations':{'data':{'1':self.tile, '2':{'type':'query'}}},
                      'containers':[{'instanceKey':p,'metadata':{'attachedQueryKey':'1'}} for p in ('upper','lower')]}
        self.stamp = {'tiles':I.publication_tiles(self.state, None, {'1'}, {'1'}, 'b'),
                      'structure_sha256':I.structural_digest(self.state),'target':self.target}
        self.meta = dict(self.target, revision='r', document_owner='lead')
        self.doc = {'phase':'published', 'target':self.meta, 'state':self.state,
                    'field_types':{'1':{'calendar_day':'DATE'}}}

    def test_marker_alone_cannot_claim_chart_and_every_tile_is_stamped(self):
        self.assertEqual(set(self.stamp['tiles']), {'1','2'})
        self.assertEqual(self.stamp['tiles']['1']['origin'], 'generated')
        self.assertEqual(self.stamp['tiles']['1']['placements'], ['lower','upper'])
        self.assertEqual(I.drift(self.state)['protected'], {'1':'unverified'})
        self.assertEqual(I.drift(self.state, self.stamp)['protected'], {})
        self.tile['visConfig']['visConfig']['config']['usermeta'].clear()
        self.assertEqual(I.drift(self.state, self.stamp)['protected'], {'1':'externally_modified'})

    def test_looker_inventory_distinguishes_scan_coverage_and_safe_repair_requests(self):
        project = {'mode':'migration','surfaces':['dashboard'],'surface_routing':{'source_platform':'Looker'}}
        def run(project, source=None):
            page = lambda *args: {'records':[dict(self.meta,source=source)], 'pageInfo':{'hasNextPage':False}}
            return I.audit(self.target['origin'],['folder'],page,lambda *args:self.doc,{},{},'today',
                           project=project,looker_repairs=R.REPAIR.looker_repair_requests)
        self.tile['visConfig']['visConfig']['config'] = {'spec':{'mark':'bar','transform':[
            {'calculate':'toDate(datum["calendar_day"])','as':'d'}]}}
        evidence = self.doc.pop('field_types')
        report = run(project)
        self.assertEqual(report['status'],'complete')
        review = report['looker_date_review']
        self.assertEqual((review['status'],review['counts']['unknown']), ('held',1))
        self.assertIsNone(review['queue'][0]['repair_request'])
        self.doc['field_types']=evidence
        row = run(project)['looker_date_review']['queue'][0]
        self.assertEqual(row['repair_request']['rule'],'vega-calendar-calculate')
        self.assertEqual(row['repair_request']['before_sha256'],I.digest(self.tile))
        self.assertIsNone(row['tile_owner'])
        for mode in ('net-new','enhancement'):
            self.assertNotIn('looker_date_review',run(dict(project,mode=mode)))
        self.assertNotIn('looker_date_review',run(project,{'platform':'tableau'}))
        self.assertNotIn('looker_date_review',run(dict(project,surfaces=['app'])))
        legacy = {**project,'surface_routing':{}}
        self.assertNotIn('looker_date_review',run(legacy))
        self.assertIn('looker_date_review',run(legacy,{'platform':'looker','look_id':'10'}))
        self.doc['source']={'platform':'looker','look_id':'10'}
        self.assertEqual(run(legacy)['tiles'][0]['source'],self.doc['source'])
        self.doc['source']={'platform':'tableau'}
        self.assertNotIn('looker_date_review',run(project))
        self.assertEqual(run(project,{'platform':'looker'})['status'],'incomplete')

    def test_looker_inventory_proposes_no_change_for_an_analyst_local_iso_parser(self):
        self.tile['visConfig']['visConfig']={'visType':'omni-custom-vis','config':{
            'module':'const d=new Date(String(row.calendar_day).replace(/-/g, "/"));'}}
        project={'mode':'migration','surfaces':['dashboard'],'surface_routing':{'source_platform':'looker'}}
        page=lambda *args:{'records':[self.meta],'pageInfo':{'hasNextPage':False}}
        report=I.audit(self.target['origin'],['folder'],page,lambda *args:self.doc,{},{},'today',
                       project=project,looker_repairs=R.REPAIR.looker_repair_requests)
        self.assertEqual(report['looker_date_review']['status'],'ready')
        self.assertEqual(report['looker_date_review']['queue'],[])

    def test_changed_replacement_and_unknown_future_properties_are_preserved(self):
        baseline = copy.deepcopy(self.state)
        external = self.state['queryPresentations']['data']['1']
        external['visConfig']['visConfig'] = {'visType':'omni-custom-vis','config':{
            'module':'return r["day"];','manifest':{},'prompt':'Custom','future':{}}}
        self.assertTrue(I.isolated_tile_drift(self.stamp, self.state))
        for key in ('module', 'manifest', 'prompt', 'future'):
            altered = copy.deepcopy(external)
            altered['visConfig']['visConfig']['config'][key] = 'changed'
            self.assertNotEqual(I.entry(altered)['config_sha256'], I.entry(external)['config_sha256'])
        patch = {'queryPresentations':{'data':{'1':baseline['queryPresentations']['data']['1']}}}
        with self.assertRaisesRegex(ValueError, 'external_presentation_write_refused'):
            I.check_writes(self.target,'r',self.state,patch,self.stamp)
        I.check_writes(self.target, 'r', self.state, {'queryPresentations':{'data':{'2':{}}}}, self.stamp)
        approval = dict(target=self.target, revision='r', action='replace_presentation', query_key='1',
                        tile_sha256=I.digest(external), approver='owner', reference='review-3')
        I.check_writes(self.target,'r',self.state,patch,self.stamp,[approval])
        external['query']['filters'] = {'status':'active'}
        with self.assertRaisesRegex(ValueError,'fresh_named_tile'):
            I.check_writes(self.target,'r',self.state,patch,self.stamp,[approval])
        with self.assertRaisesRegex(ValueError,'layout_write_refused'):
            I.check_writes(self.target,'r',self.state,{'containers':[]},self.stamp)
        self.state['controls'] = {'changed':True}
        self.assertFalse(I.isolated_tile_drift(self.stamp,self.state))

    def test_new_deleted_and_possible_rekey(self):
        data = self.state['queryPresentations']['data']
        data['3'] = data.pop('1')
        data['4'] = {'type':'text'}
        delta = I.drift(self.state,self.stamp)
        self.assertEqual(delta, {'protected':{'3':'possible_rekey','4':'added'}, 'deleted':['1']})

    def test_live_listing_cli_uses_scoped_pagination_and_keeps_inaccessible_document(self):
        native = object.__new__(N.NativeAdapter)
        native.target = N.TargetConfig(self.target['origin'],'testing','doc','draft','model','viewer',None)
        native.root = self.root
        native._identity = Mock()
        native._cli = Mock(side_effect=[self.state, N.NativeError('unavailable'), self.state, N.NativeError('unavailable')])
        def rest(method, route):
            self.assertEqual(method,'GET')
            self.assertIn('folderId=folder', route)
            second = 'cursor=next' in route
            page = {'records':[{'identifier':'missing' if second else 'doc','deleted':False,'folder':{'id':'folder'},
                                'owner':{'id':'lead'},'updatedAt':'r'}],
                    'pageInfo':{'hasNextPage':not second,'nextCursor':None if second else 'next'}}
            return 200, {}, json.dumps(page).encode()
        native._rest = rest
        R.P.write_json(self.root/'evidence/types.json', {'doc':{'1':{'revision':'r','query_sha256':I.digest(
            self.tile['query']),'fields':{'calendar_day':'DATE'}}}})
        def run(name):
            out = native.chart_inventory(['folder'],'evidence/'+name+'.json','evidence/types.json')
            self.assertEqual(out['status'], 'incomplete')
            return R.P.read_json(self.root / out['report'])[0]
        first, second = run('scan1'), run('scan2')
        chart = first['tiles'][0]
        self.assertEqual(chart['date_safety'],'unsafe')
        self.assertEqual(chart['first_seen'],second['tiles'][0]['first_seen'])
        self.assertEqual(first['repair_candidates'],[chart['identity']])
        self.assertEqual(chart['origin'],'unverified')
        self.assertEqual(first['coverage_gaps'][0]['document_id'],'missing')
        self.assertIsNone(chart['tile_owner'])
        for call in native._cli.call_args_list:
            self.assertEqual(call.args[0][:2],['documents','v2-get'])

    def test_pagination_loop_and_out_of_folder_readback_fail_closed(self):
        page = lambda *args: {'records':[], 'pageInfo':{'hasNextPage':True,'nextCursor':'again'}}
        scan = I.audit(self.target['origin'], ['folder'], page, Mock(), {}, {}, 'today')
        self.assertEqual(scan['status'],'incomplete')
        self.assertEqual(scan['coverage_gaps'][0]['reason'],'unresolved_pagination')
        with self.assertRaisesRegex(ValueError,'binding_changed'):
            I.inspect_document(self.doc,dict(self.meta, folder_id='other'),None,{},'today')

    def test_raw_patch_refuses_analyst_native_replacement_and_placement_only_edits(self):
        adapter = object.__new__(N.NativeAdapter)
        adapter.target = N.TargetConfig(self.target['origin'],'testing','doc','draft','model','viewer',None)
        adapter.root = self.root
        R._save(self.root, {'asset':self.stamp})
        self.tile['visConfig'] = {'visConfig':{'visType':'basic','config':{'mark':'line'}}}
        self.state['queryPresentations']['order'] = ['1','2']
        for payload in ({'containers':list(reversed(self.state['containers']))},
                        {'queryPresentations':{'order':['2','1']}},
                        {'queryPresentations':{'data':{'1':{'type':'query','query':self.tile['query']}}}}):
            with self.assertRaisesRegex(ValueError, 'external_presentation'):
                adapter._raw_chart_guard(payload,self.state)

    def test_looker_renderer_policy_skips_net_new_enhancement_and_redesign(self):
        adapter = object.__new__(N.NativeAdapter)
        adapter.target = N.TargetConfig(self.target['origin'], 'testing', 'doc', 'draft', 'model', 'viewer', None)
        tile = {'type': 'query', 'query': {'fields': ['sales']},
                'visConfig': {'visConfig': {'visType': 'markdown', 'config': {}}}}
        payload = {'queryPresentations': {'data': {'3': tile}}}
        for mode, treatment in (('net-new', None), ('enhancement', None), ('migration', 'redesign')):
            with self.subTest(mode=mode):
                adapter.root = self.root.parent / mode
                R.P.init(adapter.root, 'Independent design', mode, 'dashboard', migration_treatment=treatment)
                # These routes can author a dashboard without a Looker renderer inventory.
                requirements = {'source_files': [{}, {'path': 'unused-looker-inventory.json'}]}
                adapter._raw_chart_guard(payload, self.state, requirements=requirements)

    def test_uncompiled_looker_dashboard_cannot_substitute_custom_or_move_unclaimed_markdown(self):
        adapter = object.__new__(N.NativeAdapter)
        adapter.target = N.TargetConfig(self.target['origin'], 'testing', 'doc', 'draft', 'model', 'viewer', None)
        adapter.root = self.root
        requirements = {'source_files': [{}, {'path': 'inventory.json'}]}
        R.P.write_json(self.root / 'inventory.json', {'source': {'platform': 'looker'}})
        original = copy.deepcopy(self.state)
        for renderer in ('markdown', 'vegalite', 'omni-custom-vis', 'omni-kpi', 'basic'):
            with self.subTest(renderer=renderer):
                tile = {'type': 'query', 'query': {'fields': ['sales']},
                        'visConfig': {'visConfig': {'visType': renderer, 'config': {}}}}
                with self.assertRaisesRegex(ValueError, 'compile-visual'):
                    adapter._raw_chart_guard({'queryPresentations': {'data': {'3': tile}}},
                                             self.state, requirements=requirements)
        seed = {'type':'query', 'query':{'fields':['sales']}, 'prefersChart':False,
                'visConfig':{'chartType':'table', 'visConfig':{'visType':'omni-table','config':{}}}}
        adapter._raw_chart_guard({'queryPresentations':{'data':{'3':seed}}}, self.state, requirements=requirements)
        self.assertEqual(self.state, original)
        markdown = {'type': 'query', 'query': {'fields': ['sales']},
                    'visConfig': {'visConfig': {'visType': 'markdown', 'config': {}}}}
        self.state['queryPresentations']['data']['1'] = markdown
        self.assertEqual(I.drift(self.state, preserve_markdown=True)['protected'], {'1': 'unverified'})
        with self.assertRaisesRegex(ValueError, 'external_presentation_layout'):
            adapter._raw_chart_guard({'containers': []}, self.state, requirements=requirements)
        adapter._raw_chart_guard({'description': 'Description only'}, self.state, requirements=requirements)
        R.P.write_json(self.root / 'inventory.json', {'source': {'platform': 'tableau'}}, replace=True)
        adapter._raw_chart_guard({'queryPresentations': {'data': {'3': markdown}}},
                                 self.state, requirements=requirements)

    def test_markdown_kpi_on_first_enrollment_is_preserved_but_native_numbers_can_be_compiled(self):
        data = self.state['queryPresentations']['data']
        data['1']['visConfig'] = {'chartType': 'kpi', 'visConfig': {'visType': 'omni-kpi',
            'markdownConfig': [{'type': 'markdown', 'config': {'markdown': '**Custom label**'}}]}}
        data['2'] = copy.deepcopy(data['1'])
        data['2']['visConfig']['visConfig']['markdownConfig'] = [{'type': 'number', 'config': {
            'field': {'field': {'name': 'calendar_day'}}}}]
        self.assertEqual(I.drift(self.state, preserve_markdown=True)['protected'], {'1': 'unverified'})
        with self.assertRaisesRegex(ValueError, 'external_presentation_write'):
            I.check_writes(self.target, 'r', self.state, {'queryPresentations': {'data': {'1': data['2']}}},
                           None, preserve_markdown=True)
        update = {'queryPresentations': {'data': {'2': data['1']}}}
        with self.assertRaisesRegex(ValueError, 'compile-visual'):
            N._check_uncompiled_chart_patch(update, self.state, looker_preserve=True)

    def test_override_requires_exact_named_authority_at_write(self):
        row = {'query_key':'1', 'approver':'analyst', 'reference':'review', 'tile_sha256':I.digest(self.tile)}
        payload = {'queryPresentations':{'data':{'1':dict(self.tile, visConfig={})}}}
        for verify in (None, lambda _:False):
            with self.assertRaisesRegex(ValueError, 'host_verification'):
                I.confirm_overrides([row],self.target,'candidate',payload,verify)
        verify = Mock(return_value=True)
        I.confirm_overrides([row],self.target,'candidate',payload,verify)
        decision = verify.call_args.args[0]
        self.assertEqual(decision['approver'],'analyst')
        self.assertEqual(decision['after_sha256'],I.digest(payload['queryPresentations']['data']['1']))

    def test_live_revision_changed_after_listing_drops_stale_observation(self):
        page = Mock(side_effect=[{'records':[self.meta], 'pageInfo':{'hasNextPage':False}},
                                 {'records':[dict(self.meta,revision='changed')], 'pageInfo':{'hasNextPage':False}}])
        report = I.audit(self.target['origin'],['folder'],page,lambda *args:self.doc,{},{},'today',confirm_listing=True)
        self.assertEqual(report['status'],'incomplete')
        self.assertEqual(report['tiles'],[])
        self.assertEqual(report['coverage_gaps'][0]['reason'],'folder_or_revision_changed')
