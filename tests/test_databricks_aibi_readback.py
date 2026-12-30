"""Private build snapshot comparisons with synthetic, offline AI/BI evidence."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills' / 'omni-artifact-accelerator' / 'scripts'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rb = load(SCRIPTS, 'databricks_aibi_readback')
sample = load(TESTS, 'test_databricks_aibi_capture')
private = load(TESTS, 'private_project')
flow, digest = rb.review.pilot, rb.digest
ACCOUNT = dict(account_id='account', origin='https://destination.invalid')
CANDIDATE = digest('reviewed private candidate')


def evidence(test, surface, *, batch=False):
    inventory = sample.read()
    if batch:
        inventory = sample.reader.combine([inventory, sample.read(dashboard_id='d2')])
    context = dict(mode='migration', method='accelerator', treatment='preserve', source_platform='databricks_aibi',
                   engagement_id='study', instance=inventory['instance'], coordinator='oaa', model_id='model',
                   destination='multiple' if batch else surface, selection='batch' if batch else 'selected',
                   source_version='draft', scope_sha256=digest(inventory))
    semantic = dict(schema='databricks-aibi-semantic.v1', instance=inventory['instance'],
                    inventory_sha256=digest(inventory), datasets=[])
    model = dict(schema='omni-model-snapshot.v1', model_id='model', revision='m1',
                 revision_sha256=digest('m1'), definitions=[], access=[], **ACCOUNT)
    options = {}
    if batch:
        tracker = private.private_project(test) / 'selection.csv'
        tracker.write_bytes(b'Asset type,Source ID,Scope decision,Priority tier,Priority order,Business owner,Date migrated\n'
                            b'dashboard,d1,Migrate,Tier 1,1,Reviewer,\ndashboard,d2,Migrate,Tier 1,2,Reviewer,\n')
        options = dict(tracker=tracker, config={'instance': inventory['instance']})
        preview = flow.register.preview(inventory, **options)
        receipt = flow.register.confirm(inventory, tracker, options['config'], preview['preview_sha256'], 'confirmed')
    else:
        receipt = flow.confirm_one(context, inventory, 'd1', 'confirmed')
    inputs = context, inventory, semantic, model, receipt
    wave = flow.wave(*inputs, **options)
    assets = inventory['assets']
    report = dict(flow._header(wave), proposals=[], blockers=[], tests=[], mappings=[dict(kind='access')],
                  dependencies=[dict(asset_id=a['asset_id'], dataset_id=d['id']) for a in assets for d in a['datasets']],
                  placements=[dict(asset_id=a['asset_id'], placement_id=p['id'], placement_sha256=digest(p))
                              for a in assets for p in a['placements']])
    header = dict(wave_sha256=digest(wave), coverage='complete', **ACCOUNT)
    docs = [dict(asset_type='dashboard', asset_id=a['asset_id'], destination=surface if i == 0 else 'app',
                 owner_id='owner', folder_id='folder', document_id=None, draft_id=None,
                 absence_sha256=digest(['absence', a['asset_id']])) for i, a in enumerate(assets)]
    current = dict(inputs=inputs, wave_sha256=digest(wave), report=report, report_sha256=digest(report),
                   live=dict(header, schema='databricks-aibi-live.v1', documents=docs),
                   publication=dict(header, schema='databricks-aibi-publication.v1', documents=[]),
                   **ACCOUNT, **options)
    if batch:
        current['destinations'] = {doc['asset_id']: doc['destination'] for doc in docs}
    return current


def existing(current):
    doc = current['live']['documents'][0]
    doc.pop('absence_sha256')
    doc.update(document_id='existing', revision='r1', structure_sha256=digest('layout'),
               items=[dict(target_id=k, content_sha256=digest(k), placement_sha256=digest([k, 'position']))
                      for k in ('one', 'two')])
    previous = deepcopy(doc)
    previous.pop('draft_id')
    for item in previous['items']:
        item['origin'] = 'generated'
    current['publication']['documents'].append(previous)


def metadata(current, index=0):
    doc = current['live']['documents'][index]
    known = doc['document_id'] is not None
    return dict(schema='databricks-aibi-private-target.v1', wave_sha256=current['wave_sha256'], **ACCOUNT,
                model_id='model', model_revision='m1', model_revision_sha256=digest('m1'),
                asset_id=doc['asset_id'], destination=doc['destination'], owner_id='owner', folder_id='folder',
                private=True, draft_id=None, document_id=doc['document_id'], revision=doc.get('revision'),
                workbook_model_id='workbook' if known else None, absence_sha256=doc.get('absence_sha256'),
                drift_sha256=rb.drift(doc) if known else None,
                content_sha256=digest('original payload') if known else None)


class PrivateReadback(unittest.TestCase):
    def setUp(self):
        self.current = evidence(self, 'dashboard')
        existing(self.current)
        self.before = metadata(self.current)
        self.after = dict(self.before, revision='r2', content_sha256=CANDIDATE, drift_sha256=digest('items'))

    def test_managed_target_pins_each_observation_without_mutation(self):
        with self.assertRaises(ValueError):
            rb.prior(self.current, 'dashboard', dict(self.before, content_sha256=self.before['drift_sha256']))
        with self.assertRaises(ValueError):
            rb.prior(self.current, 'dashboard', dict(self.before, drift_sha256=digest('wrong layout')))
        self.current['live']['documents'][0]['items'].reverse()
        saved = deepcopy((self.current, self.before, self.after))
        self.assertEqual(rb.prior(self.current, 'dashboard', self.before), digest(self.before))
        self.assertEqual(rb.written(self.current, 'dashboard', self.before, self.after, CANDIDATE), digest(self.after))
        live = dict(self.before, revision='r3')
        self.assertEqual(rb.restored(self.current, 'dashboard', self.before, self.after, live), digest(live))
        self.assertEqual((self.current, self.before, self.after), saved)

    def test_new_app_requires_exact_absence_and_remains_private(self):
        current = evidence(self, 'app')
        before = metadata(current)
        self.assertEqual(rb.prior(current, 'app', before), digest(before))
        for bad in (None, digest('other')):
            with self.assertRaises(ValueError):
                rb.prior(current, 'app', dict(before, absence_sha256=bad))
        after = dict(before, document_id='new-app', workbook_model_id='new-workbook', revision='r1',
                     absence_sha256=None, content_sha256=CANDIDATE, drift_sha256=digest('new items'))
        self.assertEqual(rb.written(current, 'app', before, after, CANDIDATE), digest(after))
        for live in (None, before, after):
            with self.assertRaisesRegex(ValueError, 'retain_private_candidate'):
                rb.restored(current, 'app', before, after, live)

    def test_mixed_batch_binds_one_asset_and_never_reuses_another_target(self):
        current = evidence(self, 'dashboard', batch=True)
        existing(current)
        first, second = metadata(current), metadata(current, 1)
        self.assertEqual(rb.prior(current, 'dashboard', first), digest(first))
        self.assertEqual(rb.prior(current, 'app', second), digest(second))
        with self.assertRaises(ValueError):
            rb.prior(current, 'dashboard', second)
        after = dict(second, document_id='new', workbook_model_id='workbook-b', revision='v2',
                     absence_sha256=None, content_sha256=CANDIDATE, drift_sha256=digest('new items'))
        self.assertEqual(rb.written(current, 'app', second, after, CANDIDATE), digest(after))
        for changes in (dict(document_id=first['document_id']), dict(asset_id='d1')):
            with self.assertRaises(ValueError):
                rb.written(current, 'app', second, dict(after, **changes), CANDIDATE)

    def test_changed_binding_and_extra_authority_are_rejected(self):
        for key, value in [('schema', 'other'), ('origin', 'https://other.invalid'), ('account_id', 'other'),
                           ('model_id', 'other'), ('model_revision', 'm2'), ('model_revision_sha256', digest('m2')),
                           ('asset_id', 'other'), ('wave_sha256', digest('other')), ('document_id', 'other'),
                           ('destination', 'app'), ('owner_id', 'other'), ('folder_id', 'other'), ('private', 1),
                           ('private', False), ('draft_id', 'active'), ('workbook_model_id', None),
                           ('authorizes_write', True), ('content_sha256', None), ('drift_sha256', None)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                rb.prior(self.current, 'dashboard', dict(self.before, **{key: value}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                rb.written(self.current, 'dashboard', self.before, dict(self.after, **{key: value}), CANDIDATE)

    def test_reject_external_or_modified_work_and_moved_items(self):
        for key, value in [('origin', 'external'), ('content_sha256', digest('external')),
                           ('placement_sha256', digest('other')), ('target_id', 'two')]:
            current = deepcopy(self.current)
            current['publication']['documents'][0]['items'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                rb.prior(current, 'dashboard', self.before)
        for mutate in (lambda d: d.update(draft_id='active'), lambda d: d.pop('draft_id'),
                       lambda d: d['items'].pop(), lambda d: d.update(structure_sha256=digest('new layout'))):
            current = deepcopy(self.current)
            mutate(current['live']['documents'][0])
            with self.assertRaises(ValueError):
                rb.prior(current, 'dashboard', self.before)

    def test_missing_managed_receipt_or_changed_scope_is_held(self):
        for side in ('live', 'publication'):
            for change in (dict(coverage='partial'), dict(documents=[]), dict(account_id='other'),
                           dict(wave_sha256=digest('other'))):
                current = deepcopy(self.current)
                current[side].update(change)
                with self.assertRaises(ValueError):
                    rb.prior(current, 'dashboard', self.before)
        self.current['inputs'][3]['revision'] = 'm2'
        with self.assertRaises(ValueError):
            rb.prior(self.current, 'dashboard', self.before)

    def test_write_and_restore_refuse_unverified_workbook_or_revision(self):
        for edit in (dict(workbook_model_id='different'), dict(revision='r1'), dict(privacy='other')):
            with self.assertRaises(ValueError):
                rb.written(self.current, 'dashboard', self.before, dict(self.after, **edit), CANDIDATE)
        with self.assertRaises(ValueError):
            rb.written(self.current, 'dashboard', self.before, self.after, digest('different candidate'))
        for edit in (dict(workbook_model_id='different'), dict(revision='r1'), dict(revision='r2'),
                     dict(content_sha256=CANDIDATE), dict(drift_sha256=digest('changed')), dict(draft_id='active'), dict(private=False),
                     dict(owner_id='different'), dict(document_id=None)):
            with self.assertRaises(ValueError):
                live = dict(self.before, revision='r3')
                live.update(edit)
                rb.restored(self.current, 'dashboard', self.before, self.after, live)
