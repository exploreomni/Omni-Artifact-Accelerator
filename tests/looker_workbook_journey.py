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


class PilotJourney(unittest.TestCase):
    def cli(self, *args, valid=True):
        result = subprocess.run([sys.executable, '-I', '-S', '-B', *map(str, args)],
                                capture_output=True, text=True, timeout=30)
        if valid:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(json.loads(result.stdout)['authorization_granted'])
        else:
            self.assertNotEqual(result.returncode, 0)

    def test_both_clis(self):
        for promote in (False, True):
            with self.subTest(promote=promote), TemporaryDirectory() as folder:
                root = Path(folder).resolve() / 'project'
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
                self.cli(*dma, valid=False)
                self.cli(*command, '--review', 'evidence/review.json', '--output', 'evidence/recap.json')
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', required=True, type=Path)
    args = parser.parse_args()
    PilotJourney.dma = args.dma_checkout.resolve() / 'skills/data-model-accelerator/scripts/looker_workbook_plan.py'
    unittest.main(argv=[sys.argv[0]])
