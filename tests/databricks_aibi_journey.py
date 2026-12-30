"""Synthetic paired rehearsal. Only the operator chooses the two trusted checkouts."""
import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


TESTS = Path(__file__).resolve().parent
OAA = TESTS.parent / 'skills/omni-artifact-accelerator/scripts'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sample = load(TESTS, 'test_databricks_aibi_capture')
private = load(TESTS, 'private_project')


class Assessment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oa = load(OAA, 'databricks_aibi_migration')
        cls.da = load(DMA, 'databricks_aibi_migration')
        cls.source = load(OAA, 'databricks_aibi_source')
        cls.workbook = load(OAA, 'migration_workbook')

    def setUp(self):
        self.root = private.private_project(self)
        self.file = self.root / 'Café.lvdash.json'
        self.raw = b'\xef\xbb\xbf' + sample.encode(sample.definition())
        self.file.write_bytes(self.raw)
        self.pin = hashlib.sha256(self.raw).hexdigest()
        self.inv = self.capture()
        self.target = dict(schema='omni-model-snapshot.v1', model_id='model', revision='v1',
                           revision_sha256='a'*64, access=[], definitions=[])

    def capture(self, **overrides):
        return self.source.capture_file(self.root, self.file.name, self.pin, source_format='lvdash',
                                        expected=sample.LISTING, **dict(sample.CONTEXT, **overrides))

    def context(self, role='oaa', destination='app', inv=None, selection='selected', start=False):
        inventory = inv or self.inv
        folder = OAA if role == 'oaa' else DMA
        answers = dict(method='accelerator', treatment='preserve', selection=selection,
                       scope_sha256=self.oa.digest(inventory), source_version='draft')
        if start:
            peer = OAA if folder == DMA else DMA
            entry = load(folder, 'accelerator_start').start(
                'migration', source='Databricks AI/BI', route='offline', connections=answers,
                companion_root=peer.parents[1], host='codex')
            self.assertEqual(entry['setup']['pair'], 'compatible_entry')
            self.assertEqual(entry['coordinator'], role)
            self.assertFalse(entry['authorizes_read'] or entry['authorizes_write'] or entry['agents_dispatched'])
            self.assertFalse(entry['setup']['task']['operations'])
            interview = entry['interview']
        else:
            interview = load(folder, 'accelerator_setup').migration_interview(
                'databricks_aibi', answers, (), (), 'offline', {}, guided=True)[0]
        entry = self.oa if role == 'oaa' else self.da
        return entry.context_for(interview, inventory, engagement_id='study', coordinator=role,
                                 instance=sample.CONTEXT['instance'], destination=destination, model_id='model')

    def single(self, role='oaa', start=False):
        context = self.context(role, start=start)
        receipt = self.oa.confirm_one(context, self.inv, 'd1', 'decision-1')
        return context, self.inv, None, None, receipt

    def test_active_pair_returns_one_disposition_from_either_entry(self):
        outcomes = []
        with patch('socket.socket.connect', side_effect=AssertionError('network')), \
                patch('subprocess.Popen', side_effect=AssertionError('external process')):
            for role, entry, other in [('oaa', self.oa, self.da), ('dma', self.da, self.oa)]:
                inputs = self.single(role, start=True)
                current = entry.wave(*inputs)
                pin = entry.retain(self.root / (role + '.json'), current)
                self.assertEqual(other.reopen(self.root / (role + '.json'), pin), current)
                review = self.da.review(pin, *inputs)
                rpin = self.da.retain(self.root / (role + '-review.json'), review)
                recap = other.resume(review, rpin, pin, *inputs)
                self.assertEqual((recap['status'], recap['coordinator'], recap['destination']),
                                 ('resolve_gaps', role, 'app'))
                self.assertEqual((recap['placements'], recap['dependencies']), (7, 1))
                self.assertEqual(len(review['dependencies'][0]['placement_ids']), 6)
                self.assertTrue(recap['blockers'])
                self.assertFalse(recap['target_write_authority'] or recap['migration_accepted']
                                 or recap['execution_performed'])
                self.assertNotIn('SELECT', json.dumps(review))
                outcomes.append([review[k] for k in ('placements', 'dependencies', 'blockers', 'tests')])
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(self.file.read_bytes(), self.raw)

    def test_provisional_scope_and_unconfirmed_destination(self):
        provisional = self.capture(dashboard_id=None, revision=None)
        status = self.oa.inventory_summary(provisional)
        self.assertEqual((status['provisional'], status['pages'], status['placements']), (1, 2, 7))
        with self.assertRaises(ValueError):
            self.context(destination=None)
        path = self.root / 'partial.json'
        self.oa.retain(path, provisional)
        with self.assertRaises(ValueError):
            self.workbook.listing(self.root, dict(source=path.name, access='approved_export', reference='scoped'))

    def test_batch_uses_original_reviewed_rows_only(self):
        inv = self.source.combine([self.inv, self.capture(dashboard_id='d2')])
        self.oa.retain(self.root / 'inventory.json', inv)
        request = dict(source='inventory.json', access='approved_export', reference='scoped')
        self.assertEqual(self.workbook.listing(self.root, request)[0], inv)
        with self.assertRaises(ValueError):
            self.workbook.listing(self.root, dict(request, access='read_only_listing'))
        context = self.context('dma', 'both', inv, 'batch')
        register = self.oa.register
        blank = self.root / 'template.xlsx'
        register.create_workbook(inv, blank)
        headers, rows = register.excel.read(blank.read_bytes())
        filled = []
        for row in rows:
            item = dict(zip(headers, row))
            self.assertFalse(any(item[k] for k in ('Priority order', 'Scope decision', 'Business owner')))
            self.assertNotIn('SELECT', str(item))
            item.update({'Priority order':'1', 'Priority tier':'Tier 1', 'Business owner':'Reviewer',
                         'Scope decision':'Migrate' if item['Source ID'] == 'd2' else 'Defer'})
            filled.append(item)
        tracker = self.root / 'priorities.xlsx'
        tracker.write_bytes(register.excel.build(filled, inv['instance']))
        preview = register.preview(inv, tracker)
        receipt = register.confirm(inv, tracker, None, preview['preview_sha256'], 'batch-1')
        args = context, inv, None, self.target, receipt
        wave = self.da.wave(*args, tracker=tracker)
        self.assertEqual(wave['selected'], [dict(asset_id='d2', asset_type='dashboard', priority=1)])
        pin = self.da.digest(wave)
        report = self.da.review(pin, *args, tracker=tracker)
        self.assertEqual({row['asset_id'] for row in report['placements']}, {'d2'})
        self.assertEqual(self.oa.resume(report, self.da.digest(report), pin, *args,
                                        tracker=tracker)['destination'], 'multiple')
        tracker.write_bytes(blank.read_bytes())
        with self.assertRaises(ValueError):
            self.da.review(pin, *args, tracker=tracker)

    def test_scope_and_return_cannot_drift(self):
        context, inv, _, _, receipt = self.single()
        semantic = dict(schema='databricks-aibi-semantic.v1', instance=inv['instance'],
                        inventory_sha256=self.oa.digest(inv), datasets=[])
        inputs = context, inv, semantic, self.target, receipt
        pin = self.oa.digest(self.oa.wave(*inputs))
        review = self.da.review(pin, *inputs)
        report_pin = self.da.digest(review)
        for i, edits in enumerate((dict(coordinator='dma'), dict(revision='v5'), dict(datasets=[{}]),
                                   dict(revision='v2'), dict(confirmation_ref='different'))):
            changed = list(deepcopy(inputs))
            changed[i].update(edits)
            with self.assertRaises(ValueError):
                self.oa.resume(review, report_pin, pin, *changed)
        for override in (dict(target_write_authority=True), dict(migration_accepted=True),
                         dict(placements=[]), dict(dependencies=[]), dict(execution_performed=True)):
            bad = dict(review, **override)
            with self.assertRaises(ValueError):
                self.oa.resume(bad, self.oa.digest(bad), pin, *inputs)
        with self.assertRaises(ValueError):
            self.oa.review(pin, *inputs)
        with self.assertRaises(ValueError):
            self.da.review('0'*64, *inputs)

    def test_wrong_route_and_changed_original_held(self):
        context, inv, _, _, receipt = self.single()
        for edits in (dict(mode='net-new'), dict(mode='refactor'), dict(source_platform='databricks'),
                      dict(method='importer'), dict(treatment='redesign'), dict(instance='elsewhere'),
                      dict(source_version='published'), dict(destination='app', model_id='other')):
            with self.assertRaises(ValueError):
                self.oa.wave(dict(context, **edits), inv, None, self.target, receipt)
        for name in ('../draft.lvdash.json', '/draft.json', 'child/draft.json', 'notes.txt'):
            with self.assertRaises(ValueError):
                self.source.capture_file(self.root, name, self.pin, source_format='lvdash')
        self.file.write_bytes(self.raw + b' ')
        with self.assertRaises(ValueError):
            self.capture()

    def test_checkpoint_guards(self):
        path = self.root / 'capture.json'
        pin = self.oa.retain(path, self.inv)
        with self.assertRaises((ValueError, FileExistsError)):
            self.da.retain(path, self.inv)
        self.assertEqual(self.da.reopen(path, pin), self.inv)
        path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaises(ValueError):
            self.da.reopen(path, pin)
        for value in (dict(metadata=dict(authorization=None)), [float('nan')]):
            with self.assertRaises(ValueError):
                self.oa.retain(self.root / 'invalid.json', value)
        self.assertFalse((self.root / 'invalid.json').exists())

    def test_chat_decisions_resume_without_new_authority(self):
        folder = self.root / 'Activity review'
        draft = load(DMA, 'interview_draft')
        context = self.context('dma', 'both')
        answers = self.oa.decision_items(context, self.inv, 'decision-1')
        answers.extend(dict(id=k, value=v, status='confirmed', ref='decision-1') for k, v in
                       [('brief', 'Move the activity report'), ('scope', 'Both pages of Activity')])
        saved = draft.save(folder, dict(items=answers))
        self.assertEqual(load(OAA, 'interview_draft').resume(folder), saved)
        summary = (folder / 'decisions.md').read_text(encoding='utf-8')
        self.assertIn('Both pages of Activity', summary)
        self.assertIn('coordinator DMA', summary)
        self.assertNotIn('SELECT', summary)
        self.assertFalse(saved['authorizes_write'] or saved['authorizes_read'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', required=True, type=Path)
    DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
