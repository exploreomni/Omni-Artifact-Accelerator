"""Private build provenance, batch idempotence, and target drift through the planner."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/dashboard_rebuild.py'
loader = importlib.util.spec_from_file_location('tested_dashboard_rebuild', SCRIPT)
R = importlib.util.module_from_spec(loader)
loader.loader.exec_module(R)


class RebuildTests(unittest.TestCase):
    def test_reviewed_renderer_inputs_accept_optional_matching_byte_counts(self):
        pins = {key: {'path': key + '.json', 'sha256': 'a' * 64, 'bytes': 40}
                for key in ('bindings', 'fidelity')}
        spec = copy.deepcopy(pins)
        spec['bindings'].pop('bytes')
        self.assertTrue(R.reviewed_bindings({'pins': pins}, spec))
        spec['fidelity']['bytes'] += 1
        self.assertFalse(R.reviewed_bindings({'pins': pins}, spec))
        spec['fidelity'] = dict(pins['fidelity'], path='another.json')
        self.assertFalse(R.reviewed_bindings({'pins': pins}, spec))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / 'engagement'
        R.P.init(self.root,'Portfolio', 'migration','dashboard','none',migration_treatment='preserve')
        self.target = dict(origin='https://target.invalid',document_id='doc',folder_id='folder',owner_id='owner')
        self.source = dict(origin='https://source.invalid',dashboard_id='src',platform='looker')
        capture = self.pin('capture',{'schema_version':'looker-visual-capture.v1','source':{
            'identity':{'source_instance':self.source['origin'],'dashboard_id':'src'}}})
        self.doc = {'phase':'published', 'candidate_sha256':'0'*64, 'target':dict(self.target, revision='first'),
                    'state':{'queryPresentations':{'data':{'1':{
                        'type':'query', 'query':{'fields':['view.field'],'filters':{'active':True}}}}}}}
        self.asset = dict(source=self.source,target=self.target,capture=capture,published=self.pin('initial',self.doc))
        self.port = {'schema_version':'dashboard-rebuild-portfolio.v1','assets':[self.asset]}
        self.ver = R.builder_sha256()
        self.updated = dict(self.doc['state']['queryPresentations']['data']['1'],visConfig={'chartType':'table'})
        self.payload = {'queryPresentations':{'data':{'1':self.updated}}}
        bindings = self.pin('bindings',{'placements':[]})
        fidelity = self.pin('fidelity',{'assets':[]})
        self.provenance = {'schema_version':'dashboard-native-build.v1','builder_sha256':self.ver,
                           'target':self.target,'revision':'first','document_sha256':R.hash_json(self.doc['state']),
                           'dashboard_id':'src','capture_sha256':capture['sha256'],
                           'pins':{'fidelity':fidelity,'bindings':bindings,'payload':self.pin('payload',self.payload),
                                   'ownership':self.pin('ownership',{'query_keys':['1'],'container_keys':[],
                                       'control_ids':[],'metadata':[],'settings':[],'tab_order':False,'control_order':False})}}
        self.report = {'phase':'published','status':'verified','target':dict(self.target,revision='next'),
                       'candidate_sha256':'2'*64,'element_ids':['a'],'capture_sha256':capture['sha256'],
                       'fidelity_sha256':fidelity['sha256'],'dashboard_id':'src','evidence_sha256':'1'*64}
        final = dict(self.doc,state=self.payload,target=self.report['target'],candidate_sha256=self.report['candidate_sha256'])
        self.after = self.pin('final',final)
        self.delivery = {'source':self.source,'previous_stamp_sha256':None,'build':self.pin('build',self.provenance),
                         'review':self.pin('review',{'readback':self.after,'candidate_sha256':final['candidate_sha256'],
                                                      'bindings':bindings,'fidelity':fidelity})}
        candidate = dict(R.pinned_doc(self.root,self.delivery['review']),
                         readback=self.pin('candidate-state',dict(final,phase='candidate')))
        self.prepared = dict(self.delivery,review=self.pin('candidate-review',candidate))

    def pin(self, name, value):
        raw = json.dumps(value).encode()
        path = 'evidence/'+name+'.json'
        (self.root / path).write_bytes(raw)
        return {'path':path,'sha256':R.P.digest(raw)}

    def workbook_fixture(self, restored=False):
        """Bind independent published states and a newly captured workbook to the same candidate."""
        self.doc['state'].update(identifier='doc', modelId='model', workbookModelId='A')
        self.asset['published'] = self.pin('before-wb', self.doc)
        self.provenance['document_sha256'] = R.hash_json(self.doc['state'])
        self.delivery['build'] = self.prepared['build'] = self.pin('build-wb', self.provenance)
        actual = R.pinned_doc(self.root, self.after)
        actual['state'].update(identifier='doc', modelId='model', workbookModelId='B')
        self.after = self.pin('after-wb', actual)
        post = R.pinned_doc(self.root, self.delivery['review'])
        self.delivery['review'] = self.pin('wb-review', dict(post, readback=self.after))
        candidate = dict(actual, phase='candidate', state=dict(actual['state'], workbookModelId='A'))
        self.prepared['review'] = self.pin('wb-stage', dict(post, readback=self.pin('wb-candidate', candidate)))
        baseline = dict(instance_url=self.target['origin'], model_id='model', revision='main', branch_id=None,
                        schema={}, authored={}, resolved={'view.view': '{"dimensions":{"field":{"sql":"FIELD"}}}'})
        edits = {'view.view': {'dimensions': {'field': {'sql': 'OTHER_FIELD'}}}} if restored else {}
        layer = dict(id='B', revision='layer2', model_id='model', authored=edits, complete=True,
                     baseline_sha256=R.hash_json(baseline), document_id='doc', document_revision='next')
        observed = dict(actual, access_sha256='a'*64, layer=layer, drafts=[], dependencies_complete=True,
                        helper_paths=[], source=self.source)
        asset = dict(self.asset, capture_sha256=self.asset['capture']['sha256'], source_revision='r1')
        page = dict(records=[actual['target']], pageInfo={'hasNextPage': False})
        spec = dict(schema_version='looker-workbook-pilot.v1', project_id=R.P.load_project(self.root)[1]['id'],
                    baseline=self.pin('wb-base', baseline), assets=[asset], audience='viewer',
                    pages=[dict(folder_id='folder', cursor=None, pin=self.pin('wb-page', page))],
                    documents=[dict(folder_id='folder', document_id='doc', pin=self.pin('wb-doc', observed))])
        audit = R.sibling('looker_workbook_audit')
        scope = audit.audit_captures(self.root, spec)['documents'][0]['scope_sha256']
        observed['access_inspection'] = dict(scope_sha256=scope, complete=True, warnings=[])
        spec['documents'][0]['pin'] = self.pin('wb-warnings', observed)
        self.delivery['workbook_captures'] = self.pin('wb-captures', spec)
        return audit

    def test_cli_private_queue_and_limit(self):
        portfolio = self.pin('portfolio',self.port)
        cmd = [sys.executable,'-I','-S','-B',str(SCRIPT),'--project',str(self.root),'plan',
               '--portfolio',portfolio['path'],'--limit','1']
        result = subprocess.run(cmd,capture_output=True,text=True,check=True)
        queue = json.loads(result.stdout)
        self.assertEqual(queue['assets'][0]['action'],'qualify_legacy_build')
        self.assertTrue(queue['assets'][0]['in_batch'])
        self.assertFalse(queue['publication_authorized'])
        other = copy.deepcopy(self.asset)
        other['source']['dashboard_id'] = 'other'
        with self.assertRaisesRegex(ValueError,'duplicate_dashboard_binding'):
            R.plan(self.root,dict(self.port,assets=[self.asset,other]))
        with self.assertRaisesRegex(ValueError,'batch_limit'):
            R.plan(self.root,self.port,limit=0)
        self.assertFalse((self.root/R.STATE).exists())

    def test_look_and_dashboard_with_same_id_keep_distinct_receipts(self):
        source = dict(platform='looker',origin=self.source['origin'],look_id=self.source['dashboard_id'])
        look = dict(self.asset,source=source,target=dict(self.target,document_id='look'))
        self.assertEqual(len(R.asset_roster(dict(self.port,assets=[look,self.asset]))),2)
        self.assertEqual(R.identity(self.asset),R.hash_json(self.source))
        with self.assertRaisesRegex(ValueError,'single_look_capture_required'):
            R.source_matches(self.root,look)
        look['capture']=self.pin('single-look',{'schema_version':'looker-visual-capture.v1','source':{
            'identity':{'source_instance':source['origin'],'dashboard_id':'parent'},
            'dashboard_export':{'id':'parent','dashboard_elements':[{'id':'slot','look_id':source['look_id']}]}}})
        self.assertEqual(R.source_matches(self.root,look),'parent')
        source['look_id']='another'
        with self.assertRaisesRegex(ValueError,'single_look_capture_required'):
            R.source_matches(self.root,look)

    def test_verified_stamp_retry_drift_and_source_change(self):
        audit = self.workbook_fixture()
        old, new = copy.deepcopy(self.doc['state']), copy.deepcopy(self.doc['state'])
        old['queryPresentations']['data']['1']['model_extension_id'] = 'A'
        new['workbookModelId'] = 'B'
        new['queryPresentations']['data']['1']['model_extension_id'] = 'B'
        self.assertEqual(R._compare_workbook_binding(old, new), old)
        self.assertEqual(new['queryPresentations']['data']['1']['model_extension_id'], 'B')
        for unrelated in ('A', 'another-model'):
            new['queryPresentations']['data']['1']['model_extension_id'] = unrelated
            with self.assertRaisesRegex(ValueError, 'published_workbook_reference_changed'):
                R._compare_workbook_binding(old, new)
        render = Mock()
        self.report['custom_charts']=[{'tile_key':'1','post_publish_hover':'verified'}]
        render.review.return_value = self.report
        with patch.object(R,'sibling',side_effect=lambda n: render if n == 'dashboard_render' else audit), \
                patch.object(R,'freeze_check') as freeze:
            stamp = R.record(self.root,self.port,self.delivery)
            self.assertEqual(R.registry(self.root)[R.hash_json(self.source)]['custom_charts'],self.report['custom_charts'])
            self.assertEqual(freeze.call_args.args[-1],self.report['candidate_sha256'])
            self.assertEqual(R.record(self.root,self.port,self.delivery)['status'],'already_recorded')
            self.assertEqual(R.plan(self.root,self.port)['assets'][0]['action'],'target_drift')
            self.asset['published'] = self.after
            self.assertEqual(R.plan(self.root,self.port)['assets'][0]['action'],'current')
            with patch.object(R,'builder_sha256',return_value='3'*64):
                self.assertEqual(R.plan(self.root,self.port)['assets'][0]['action'],'rebuild')
            original = R.pinned_doc(self.root,self.asset['capture'])
            self.asset['capture'] = self.pin('fresh',dict(original,version=2))
            self.assertEqual(R.plan(self.root,self.port)['assets'][0]['action'],'requalify_source')
            self.asset['target'] = dict(self.target, owner_id='new-owner')
            self.assertEqual(R.plan(self.root,self.port)['assets'][0]['action'],'owner_review')
            self.assertEqual(R.registry(self.root)[R.hash_json(self.source)]['revision'],'next')
            self.assertEqual(len(stamp['stamp_sha256']),64)

    def test_no_stamp_from_held_candidate_unfrozen_payload_or_stale_receipt(self):
        render = Mock()
        with patch.object(R,'sibling',return_value=render):
            for changes in ({'phase':'candidate'},{'dashboard_id':'different'},{'status':'held'}):
                render.review.return_value = dict(self.report,**changes)
                with self.assertRaisesRegex(ValueError,'verified_owned_published'):
                    R.record(self.root,self.port,self.delivery)
            render.review.return_value = self.report
            with self.assertRaisesRegex(ValueError,'published_candidate_not_current'):
                R.record(self.root,self.port,self.delivery)
            self.delivery['build'] = self.pin('old',dict(self.provenance,builder_sha256='4'*64))
            with self.assertRaisesRegex(ValueError,'builder_provenance'):
                R.record(self.root,self.port,self.delivery)
        self.assertFalse((self.root/R.STATE).exists())

    def test_batch_denial_conflict_and_uncertain_publication(self):
        renderer = Mock()
        renderer.review.return_value = dict(self.report,phase='candidate')
        host = Mock()
        host.list_drafts.return_value = []
        host.prepare_candidate.return_value = self.prepared
        host.observe_published.return_value = self.asset['published']
        gate = {'release_ready':True,'required':True,'candidate_sha256':self.report['candidate_sha256']}
        with patch.object(R,'sibling',return_value=renderer), patch.object(R,'freeze_check'), \
                patch.object(R.P,'stage_require',return_value=gate):
            host.authorize_publication.return_value=False
            self.assertEqual(R.run_batch(self.root,self.port,host)['results'][0]['status'],'awaiting_publication_approval')
            host.reserve_once.assert_not_called()
            host.authorize_publication.return_value=True
            host.observe_published.return_value=self.after
            self.assertEqual(R.run_batch(self.root,self.port,host)['results'][0]['status'],'target_drift')
            host.publish_candidate.assert_not_called()
            host.observe_published.return_value=self.asset['published']
            host.reserve_once.side_effect=[True,False]
            host.publish_candidate.side_effect=TimeoutError()
            for _ in range(2):
                out=R.run_batch(self.root,self.port,host)
                self.assertEqual(out['results'][0]['status'],'reconciliation_required')
            host.publish_candidate.assert_called_once()
            self.assertEqual(host.reserve_once.call_args_list[0],host.reserve_once.call_args_list[1])
            self.assertFalse((self.root/R.STATE).exists())

    def test_helper_only_changes_target_enrolled_generated_keys(self):
        def enroll(state, generated):
            observed = dict(self.doc,state=state)
            self.asset['published'] = self.pin('helper-live',observed)
            parts = R.builder_parts()
            stamp = dict(source=self.source,target=self.target,revision='first',
                         capture_sha256=self.asset['capture']['sha256'],document_sha256=R.hash_json(state),
                         builder_parts=dict(parts,custom_charts='older'), builder_sha256='prior-version',
                         structure_sha256=R.CHARTS.structural_digest(state),
                         tiles=R.CHARTS.publication_tiles(state,None,generated,generated,'prior-version'))
            R._save(self.root,{R.hash_json(self.source):stamp})
            return R.plan(self.root,self.port)['assets'][0]
        basic = copy.deepcopy(self.doc['state'])
        self.assertEqual(enroll(basic,[])['action'],'current')
        coded = copy.deepcopy(basic)
        tile = coded['queryPresentations']['data']['1']
        tile['visConfig'] = {'visConfig':{'visType':'vegalite','config': R.CHARTS.rules().stamp_config({'mark':'bar'})}}
        coded['queryPresentations']['data']['2'] = copy.deepcopy(tile)
        result = enroll(coded,['1'])
        self.assertEqual(result['action'],'rebuild')
        self.assertEqual(result['helper_recheck_keys'],['1'])
        self.assertEqual(result['tile_drift']['protected'],{'2':'unverified'})

    def test_late_http_conflict_preserves_reservation_and_processes_remaining_documents(self):
        host, renderer = Mock(), Mock()
        prepared, documents, reviews, assets = {}, {}, {}, []
        for i in range(3):
            suffix = str(i)
            source = dict(self.source, dashboard_id='source'+suffix)
            target = dict(self.target, document_id='target'+suffix)
            original = dict(self.doc,target=dict(target,revision='before'))
            published = self.pin('before'+suffix,original)
            capture = self.pin('capture'+suffix,{'schema_version':'looker-visual-capture.v1',
                'source':{'identity':{'source_instance':source['origin'],'dashboard_id':source['dashboard_id']}}})
            asset = dict(self.asset,source=source,target=target,capture=capture,published=published)
            assets.append(asset)
            documents[target['document_id']] = published
            provenance = dict(self.provenance,target=target,revision='before',capture_sha256=capture['sha256'],
                              dashboard_id=source['dashboard_id'])
            info = dict(target=dict(target,revision='after'),phase='candidate',candidate_sha256='2'*64,
                        state=self.payload)
            spec = dict(R.pinned_doc(self.root,self.prepared['review']),readback=self.pin('candidate'+suffix,info),
                        test_document=target['document_id'])
            prepared[target['document_id']] = dict(build=self.pin('b'+suffix,provenance),review=self.pin('r'+suffix,spec))
            reviews[target['document_id']] = dict(self.report, target=info['target'],phase='candidate',
                    capture_sha256=capture['sha256'],dashboard_id=source['dashboard_id'])
        ordered = sorted(assets,key=lambda a:R.hash_json(a['source']))
        blocked = ordered[0]['target']['document_id']
        submitted = set()
        def send(operation):
            doc = operation['target']['document_id']
            submitted.add(doc)
            if doc == blocked:
                raise R.HTTPError('https://target.invalid',409,'draft conflict',{},None)
            return prepared[doc]['review']
        def drafts(target):
            doc = target['document_id']
            if doc == blocked and doc in submitted:
                return [{'identifier':'other-draft','publishedIdentifier':doc,'status':'active','branch':None}]
            return []
        host.list_drafts.side_effect = drafts
        host.prepare_candidate.side_effect = lambda op:prepared[op['target']['document_id']]
        host.observe_published.side_effect = lambda target:documents[target['document_id']]
        host.authorize_publication.return_value = host.reserve_once.return_value = True
        host.publish_candidate.side_effect = send
        renderer.review.side_effect = lambda root,spec:reviews[spec['test_document']]
        gate = {'required':True,'release_ready':True,'candidate_sha256':'2'*64}
        with patch.object(R,'sibling',return_value=renderer), patch.object(R,'freeze_check'), \
                patch.object(R.P,'stage_require',return_value=gate), \
                patch.object(R,'record',return_value={'status':'recorded','stamp_sha256':'s'}), \
                patch.object(R.CHARTS,'check_writes',wraps=R.CHARTS.check_writes) as writes:
            batch = R.run_batch(self.root,dict(self.port,assets=assets),host,limit=2)
        self.assertTrue(writes.called and all(c.kwargs['preserve_markdown'] for c in writes.call_args_list))
        self.assertEqual([row['status'] for row in batch['results']],['draft_blocked','recorded','recorded'])
        self.assertEqual(batch['results'][0]['conflict']['drafts'][0]['draft_id'],'other-draft')
        self.assertEqual(len(submitted),3)
        self.assertEqual(host.reserve_once.call_count,3)

    def test_verified_publish_and_no_write_requalification(self):
        audit = self.workbook_fixture()
        host = Mock()
        host.list_drafts.return_value = []
        host.prepare_candidate.return_value = self.prepared
        host.observe_published.side_effect = [self.asset['published'], self.after, self.after]
        host.capture_workbook.return_value = self.delivery['workbook_captures']
        host.authorize_publication.return_value = host.reserve_once.return_value = True
        host.publish_candidate.return_value = self.delivery['review']
        renderer = Mock()
        renderer.review.side_effect = [dict(self.report,phase='candidate'), self.report]
        gate = {'release_ready':True,'required':True,'candidate_sha256':self.report['candidate_sha256']}
        with patch.object(R,'sibling',side_effect=lambda n: renderer if n == 'dashboard_render' else audit), \
                patch.object(R,'freeze_check'), \
                patch.object(R.P,'stage_require',return_value=gate):
            result = R.run_batch(self.root,self.port,host)
            self.assertEqual(result['status'],'complete',result)
            self.assertTrue(result['results'][0]['published_new_revision'])
            host.capture_workbook.assert_called_once()
            self.assertEqual(host.capture_workbook.call_args.args[0]['workbook_model_id'], 'B')
            proof = R.registry(self.root)[R.hash_json(self.source)]['workbook_review']
            self.assertEqual((proof['status'], proof['workbook_model_id']), ('verified', 'B'))
            host.publish_candidate.assert_called_once()
            self.assertEqual(R.run_batch(self.root,self.port,host)['blocked_assets'],1)
            self.asset['published'] = self.after
            self.assertEqual(R.run_batch(self.root,self.port,host)['results'],[])
            version = '5'*64
            baseline = R.pinned_doc(self.root,self.after)
            noop = self.pin('noop-state', dict(baseline, phase='candidate'))
            self.prepared['review'] = self.pin('noop-stage', dict(
                R.pinned_doc(self.root, self.delivery['review']), readback=noop))
            self.provenance.update(builder_sha256=version,revision='next',document_sha256=R.hash_json(baseline['state']))
            self.provenance['pins']['payload'] = self.pin('noop',{})
            self.delivery['build'] = self.pin('noop-build',self.provenance)
            self.prepared['build'] = self.delivery['build']
            host.observe_published.side_effect = [self.after]
            host.review_published.return_value = self.delivery['review']
            renderer.review.side_effect = [dict(self.report,phase='candidate'), self.report]
            with patch.object(R,'builder_sha256',return_value=version):
                result = R.run_batch(self.root,self.port,host)
                self.assertEqual(result['status'],'complete',result)
                self.assertFalse(result['results'][0]['published_new_revision'])
                self.assertEqual(R.run_batch(self.root,self.port,host)['results'],[])
            host.authorize_publication.assert_called_once()
            host.reserve_once.assert_called_once()
            host.publish_candidate.assert_called_once()
            host.capture_workbook.assert_called_once()

    def test_post_publish_hold_reconciles_without_retry_or_stamping_stale_state(self):
        for restored in (False, True):
            with self.subTest(restored=restored):
                audit = self.workbook_fixture(restored)
                host, renderer = Mock(), Mock()
                host.list_drafts.return_value = []
                host.prepare_candidate.return_value = self.prepared
                host.observe_published.side_effect = [self.asset['published'], self.after, self.after]
                host.capture_workbook.return_value = self.delivery['workbook_captures'] if restored else None
                host.authorize_publication.return_value = host.reserve_once.return_value = True
                host.publish_candidate.return_value = self.delivery['review']
                renderer.review.side_effect = [dict(self.report, phase='candidate'), self.report]
                gate = {'release_ready': True, 'required': True, 'candidate_sha256': self.report['candidate_sha256']}
                with patch.object(R, 'sibling', side_effect=lambda n: renderer if n == 'dashboard_render' else audit), \
                        patch.object(R, 'freeze_check'), patch.object(R.P, 'stage_require', return_value=gate):
                    result = R.run_batch(self.root, self.port, host)
                self.assertEqual((result['status'], result['blocked_assets']), ('held', 1))
                row = result['results'][0]
                self.assertTrue(row['published_new_revision'])
                self.assertEqual(row['workbook_review']['status'], 'held')
                if restored:
                    self.assertTrue(row['workbook_review']['dma_review'])
                    self.assertEqual(len(row['workbook_review']['dma_review_edits']), 1)
                    self.assertEqual(row['workbook_review']['counts']['must_promote'], 1)
                    renderer.review.side_effect = [self.report, self.report]
                    path = 'evidence/held-workbook.json'
                    with patch.object(R, 'sibling', side_effect=lambda n: renderer if n == 'dashboard_render' else audit), \
                            patch.object(R, 'freeze_check'):
                        for saved in (True, False):
                            retry = R.record(self.root, self.port, self.delivery, workbook_output=path)
                            self.assertEqual(retry['status'], 'held')
                            self.assertEqual(retry['workbook_review'].get('workbook_report_saved', False), saved)
                    report = R.P.read_json(self.root / path)[0]
                    self.assertEqual(report['audit_sha256'], row['workbook_review']['audit_sha256'])
                    self.assertEqual(report['documents'][0]['edits'][0]['id'], row['workbook_review']['dma_review_edits'][0])
                host.publish_candidate.assert_called_once()
                self.assertFalse((self.root/R.STATE).exists())

    def test_published_filter_drift_and_mismatched_bindings_block_stamp(self):
        renderer = Mock()
        renderer.review.return_value = self.report
        spec = R.pinned_doc(self.root,self.delivery['review'])
        actual = R.pinned_doc(self.root,self.after)
        actual['state']['queryPresentations']['data']['1']['query']['filters'] = {'active':False}
        with patch.object(R,'sibling',return_value=renderer), patch.object(R,'freeze_check'):
            self.delivery['review'] = self.pin('drift-review',dict(spec,readback=self.pin('drift',actual)))
            with self.assertRaisesRegex(ValueError,'published_state_differs'):
                R.record(self.root,self.port,self.delivery)
            self.delivery['review'] = self.pin('swapped',dict(spec,bindings=self.pin('other',{})))
            with self.assertRaisesRegex(ValueError,'builder_provenance'):
                R.record(self.root,self.port,self.delivery)
        self.assertFalse((self.root/R.STATE).exists())

    def test_draft_with_changed_filter_blocks_before_authorization(self):
        renderer, host = Mock(), Mock()
        host.list_drafts.return_value = []
        renderer.review.return_value = dict(self.report,phase='candidate')
        spec = R.pinned_doc(self.root,self.prepared['review'])
        actual = R.pinned_doc(self.root,spec['readback'])
        actual['state']['queryPresentations']['data']['1']['query']['filters'] = {}
        host.prepare_candidate.return_value = dict(self.prepared,review=self.pin('changed-review',
            dict(spec,readback=self.pin('changed-candidate',actual))))
        host.observe_published.return_value = self.asset['published']
        with patch.object(R,'sibling',return_value=renderer), patch.object(R,'freeze_check'):
            result = R.run_batch(self.root,self.port,host)
        self.assertEqual(result['results'][0]['status'],'candidate_content_drift')
        self.assertEqual(result['status'],'held')
        host.authorize_publication.assert_not_called()
        host.publish_candidate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
