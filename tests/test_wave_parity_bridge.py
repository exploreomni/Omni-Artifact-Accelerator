"""A checked AA comparison can satisfy one exact case of a model-wave regression."""
import copy
import importlib.util
from pathlib import Path
import unittest

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TESTS=Path(__file__).resolve().parent
fixtures=load('wave_bridge_fixtures',TESTS/'test_looker_parity.py')
bridge=load('wave_bridge_test',TESTS.parent/'skills/omni-bi-engineer/scripts/omni_wave_parity.py')


class BridgeTests(unittest.TestCase):
    def setUp(self):
        f=fixtures.Parity('test_runner_to_cli_cross_platform_comparison_and_scope_drift')
        f.setUp(); self.addCleanup(f.doCleanups)
        self.f=f
        self.manifest=f.mapping()
        self.main={k:self.manifest['target'][k] for k in ('instance_url','model_id','branch_id')}
        self.path=f.root/'spec.json'
        out=f.root/'run'
        original=f.host.observe
        def observe(side,auth,file):
            value=original(side,auth,file)
            if side=='target':
                value['model_revision']=7
            return value
        f.host.observe=observe
        fixtures.A.run_bound(f.root,self.manifest,f.key,f.host,out)
        self.manifest['cases'][f.key]['observation']=f.pin(out/'observation.json')
        f.file(self.path.name,self.manifest)
        self.adapter=bridge.LookerWave(self.path,self.main)
        self.case=self.adapter.baseline(f.key,'current')

    def test_multiset_tolerance_raw_hash_difference_and_bound_revision(self):
        aa=fixtures.A.compare(self.path)
        self.assertEqual(aa['status'],'matched',aa)
        self.assertNotEqual(aa['cases'][0]['source_sha256'],aa['cases'][0]['target_sha256'])
        found=self.adapter.compare_main([self.case],7,mode='simulation')[self.case['case_id']]
        self.assertEqual(found['actual_sha256'],self.case['expected_sha256'])
        self.assertEqual(found['model_revision'],7)
        self.assertNotEqual(self.case['case_id'],self.adapter.baseline(self.f.key,'earlier')['case_id'])
        for case,revision,mode,error in [
                ({**self.case,'state_sha256':'a'*64},7,'simulation','case_changed'),
                (self.case,'7','simulation','revision_or_context'),
                (self.case,7,'qualified_host','evidence_mode')]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError,error):
                self.adapter.compare_main([case],revision,mode=mode,authenticate=lambda _:True)

    def test_private_inputs_pin_exact_request_state_and_prior_parity(self):
        groups = [(self.adapter, 'current')]
        handoff = bridge.private_regression_inputs(groups, mode='simulation')
        cid = self.case['case_id']
        self.assertEqual(handoff['portfolio']['cases'], [self.case])
        self.assertEqual(set(handoff['prior']), {cid})
        request = handoff['requests'][cid]
        self.assertEqual(request['principal_ref'], 'subject-b')
        self.assertEqual(request['binding']['numeric_fields'], ['Count'])
        self.assertEqual(bridge.W.digest(request['query_proof']), self.case['query_sha256'])
        self.assertEqual(fixtures.F.sha(dict(query=request['binding']['query'], resultType='csv',
                                             formatResults=False)), request['query_proof']['target_request_sha256'])
        self.assertNotIn('requests', bridge.migration_portfolio(groups))
        initial = bridge.private_regression_inputs(groups, mode='simulation', initial_waves=['current'])
        self.assertFalse(initial['prior'])
        with self.assertRaisesRegex(ValueError, 'parity_evidence_mode'):
            bridge.private_regression_inputs(groups, mode='qualified_host', authenticate=lambda _:True)
        self.f.file(self.path.name, {**self.manifest, 'changed':True})
        with self.assertRaisesRegex(ValueError, 'spec_changed'):
            bridge.private_regression_inputs(groups, mode='simulation')

    def test_saved_branch_registration_reopens_pins_and_never_dispatches(self):
        target = dict(self.main, branch_id='review')
        calls = list(self.f.host.calls)
        def read(**changes):
            options = dict(target=target, wave_id='current', mode='simulation')
            return bridge.branch_registration([(self.adapter, 'current')], **{**options, **changes})
        result = read()
        self.assertEqual(result['portfolio']['cases'], [self.case])
        self.assertEqual(result['inputs']['target'], self.main)
        self.assertEqual(result['looker_regression']['sample_size'], 3)
        self.assertFalse(result['looker_regression']['full_sweep'])
        self.assertEqual(result['looker_regression']['bindings'], result['inputs']['bindings'])
        for change in [dict(target=self.main), dict(target=dict(target, model_id='other')),
                       dict(wave_id='unregistered'), dict(mode='qualified_host')]:
            with self.assertRaises(ValueError):
                read(**change)
        self.f.file(self.path.name, {**self.manifest, 'changed': True})
        with self.assertRaisesRegex(ValueError, 'spec_changed'):
            read()
        self.assertEqual(self.f.host.calls, calls)

    def test_different_origin_branch_scope_and_changed_comparison_policy(self):
        for main in [{**self.main,'instance_url':'https://elsewhere.omni.test'},{**self.main,'branch_id':'dev'}]:
            with self.assertRaisesRegex(ValueError,'main_destination'):
                bridge.LookerWave(self.path,main)
        with self.assertRaisesRegex(ValueError,'case_scope'):
            self.adapter.compare_main([],7,mode='simulation')
        changed=copy.deepcopy(self.manifest)
        changed['cases'][self.f.key]['columns'][1]['absolute_tolerance']='0.02'
        self.f.file(self.path.name,changed)
        with self.assertRaisesRegex(ValueError,'spec_changed'):
            self.adapter.compare_main([self.case],7,mode='simulation')
        with self.assertRaisesRegex(ValueError,'case_changed'):
            bridge.LookerWave(self.path,self.main).compare_main([self.case],7,mode='simulation')


if __name__ == '__main__':
    unittest.main()
