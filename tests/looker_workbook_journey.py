"""Offline CLI round trip with a caller-selected local DMA checkout and synthetic data only."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

loader = spec_from_file_location('pilot_inputs', Path(__file__).with_name('test_looker_workbook_audit.py'))
fixtures = module_from_spec(loader)
loader.loader.exec_module(fixtures)
loader = spec_from_file_location('pilot_route', Path(__file__).with_name('migration_route_fixture.py'))
route = module_from_spec(loader)
loader.loader.exec_module(route)


class PilotJourney(unittest.TestCase):
    def cli(self, *args, valid=True):
        result = subprocess.run([sys.executable, '-I', '-S', '-B', *map(str, args)],
                                capture_output=True, text=True, timeout=30)
        if valid:
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            self.assertFalse(summary['authorization_granted'])
            self.assertFalse(summary['production_ready'])
            return summary
        else:
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_looker_regression_handoff(self):
        # Exercise both packaged verifiers against the very same issued receipt.
        # All source, query, identity and model observations come from test fixtures.
        loader = spec_from_file_location('wave_inputs', Path(__file__).with_name('test_wave_parity_bridge.py'))
        bridge = module_from_spec(loader)
        loader.loader.exec_module(bridge)
        capture = bridge.BridgeTests()
        self.addCleanup(capture.doCleanups)
        capture.setUp()
        registration = bridge.bridge.migration_portfolio([(capture.adapter, 'current')])
        self.addCleanup(sys.path.__setitem__, slice(None), sys.path[:])
        sys.path.insert(0, str(self.dma.parents[3] / 'tests'))
        import test_looker_regression as dma
        pilot = dma.pilot
        audit, baseline = pilot.case()
        doc = audit['documents'][0]
        baseline.update(capture.main)
        audit['target'] = {k: baseline[k] for k in ('instance_url','model_id')}
        doc['target']['origin'] = capture.main['instance_url']
        doc['source'].update(origin=capture.adapter.capture['request']['source_instance'],
                             dashboard_id=capture.case['dashboard_id'])
        audit['baseline_sha256'] = doc['baseline_sha256'] = dma.W.digest(baseline)
        doc['capture_sha256'] = capture.manifest['capture']['sha256']
        scope = doc['scope_sha256'] = dma.W.digest({k: doc[k] for k in pilot.planner.PINS})
        doc['tiles']['tile']['scope_sha256'] = scope
        edit = doc['edits'][0]
        edit['id'] = dma.W.digest([scope, edit['path'], edit['kind'], edit['field'], None])
        plan = pilot.planner.prepare_branch(pilot.seal(audit), baseline, 'dev', 'current', registration)['proposal']
        host = dma.branch(plan)
        # Exercise the private, revision-bound handoff without a live grant.
        import test_looker_wave_host as scoped
        material = bridge.bridge.private_regression_inputs([(capture.adapter, 'current')], mode='simulation')
        request = dict(plan, action='regress')
        operator = scoped.Operator(request)
        validate = host.validate_model
        host.validate_model = lambda target, branch: dict(validate(target, branch), issues=[], warnings=0, errors=0)
        adapter = scoped.LookerWaveHost(request, host, operator, material)
        result = dma.W.execute(request, adapter)
        checked = bridge.bridge.W.verify_receipt(json.loads(json.dumps(result)), request)
        self.assertEqual(checked['observed_status'], 'regression_verified', result.get('finding'))
        self.assertEqual(result['regression']['data_calls'], 0)
        self.assertIn(result['regression']['checks_sha256'], operator.store)
        self.assertNotIn('principal_ref', json.dumps(result))
        host.validate_model = validate
        receipt = dma.run(plan, host)
        output = bridge.bridge.W.verify_receipt(json.loads(json.dumps(receipt)), dict(plan, action='merge'))
        self.assertEqual(output['observed_status'], 'merged_verified')
        self.assertEqual(output['case_status_counts']['unaffected'], 1)
        self.assertFalse(host.queries or host.compare_counts)
        self.assertFalse(output['external_authorization_conferred'])

    def test_both_clis(self):
        for promote in (False, True):
            with self.subTest(promote=promote), TemporaryDirectory() as folder:
                root = Path(folder).resolve() / 'Looker pilot'
                fixtures.pinned(root, 2, promote=promote)
                def snapshot():
                    return {p.relative_to(root): fixtures.P.digest(p.read_bytes())
                            for p in root.rglob('*') if p.is_file()}
                before = snapshot()
                command = [fixtures.SCRIPT, '--project', root, '--captures', 'evidence/captures.json']
                self.cli(*command, '--output', 'evidence/audit.json')
                evidence = root / 'evidence'
                review = evidence / 'review.json'
                dma = [self.dma, '--audit', evidence / 'audit.json', '--baseline', evidence / 'baseline.json',
                       '--output', review]
                self.cli(*dma)
                original = review.read_bytes()
                self.cli(*dma, valid=False)
                self.assertEqual(review.read_bytes(), original)
                recap = self.cli(*command, '--review', 'evidence/review.json', '--output', 'evidence/recap.json')
                self.assertEqual((recap['status'], recap['expected_documents'], recap['inspected_documents']),
                                 ('review_only', 2, 2))
                self.assertEqual(snapshot(), {**before, **{Path('evidence') / (k + '.json'):
                    fixtures.P.digest((evidence / (k + '.json')).read_bytes()) for k in ('audit','review','recap')}})
                model = fixtures.P.read_json(review)[0]['model']
                summary = fixtures.P.read_json(evidence / 'recap.json')[0]
                self.assertFalse(summary['production_ready'])
                self.assertEqual(len(summary['documents']), 2)
                if promote:
                    self.assertEqual(list(model['changes']), ['orders.view'])
                    field = json.loads(model['changes']['orders.view'])['measures']['total']
                    self.assertIs(field['hidden'], True)
                    for doc in summary['documents']:
                        self.assertEqual(doc['sequence'][0], 'branch_candidate')
                        self.assertEqual(doc['bindings'][0]['owner_review_only'], ['1'])
                        self.assertEqual(doc['bindings'][0]['tiles'], [])
                else:
                    self.assertEqual(model['changes'], {})
                    self.assertTrue(all(d['sequence'][0] == 'verify_existing_model' for d in summary['documents']))
                # A previous assessment cannot be carried over to a changed audience.
                index = evidence / 'captures.json'
                spec = fixtures.P.read_json(index)[0]
                spec['audience'] = 'viewer'
                fixtures.P.write_json(index, spec, replace=True)
                self.cli(*command, '--review', 'evidence/review.json', valid=False)

    def test_saved_audience_and_missing_captures_remain_visible_at_every_step(self):
        for missing in (0, 1, 2):
            with self.subTest(missing=missing), TemporaryDirectory() as folder:
                base = Path(folder).resolve()
                _, source, target = route.capture(base)
                source.update(platform='looker', asset_type='dashboard', source_ids=['1', '2'],
                              revision='look-r1', audience='viewer')
                target.update(model='model', revision='main-1')
                root = base / 'Looker pilot'
                spec = fixtures.pinned(root, 2, promote=True, assessment=route.save(base, source, target))
                self.assertEqual(spec['audience'], 'querier')
                for doc in spec['documents'][:missing]:
                    doc['pin']['sha256'] = '0' * 64
                evidence = root / 'evidence'
                fixtures.P.write_json(evidence / 'captures.json', spec, replace=True)
                command = [fixtures.SCRIPT, '--project', root, '--captures', 'evidence/captures.json']
                audit = self.cli(*command, '--output', 'evidence/audit.json')
                plan = self.cli(self.dma, '--audit', evidence / 'audit.json', '--baseline', evidence / 'baseline.json',
                                '--output', evidence / 'review.json')
                recap = self.cli(*command, '--review', 'evidence/review.json', '--output', 'evidence/recap.json')
                saved = fixtures.P.read_json(evidence / 'recap.json')[0]
                for step in (audit, plan, recap, saved):
                    self.assertEqual((step['expected_documents'], step['inspected_documents']), (2, 2 - missing))
                    self.assertEqual(step['questions'], audit['questions'])
                    self.assertEqual(step.get('coverage_gaps', step['gaps']), audit['gaps'])
                    if missing:
                        self.assertEqual(step['status'], 'incomplete')
                self.assertEqual(len(audit['gaps']), missing)
                self.assertEqual(plan['holds'], recap['holds'])
                self.assertGreaterEqual(recap['holds'], 2)
                self.assertEqual(len(audit['questions']), int(missing < 2))
                for doc in saved['documents']:
                    self.assertEqual((doc['audience'], doc['workbook_verdict']), ('viewer', 'block'))
                    self.assertIn('reconcile_audience', doc['holds'])
                    self.assertIn('reconcile_audience', plan['assets'][doc['document_id']]['holds'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', required=True, type=Path)
    args = parser.parse_args()
    PilotJourney.dma = args.dma_checkout.resolve() / 'skills/data-model-accelerator/scripts/looker_workbook_plan.py'
    unittest.main(argv=[sys.argv[0]])
