"""Synthetic offline target inventory for the Databricks AI/BI review."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills' / 'omni-artifact-accelerator' / 'scripts'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


drift = load(SCRIPTS, 'databricks_aibi_drift')
sample = load(TESTS, 'test_databricks_aibi_capture')
flow = drift.flow
digest = flow.digest


class DatabricksDrift(unittest.TestCase):
    def setUp(self):
        inventory = sample.read()
        context = dict(mode='migration', method='accelerator', treatment='preserve',
                       source_platform='databricks_aibi', engagement_id='study', instance=inventory['instance'],
                       coordinator='oaa', destination='dashboard', selection='selected', source_version='draft',
                       scope_sha256=digest(inventory), model_id='model')
        source = flow.confirm_one(context, inventory, 'd1', 'confirmed')
        semantic = dict(schema='databricks-aibi-semantic.v1', instance=inventory['instance'],
                        inventory_sha256=digest(inventory), datasets=[])
        model = dict(schema='omni-model-snapshot.v1', model_id='model', revision='v1',
                     revision_sha256=digest('v1'), definitions=[], access=[])
        self.wave = flow.wave(context, inventory, semantic, model, source)
        self.doc = dict(asset_type='dashboard', asset_id='d1', destination='dashboard', draft_id=None,
                        folder_id='folder-one', owner_id='editor-one', document_id='document-one', revision='r1',
                        structure_sha256=digest('filters'), items=[
                            dict(target_id=k, content_sha256=digest('chart'), placement_sha256=digest([k, 'page']))
                            for k in ('tile-a', 'tile-b')])
        self.live = dict(schema='databricks-aibi-live.v1', wave_sha256=digest(self.wave), account_id='account',
                         origin='https://example.invalid', coverage='complete', documents=[self.doc])
        self.receipt = deepcopy(self.live)
        self.receipt['schema'] = 'databricks-aibi-publication.v1'
        self.prior = self.receipt['documents'][0]
        self.prior.pop('draft_id')
        for item in self.prior['items']:
            item['origin'] = 'generated'

    def check(self, *issues):
        inputs = self.wave, self.live, self.receipt
        saved = deepcopy(inputs)
        result = drift.compare(*inputs)
        self.assertEqual(inputs, saved)
        self.assertEqual(result['schema'], 'databricks-aibi-drift.v1')
        self.assertCountEqual(result['blockers'], ['databricks_aibi.drift.' + i for i in issues])
        for flag in ('target_write_authority', 'migration_accepted', 'execution_performed'):
            self.assertIs(result[flag], False)
        for private in ('editor-one', 'folder-one', 'document-one', 'tile-a', 'example.invalid', 'draft-one'):
            self.assertNotIn(private, json.dumps(result))
        return result

    def rebind(self):
        self.receipt['wave_sha256'] = self.live['wave_sha256'] = digest(self.wave)

    def absent(self):
        self.doc['document_id'] = None
        self.doc['absence_sha256'] = digest('negative lookup')
        for key in ('items', 'revision', 'structure_sha256'):
            self.doc.pop(key)

    def test_real_wave_with_independent_snapshot_and_ledger_pins(self):
        self.doc['items'].reverse()
        result = self.check()
        for field, value in [('wave', self.wave), ('live', self.live), ('receipt', self.receipt)]:
            self.assertEqual(result[field + '_sha256'], digest(value))
        self.assertEqual(result['account_id'], 'account')
        self.assertEqual(result['summary']['unchanged'], 1)
        self.assertEqual(result['documents'][0]['status'], 'unchanged')

    def test_app_from_dma_requires_same_approved_scope_and_destination(self):
        self.wave.update(coordinator='dma', destination='app')
        self.check('live_scope_mismatch')
        self.rebind()
        self.check('destination_mismatch')
        self.doc['destination'] = self.prior['destination'] = 'app'
        self.assertEqual(self.check()['documents'][0]['destination'], 'app')
        self.receipt['wave_sha256'] = digest('old wave')
        self.check('publication_scope_mismatch')

    def test_combination_requires_one_binding_per_confirmed_dashboard(self):
        self.wave.update(destination='multiple', selection='batch')
        self.wave['selected'].append(dict(asset_type='dashboard', asset_id='d2', priority=2))
        self.rebind()
        self.assertEqual(self.check('live_coverage_required')['summary']['blocked'], 2)
        second = dict(asset_type='dashboard', asset_id='d2', destination='app', draft_id=None, document_id=None,
                      owner_id='editor-two', folder_id='folder-two', absence_sha256=digest('negative lookup'))
        self.live['documents'].insert(0, second)
        rows = self.check()['documents']
        self.assertEqual([(r['asset_id'], r['destination'], r['status']) for r in rows],
                         [('d1', 'dashboard', 'unchanged'), ('d2', 'app', 'initial')])
        second['asset_id'] = 'd1'
        self.check('ambiguous_source_binding')
        self.live['documents'][0] = dict(self.doc, asset_id='d2')
        self.check('ambiguous_target_document')
        self.absent()
        second['asset_id'] = 'd2'
        self.live['documents'][0] = second
        self.check('fresh_absence_required')

    def test_first_create_needs_both_negative_proof_and_complete_ledger(self):
        self.absent()
        self.check('document_removed')
        self.receipt['documents'].clear()
        self.assertEqual(self.check()['summary']['initial'], 1)
        self.receipt['coverage'] = 'partial'
        self.check('publication_coverage_required')
        self.receipt['coverage'] = 'complete'
        self.doc.pop('absence_sha256')
        self.check('fresh_absence_required')

    def test_unmanaged_document_is_preserved(self):
        self.receipt['documents'].clear()
        self.check('missing_publication_receipt')
        self.receipt = None
        self.check('publication_evidence_required')

    def test_draft_and_missing_draft_state_block_even_with_unchanged_content(self):
        self.doc['draft_id'] = 'draft-one'
        self.check('open_draft')
        self.absent()
        self.receipt['documents'].clear()
        self.check('open_draft')
        self.doc.pop('draft_id')
        self.check('draft_state_required')

    def test_changed_identity_or_document_metadata_is_preserved(self):
        for field in ('owner_id', 'folder_id', 'document_id'):
            with self.subTest(field=field):
                self.doc[field] = 'other'
                self.check('document_binding_changed')
                self.doc[field] = self.prior[field]
        self.doc.update(revision='r2', structure_sha256=digest('other filters'))
        self.check('document_revision_changed', 'document_structure_changed')

    def test_outside_edits_and_owned_items_are_reported_separately(self):
        self.prior['items'][0]['origin'] = 'external'
        self.check('item_external')
        self.doc['items'][0].update(content_sha256=digest('edit'), placement_sha256=digest('move'))
        self.doc['items'][1]['target_id'] = 'tile-c'
        changes = ('external', 'added', 'edited', 'moved', 'removed')
        report = self.check(*('item_' + k for k in changes))
        self.assertEqual([report['summary'][k] for k in changes], [1] * len(changes))
        self.assertEqual(report['summary']['blocked'], 1)
        self.assertEqual(len(report['documents'][0]['items']), 3)

    def test_unknown_ownership_and_partial_or_duplicate_items_are_held(self):
        self.prior['items'][0]['origin'] = 'unknown'
        self.check('unknown_ownership')
        self.prior['items'] = []
        self.check('item_coverage_required')
        self.doc['items'][1]['target_id'] = 'tile-a'
        self.check('ambiguous_item')
        self.doc['items'][0]['content_sha256'] = None
        self.check('invalid_item')

    def test_wrong_omni_account_or_origin(self):
        self.live['account_id'] = ''
        self.check('omni_account_required')
        self.live['account_id'] = 'other'
        self.check('omni_account_changed')
        self.live['origin'] = 'https://another.invalid'
        self.check('omni_origin_changed')
        self.live['origin'] = 'https://example.invalid/path'
        self.check('invalid_omni_origin')

    def test_invalid_or_unrelated_wave_never_enters_comparison(self):
        for key, value in [('destination', None), ('model_revision', None), ('source_version', 'published'),
                           ('source_platform', 'lightdash'), ('target_write_authority', True),
                           ('mode', 'refactor'), ('mode', 'new'), ('scope_sha256', digest('other')),
                           ('target_sha256', digest(None))]:
            with self.subTest(key=key):
                original, self.wave[key] = self.wave[key], value
                self.rebind()
                self.check('confirmed_wave_required')
                self.wave[key] = original
        self.wave['coverage'] = 'partial'
        self.check('incomplete_wave')
        self.wave['coverage'] = 'complete'
        self.wave['selected'][0]['priority'] = True
        self.check('ambiguous_selection')
        self.wave['authorizes_write'] = True
        self.check('confirmed_wave_required')

    def test_malformed_evidence_and_extra_fields_return_safe_blockers(self):
        self.live['documents'][0]['items'][0]['code'] = 'inert'
        self.check('invalid_item')
        self.live['documents'][0]['items'][0]['code'] = float('nan')
        self.check('invalid_evidence')
        self.live = None
        self.check('live_evidence_required')
