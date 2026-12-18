"""Offline read-only Lightdash drift fixtures. No host, published document or tenant is used."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/lightdash_drift.py'
spec = importlib.util.spec_from_file_location('lightdash_drift', SCRIPT)
drift = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drift)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class Drift(unittest.TestCase):
    def setUp(self):
        scope = dict(instance='lightdash:' + '1' * 64, engagement_id='private', project_id='project', model_id='model')
        self.wave = dict(scope, schema='lightdash-wave.v1', mode='migration', method='accelerator',
                         source_platform='lightdash', coordinator='oaa', destination='dashboard',
                         source_revision='r2', receipt_sha256='2' * 64, inventory_sha256='3' * 64,
                         source_sha256='4' * 64, semantic_sha256='5' * 64, target_sha256='6' * 64,
                         coverage='complete', issues=[], selected=[dict(asset_type='dashboard',
                         asset_id='private-id', title='Échantillon', priority=1)],
                         target_write_authority=False, migration_accepted=False)
        self.doc = dict(asset_type='dashboard', asset_id='private-id', destination='dashboard',
                        owner_id='owner', folder_id='folder', document_id='private-doc', revision='v1',
                        structure_sha256=digest('filters and settings'), items=[
                            dict(target_id=k, content_sha256=digest('same query'),
                                 placement_sha256=digest([k, 'tab', 'container'])) for k in ('tile-a', 'tile-b')])
        self.live = dict(scope, schema='lightdash-live.v1', origin='https://test.example.invalid',
                         coverage='complete', documents=[self.doc])
        self.receipt = deepcopy(self.live)
        self.receipt['schema'] = 'lightdash-publication.v1'
        self.previous = self.receipt['documents'][0]
        for row in self.previous['items']:
            row['origin'] = 'generated'

    def check(self, *issues):
        inputs = self.wave, self.live, self.receipt
        saved = deepcopy(inputs)
        result = drift.compare(*inputs)
        self.assertEqual(saved, inputs)
        self.assertFalse(result['target_write_authority'] or result['migration_accepted'])
        self.assertEqual(result['schema'], 'lightdash-drift.v1')
        self.assertCountEqual(result['blockers'], ['lightdash.drift.' + item for item in issues])
        public = json.dumps(result, ensure_ascii=False)
        for sensitive in ('private-id', 'private-doc', 'Échantillon', 'tile-a', 'test.example.invalid', 'secret-text'):
            self.assertNotIn(sensitive, public)
        return result

    def absent(self):
        self.doc['document_id'] = None
        self.doc['absence_sha256'] = digest('fresh negative lookup for dashboard:private-id')
        for key in ('items', 'revision', 'structure_sha256'):
            self.doc.pop(key)

    def test_clean_published_snapshot_and_raw_pins(self):
        self.doc['items'].reverse()  # Enumeration order is separate from placement.
        result = self.check()
        for name, value in [('wave', self.wave), ('live', self.live), ('receipt', self.receipt)]:
            self.assertEqual(result[name + '_sha256'], digest(value))
        self.assertEqual(result['summary']['unchanged'], 1)
        self.assertEqual(result['documents'][0]['status'], 'unchanged')
        self.assertEqual(result['documents'][0]['items'], [])

    def test_real_single_report_wave_uses_the_same_canonical_pin(self):
        module = importlib.util.spec_from_file_location('migration', SCRIPT.with_name('lightdash_migration.py'))
        migration = importlib.util.module_from_spec(module)
        module.loader.exec_module(migration)
        context = {key: self.wave[key] for key in ('mode', 'method', 'source_platform', 'engagement_id',
                   'coordinator', 'destination', 'instance', 'project_id', 'model_id')}
        source = dict(instance=context['instance'], project_id=context['project_id'], revision='r2')
        inventory = dict(source, schema='lightdash-inventory.v1', platform='lightdash',
                         source_sha256=digest('source'), coverage='complete', issues=[], scope='selected',
                         captured_at='2026-01-01T00:00:00Z', access='approved_export',
                         assets=[dict(asset_type='dashboard', asset_id='private-id', title='Échantillon')])
        selection = migration.confirm_one(context, inventory, 'dashboard', 'private-id', 'reviewed')
        self.wave = migration.wave(context, inventory, dict(source, schema='lightdash-semantic.v1'),
                                   dict(schema='omni-model-snapshot.v1', model_id='model'), selection)
        self.assertEqual(self.check()['wave_sha256'], migration.digest(self.wave))

    def test_initial_create_needs_fresh_proof_and_complete_receipt_ledger(self):
        self.absent()
        self.receipt['documents'].clear()
        self.assertEqual(self.check()['summary']['initial'], 1)
        self.doc['absence_sha256'] = 'unchecked'
        self.check('fresh_absence_required')
        self.doc['absence_sha256'] = digest('untrusted proof')
        self.doc['items'] = []
        self.check('fresh_absence_required')
        self.doc.pop('items')
        self.receipt = None
        self.check('publication_evidence_required')

    def test_batch_distinguishes_initial_from_existing_and_rejects_duplicate_absence(self):
        self.wave['selected'].append(dict(asset_type='chart', asset_id='new', priority=2))
        self.live['documents'].append(dict(asset_type='chart', asset_id='new', destination='dashboard',
             owner_id='owner', folder_id='folder', document_id=None, absence_sha256=digest('new chart')))
        result = self.check()
        self.assertEqual([d['status'] for d in result['documents']], ['unchanged', 'initial'])
        self.absent()
        self.receipt['documents'].clear()
        self.assertEqual(self.check()['summary']['initial'], 2)
        self.live['documents'][1]['absence_sha256'] = self.doc['absence_sha256']
        self.assertEqual(self.check('fresh_absence_required')['summary']['blocked'], 2)

    def test_removed_document_is_never_a_create(self):
        self.absent()
        self.check('document_removed')

    def test_existing_document_needs_a_prior_receipt_even_when_empty(self):
        self.receipt['documents'] = []
        self.check('missing_publication_receipt')
        self.doc['items'] = []
        self.check('missing_publication_receipt')
        self.receipt = None
        self.check('publication_evidence_required')

    def test_rekey_preserves_analyst_and_never_reclaims_removed_item(self):
        # Same content, same position, different stable id.
        self.doc['items'][0]['target_id'] = 'replacement'
        result = self.check('item_added', 'item_removed')
        self.assertEqual(result['summary']['added'], 1)
        self.assertEqual(result['summary']['removed'], 1)
        self.assertEqual(len(result['documents'][0]['items']), 2)

    def test_edited_moved_and_removed_items_all_recorded(self):
        self.doc['items'].pop()
        self.doc['items'][0].update(content_sha256=digest('analyst code'), placement_sha256=digest('another tab'))
        result = self.check('item_edited', 'item_moved', 'item_removed')
        self.assertEqual(result['summary']['blocked'], 1)
        self.assertEqual(result['documents'][0]['items'][0]['issues'], ['edited', 'moved'])
        self.doc['items'].clear()
        self.assertEqual(self.check('item_removed')['summary']['removed'], 2)

    def test_unchanged_analyst_item_is_protected_and_unknown_owner_blocks(self):
        self.previous['items'][0]['origin'] = 'external'
        self.assertEqual(self.check('item_external')['summary']['external'], 1)
        self.previous['items'][0]['origin'] = 'unknown'
        self.check('unknown_ownership')
        self.previous['items'][0].pop('origin')
        self.check('invalid_item')

    def test_structure_and_revision_drift_even_with_identical_items(self):
        self.doc.update(structure_sha256=digest('changed filter'))
        self.check('document_structure_changed')
        self.doc.update(revision='v2')
        self.check('document_structure_changed', 'document_revision_changed')
        self.doc.update(structure_sha256=self.previous['structure_sha256'])
        self.check('document_revision_changed')

    def test_scope_and_destination_identity_are_mandatory(self):
        for key in ('project_id', 'instance', 'model_id', 'engagement_id'):
            with self.subTest(key=key):
                self.live[key] = 'different'
                self.check('live_scope_mismatch')
                self.live[key] = self.wave[key]
        for key in ('owner_id', 'folder_id', 'document_id'):
            with self.subTest(key=key):
                self.doc[key] = 'someone-else'
                self.check('document_binding_changed')
                self.doc[key] = self.previous[key]
        self.doc['destination'] = 'app'
        self.check('destination_mismatch')
        self.wave['destination'] = 'multiple'
        self.check('document_binding_changed')

    def test_wrong_origin_or_unexpected_secret_shaped_input_cannot_escape(self):
        self.live['origin'] = 'https://other.example.invalid'
        self.check('omni_origin_changed')
        self.live['origin'] = 'https://test.example.invalid?token=secret-text'
        self.check('invalid_omni_origin')
        self.live['origin'] = self.receipt['origin']
        self.doc['items'][0]['raw'] = 'secret-text'
        self.check('invalid_item')
        self.receipt['documents'] = []
        self.live = None
        self.check('live_evidence_required')

    def test_mixed_app_and_dashboard_wave_matches_typed_ids_not_titles_or_order(self):
        self.wave.update(destination='multiple', coordinator='dma')
        self.wave['selected'].append(dict(self.wave['selected'][0], asset_type='chart', priority=2))
        other = dict(deepcopy(self.doc), asset_type='chart', document_id='second', destination='app')
        self.live['documents'].insert(0, other)
        self.receipt['documents'].append(dict(deepcopy(self.previous), asset_type='chart',
                                              document_id='second', destination='app'))
        result = self.check()
        self.assertEqual(result['summary']['unchanged'], 2)
        self.assertEqual(len({d['source_sha256'] for d in result['documents']}), 2)
        other['items'][0]['content_sha256'] = digest('analyst edit')
        result = self.check('item_edited')
        self.assertEqual([d['status'] for d in result['documents']], ['unchanged', 'blocked'])
        other['document_id'] = self.doc['document_id']
        self.check('ambiguous_target_document')
        other.update(asset_type='dashboard')
        self.check('ambiguous_source_binding')

    def test_partial_inputs_and_unverified_or_duplicate_ids_hold_every_time(self):
        self.live['coverage'] = 'partial'
        self.check('live_coverage_required')
        self.live['coverage'] = 'complete'
        self.receipt['coverage'] = 'partial'
        self.check('publication_coverage_required')
        self.receipt['coverage'] = 'complete'
        self.live['documents'] = []
        self.check('live_coverage_required')
        self.live['documents'] = [self.doc]
        self.doc['items'].append(deepcopy(self.doc['items'][0]))
        self.check('ambiguous_item')
        self.doc['items'].pop()
        self.previous['items'][1]['content_sha256'] = 'bad'
        self.check('invalid_item')
        self.previous['items'] = []
        self.check('item_coverage_required')

    def test_only_confirmed_lightdash_migration_waves(self):
        base = self.wave
        for update in [dict(source_platform='looker'), dict(method='importer'), dict(mode='refactor'),
                       dict(mode='net-new'), dict(target_write_authority=True), dict(migration_accepted=True)]:
            with self.subTest(update=update):
                self.wave = dict(base, **update)
                self.check('confirmed_lightdash_wave_required')
        self.wave = dict(base, issues=['partial'])
        self.check('incomplete_wave')
        self.wave = base
        self.wave['selected'][0]['decision'] = 'Defer'
        self.check('ambiguous_selection')
        self.wave['selected'][0].pop('decision')
        self.wave['selected'] *= 2
        self.check('ambiguous_selection')


if __name__ == '__main__':
    unittest.main()
