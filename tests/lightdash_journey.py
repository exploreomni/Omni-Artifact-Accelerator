"""Paired Lightdash read-only rehearsal. Only load an explicitly trusted DMA checkout."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


OAA = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts'


def load(scripts, name):
    spec = importlib.util.spec_from_file_location(name, scripts / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Reader:
    def __init__(self, raw):
        self.raw = raw
        self.allowed = True
        self.calls = []

    def authorize_lightdash_read(self, request):
        return self.allowed

    def read_lightdash_get(self, request, path, params):
        self.calls.append((path, params))
        kind = path.split('/')[-1]
        offset = params['offset']
        result = {kind: self.raw[kind][offset:offset+1], 'total': len(self.raw[kind]), 'offset': offset,
                  'missingIds': [], 'spaces': self.raw['spaces']}
        return dict(account_id='account', instance='example', project_id='p1', revision='r1',
                    page=dict(status='ok', results=result))


class Journey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oa = load(OAA, 'lightdash_migration')
        cls.da = load(DMA, 'lightdash_migration')
        cls.source = load(OAA, 'lightdash_source')
        cls.workbook = load(OAA, 'migration_workbook')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.raw = dict(schema='lightdash-snapshot.v1', instance='example', project_id='p1', revision='r1',
                        captured_at='2026-01-01T00:00:00Z', scope='chosen', coverage='complete',
                        spaces=[dict(uuid='s1', slug='main')],
                        dashboards=[dict(uuid='d1', name='Café', spaceSlug='main', slug='sales',
                                         tiles=[dict(uuid=t, type='saved_chart', properties={'chartSlug':'orders'})
                                                for t in ('t1', 't2')])],
                        charts=[dict(uuid='c1', slug='orders', name='Café', spaceSlug='main', tableName='orders',
                                     metricQuery=dict(dimensions=['orders_id'], metrics=['orders_revenue']),
                                     chartConfig=dict(type='table'))])
        self.raw['charts'].append(dict(self.raw['charts'][0], uuid='c2', slug='extra', tableName='other'))
        self.inv = self.source.capture(self.raw)
        self.assertEqual(self.inv['coverage'], 'complete')
        self.context = dict(mode='migration', method='accelerator', source_platform='lightdash',
                            engagement_id='p123', coordinator='oaa', destination='app',
                            instance=self.inv['instance'], project_id='p1', model_id='demo')
        orders = dict(name='orders', sqlTable='analytics.orders', primaryKey=['id'],
                      dimensions={'id': dict(name='id', table='orders', type='number', sql='$' + '{TABLE}.id')},
                      metrics={'revenue': dict(name='revenue', table='orders', type='sum', sql='$' + '{TABLE}.amount')})
        self.sem = dict(schema='lightdash-semantic.v1', project_id='p1', revision='r1', instance=self.inv['instance'],
                        timezone='UTC', fiscal_start_month=1, access=dict(content_permissions=[], user_attributes=[]),
                        explores=[dict(name='orders', baseTable='orders', joinedTables=[], tables={'orders':orders})])
        self.target = dict(schema='omni-model-snapshot.v1', model_id='demo', revision='v1', revision_sha256='4'*64,
                           definitions=[], access=[])
        self.receipt = self.oa.confirm_one(self.context, self.inv, 'dashboard', 'd1', 'owner-message')
        self.selection = dict(mode='migration', method='accelerator', source_platform='lightdash',
                              account_id='account', route='api', authorization_ref='confirmed-project',
                              resources={'dashboards':['d1'], 'charts':['c1', 'c2']},
                              **{k:self.raw[k] for k in ('instance','project_id','revision','scope',
                                                        'captured_at','coverage')})

    def inputs(self):
        return (self.context, self.inv, self.sem, self.target, self.receipt)

    def handoff(self, **options):
        before, after = (self.oa, self.da) if self.context['coordinator'] == 'oaa' else (self.da, self.oa)
        initial = self.inputs()
        expected = deepcopy(initial)
        wave = before.wave(*initial, **options)
        self.assertEqual(after.wave(*initial, **options), wave)
        wpin = before.digest(wave)
        result = self.da.review(wpin, *initial, **options)
        rpin = self.da.digest(result)
        recap = after.resume(result, rpin, wpin, *initial, **options)
        self.assertFalse(recap['needs_scope_confirmation'] or recap['target_write_authority'] or
                         recap['migration_accepted'] or result['execution_performed'])
        self.assertEqual(initial, expected)
        return wave, result, recap

    def test_joint_interview_and_credential_profile(self):
        for folder in (OAA, DMA):
            setup = load(folder, 'accelerator_setup')
            api = load(folder, 'api_setup')
            self.assertEqual(api.KEYS['lightdash'], ('LIGHTDASH_API_KEY',))
            self.assertIn(b'LIGHTDASH_API_KEY=\n', api._template('lightdash', 'https://example.invalid'))
            def ask(data, **options):
                return setup.migration_interview('Lightdash', data, (), (), 'auto', {}, guided=True, **options)[0]
            self.assertEqual(ask({})['step'], 'choose_report')
            cleanup = ask({}, intent='pre-migration-refactor')
            self.assertEqual(cleanup['source'], 'lightdash')
            self.assertNotIn('pilot', cleanup)
            accounts = {'selection':'batch'}
            for side, platform in [('source','lightdash'), ('omni','omni')]:
                accounts[side] = dict(accounts=[dict(id=side, platform=platform, label='Sandbox',
                                                      route='mcp', operations=[side+'-read'], identity='verified')])
            check = ask(accounts)
            self.assertEqual(check['step'], 'confirm_read')
            for side in ('source', 'omni'):
                key = side+'-read'
                accounts[side]['consent'] = {key:check['operations'][key]['consent_key']}
            ready = ask(accounts)
            self.assertFalse(ready['authorizes_read'] or ready['authorizes_write'])
            self.assertEqual(ready['configuration']['offer']['step'], 'browser_qa')
            accounts['configuration'] = dict(ready['configuration']['preferences'], browser_qa='skip')
            self.assertEqual(ask(accounts)['configuration']['offer']['step'], 'template')

    def test_export_workbook_and_model_return_in_both_directions(self):
        path = self.root/'input.json'
        path.write_text(json.dumps(self.raw), encoding='utf-8')
        request = dict(source='input.json', access='approved_export', reference='reviewed-export')
        inv, _ = self.workbook.listing(self.root, request)
        self.assertEqual(inv, self.inv)
        for role, entry in [('dma', self.da), ('oaa', self.oa)]:
            self.context.update(coordinator=role)
            blank = self.root/(role+'-blank.xlsx')
            entry.register.create_workbook(inv, blank)
            headers, rows = entry.register.excel.read(blank.read_bytes())
            filled = []
            for row in rows:
                item = dict(zip(headers, row))
                self.assertTrue(all(not item[k] for k in ['Scope decision', 'Business owner', 'Priority order']))
                choice = 'Migrate' if item['Asset type'] == 'dashboard' else 'Defer'
                item.update({'Scope decision':choice, 'Business owner':'Analyst', 'Priority tier':'Tier 1',
                             'Priority order':'2', 'Constraints or notes':'Keep local day'})
                filled.append(item)
            self.assertEqual(len(filled), 3)
            tracker = self.root/(role+'-priorities.xlsx')
            tracker.write_bytes(entry.register.excel.build(filled, inv['instance']))
            original = tracker.read_bytes()
            preview = entry.register.preview(inv, tracker)
            self.receipt = entry.register.confirm(inv, tracker, None, preview['preview_sha256'], 'chat-confirmed')
            wave, report, recap = self.handoff(tracker=tracker)
            self.assertEqual([r['asset_id'] for r in wave['selected']], ['d1'])
            self.assertEqual(wave['selected'][0]['customer_constraints'], 'Keep local day')
            self.assertTrue(report['proposals'])
            self.assertEqual(recap['status'], 'resolve_model_gaps')
            self.assertTrue(all(m['assets'] == ['dashboard:d1'] for m in report['mappings']))
            self.assertNotIn('other/', json.dumps(report))
            work_log = load(DMA if role == 'dma' else OAA, 'migration_work_log')
            folder = self.root / (role + '-work')
            folder.mkdir()
            entry_data = dict(asset_type='dashboard', asset_id='d1', entry_id='plan', revision=1,
                              previous_sha256=None, kind='mapping', team='semantic', actor='worker',
                              at='2026-01-02T00:00:00Z', summary='Mapping proposed', evidence_ref=entry.digest(report),
                              component='orders', target_kind='view', target_ref='analytics.orders',
                              candidate_version='v1', status='proposed')
            work_log.record(folder, inv, tracker, None, self.receipt, entry_data)
            result = work_log.report(folder, 'lightdash', inv['instance'])
            self.assertEqual(result['mappings_and_artifacts'][0]['evidence_ref'], entry.digest(report))
            with self.assertRaisesRegex(ValueError, 'outside_confirmed_wave'):
                work_log.record(folder, inv, tracker, None, self.receipt,
                                dict(entry_data, asset_type='chart', asset_id='c2'))
            self.assertEqual(tracker.read_bytes(), original)
            tracker.write_bytes(blank.read_bytes())
            with self.assertRaises(ValueError):
                self.handoff(tracker=tracker)

    def test_read_only_bounded_pagination_and_provenance(self):
        reader = Reader(self.raw)
        raw, inv = self.source.acquire(reader, self.selection)
        self.assertEqual([x[1]['offset'] for x in reader.calls], [0, 0, 1])
        self.assertEqual(reader.calls[-1], ('/api/v1/projects/p1/code/charts', {'ids':['c1','c2'], 'offset':1}))
        self.assertEqual(inv['coverage'], 'complete')
        self.assertEqual(inv['source_sha256'], self.da.digest(raw))
        self.assertEqual(inv['access'], 'read_only_listing')
        self.assertEqual(len(next(x for x in inv['assets'] if x['asset_id']=='d1')['placements']), 2)

    def test_account_scope_and_denial_are_checked_before_or_during_read(self):
        reader = Reader(self.raw)
        for edit in (dict(mode='net-new'), dict(mode='refactor'), dict(method='importer'),
                     dict(source_platform='sigma'), dict(project_id='../private'), dict(resources={'charts':[]})):
            with self.assertRaises(ValueError):
                self.source.acquire(reader, dict(self.selection, **edit))
        reader.allowed = False
        with self.assertRaises(ValueError):
            self.source.acquire(reader, self.selection)
        self.assertEqual(reader.calls, [])
        reader.allowed = True
        with self.assertRaisesRegex(ValueError, 'identity_changed'):
            self.source.acquire(reader, dict(self.selection, account_id='different'))
        with self.assertRaisesRegex(ValueError, 'outside_requested_ids'):
            self.source.acquire(reader, dict(self.selection, resources={'charts':['another']}))

        with self.assertRaisesRegex(ValueError, 'invalid_identities'):
            self.source.acquire(reader, self.selection, identities={'charts':[]})
        with self.assertRaisesRegex(ValueError, 'outside_requested_ids'):
            self.source.acquire(reader, self.selection, identities={'charts':{'orders':'c2'}})

    def test_typed_uuids_and_incomplete_reads(self):
        self.raw['dashboards'][0]['dashboardUuid'] = self.raw['dashboards'][0].pop('uuid')
        for row in self.raw['charts']:
            row['savedChartUuid'] = row.pop('uuid')
        raw, inv = self.source.acquire(Reader(self.raw), self.selection)
        self.assertEqual(inv['coverage'], 'complete')
        self.assertEqual(len(raw['read_scope_sha256']), 64)
        self.selection['resources']['charts'].append('c3')
        changed, inv = self.source.acquire(Reader(self.raw), self.selection)
        self.assertNotEqual(raw['read_scope_sha256'], changed['read_scope_sha256'])
        self.assertEqual(inv['coverage'], 'partial')

    def test_single_without_tracker_reuse_and_missing_attribute_hold(self):
        initial = self.handoff()[1]
        for row in initial['mappings']:
            item = dict(source_id=row['source_id'], target_id='omni.' + row['source_id'], kind=row['kind'],
                        definition=row['definition'], evidence_sha256='3'*64, scope='shared')
            if row['kind'] == 'access':
                item['checks'] = {name:dict(source_sha256=self.da.digest(name), target_sha256=self.da.digest(name))
                                  for name in ('allowed','denied','missing_attribute')}
                self.target['access'].append(item)
            else:
                self.target['definitions'].append(item)
        wave, report, recap = self.handoff()
        self.assertEqual(report['blockers'], [])
        self.assertEqual(recap['status'], 'review_reuse_evidence')
        self.target['access'][0]['checks'].pop('missing_attribute')
        self.assertEqual(self.handoff()[2]['status'], 'resolve_model_gaps')

    def test_reject_stale_or_ineligible_handoffs(self):
        wave, report, _ = self.handoff()
        wpin = self.da.digest(wave)
        for change in (dict(coordinator='dma'), dict(mode='refactor'), dict(mode='net-new'),
                       dict(mode='pre-migration-refactor'), dict(method='importer'), dict(destination='dashboard'),
                       dict(source_platform='sigma'), dict(project_id='other'), dict(model_id='other')):
            with self.assertRaises(ValueError):
                self.da.review(wpin, dict(self.context, **change), *self.inputs()[1:])
        with self.assertRaises(ValueError):
            self.da.review(wpin, *self.inputs()[:-1], dict(self.receipt, decision='Defer'))
        with self.assertRaises(ValueError):
            self.oa.resume(dict(report, blockers=[]), self.da.digest(report), wpin, *self.inputs())
        self.target['revision'] = 'new'
        with self.assertRaises(ValueError):
            self.da.review(wpin, *self.inputs())

    def test_no_silent_refresh_or_overwrite(self):
        artifact = self.root/'inventory.json'
        with self.assertRaisesRegex(ValueError, 'credential_material'):
            self.oa.retain(artifact, dict(self.inv, details=[{'LIGHTDASH_API_KEY':'synthetic'}]))
        self.assertFalse(artifact.exists())
        pin = self.oa.retain(artifact, self.inv)
        self.assertEqual(self.da.reopen(artifact, pin), self.inv)
        with self.assertRaises((FileExistsError, ValueError)):
            self.oa.retain(artifact, self.inv)
        artifact.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            self.da.reopen(artifact, pin)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', type=Path, required=True)
    DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
