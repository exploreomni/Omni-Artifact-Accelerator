"""Exercise migration-only workbook offers, resumption and priority-limited dispatch."""
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
SCRIPT = BASE / 'skills/omni-artifact-accelerator/scripts/analyst_project.py'
spec = importlib.util.spec_from_file_location('intake_project', SCRIPT)
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)
B = P.routing_helper('execution_bridge')
W = P.routing_helper('migration_workbook')


class IntakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / 'project'

    def init(self, treatment='preserve', mode='migration'):
        P.init(self.root, 'Migration planning', mode, 'dashboard', 'none', migration_treatment=treatment)

    def save(self, path, value):
        target = self.root / path
        P.write_json(target, value, replace=target.exists())
        return path

    def lifecycle(self, action, **details):
        request = self.save('requests/workbook.json', {'action': action, **details})
        return B.call(self.root, 'execution_lifecycle', {'operation': 'migration_workbook', 'request': request})

    def cli(self, action, **details):
        request = self.save('requests/cli.json', {'action': action, **details})
        proc = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPT), 'migration-workbook',
                               '--project', str(self.root), '--request', request], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def inventory(self):
        return {'platform': 'Looker', 'instance': 'dev.example', 'scope': 'selected content',
                'captured_at': '2026-01-04T00:00:00Z', 'coverage': 'partial',
                'assets': [{'asset_type': k, 'asset_id': id_, 'title': 'item'} for k, id_ in
                           [('dashboard', '07'), ('look', '07'), ('dashboard', '99')]]}

    def offer(self):
        return self.lifecycle('observe', access='read_only_listing', source=self.save('inputs/list.json', self.inventory()),
                              reference='approved source read')

    def test_sigma_pilot_plans_only_selected_report_and_keeps_skip_on_resume(self):
        fixture = W.module('pilot_fixture', BASE / 'tests/migration_route_fixture.py')
        workflow = W.module('pilot_workflow', SCRIPT.with_name('sigma_workflow.py'))
        assessment, _, _ = fixture.capture(self.root.parent)
        P.init(self.root, 'Sales', 'migration', 'dashboard', 'none', migration_treatment='preserve', assessment=assessment)
        source = dict(api_base_url='https://example.invalid', approved_api_host='example.invalid',
                      expected_organization_id='org', expected_user_id='user', principal_ref='principal-ref://test',
                      authorization_ref='human-authorization-ref://test')
        intake = self.save('inputs/intake.json', dict(schema_version='oaa-sigma-intake.v1', source=source,
                           include_contents_beta=True, evidence_mode='synthetic_fixture'))
        workflow.plan(self.root, intake, 'contracts/plan.json')
        requests = workflow.wf.load(self.root, 'contracts/plan.json')['requests']
        self.assertEqual([req['operation'] for req in requests], ['check', 'snapshot'])
        self.assertTrue(all(req['scope']['workbook_ids'] == ['orders-book'] for req in requests))
        inventory = dict(self.inventory(), platform='sigma',
                         assets=[dict(asset_type='workbook', asset_id='orders-book', title='Sales')])
        self.cli('observe', access='read_only_listing', source=self.save('inputs/list.json', inventory),
                 reference='approved read')
        self.cli('continue')
        self.assertEqual(P.plan(self.root, plan_batch=True)['tracker']['status'], 'continued')

    def test_sigma_pilot_defers_tracker_until_explicit_planning_and_resumes_scope(self):
        fixture = W.module('pilot_fixture', BASE / 'tests/migration_route_fixture.py')
        assessment, _, _ = fixture.capture(self.root.parent)
        P.init(self.root, 'Sales', 'migration', 'dashboard', 'none', migration_treatment='preserve', assessment=assessment)
        _, project = P.load_project(self.root)
        route = P.routing_helper('migration_route')
        self.assertIsNone(route.check_scope(self.root, project))
        first = W.pilot_plan(self.root, project)
        self.assertEqual(first['status'], 'pilot_only')
        for opts in ({'passed': True}, {'requested': True}):
            plan = W.pilot_plan(self.root, project, **opts)
            self.assertTrue(plan['offer_batch'])
            self.assertFalse(plan['authorizes_read'] or plan['authorizes_write'] or plan['starts_work'])
            self.assertNotIn('assets', plan)
        inventory = dict(self.inventory(), platform='sigma', assets=[
            dict(asset_type='workbook', asset_id=key, title=key) for key in ('orders-book', 'other')])
        listing = self.save('inputs/list.json', inventory)
        request = dict(operation='inventory', evidence_mode='live_tenant', authorization_ref='approved read')
        self.assertEqual(W.connected_listing(self.root, W.pin(self.root, listing), request), {'pilot_plan': first})
        self.assertFalse((self.root / W.STATE).exists())

        self.cli('observe', access='read_only_listing', source=listing, reference='approved read')
        tracker = self.root / 'inputs/priority.csv'
        tracker.write_text('Asset type,Source ID,Scope decision,Priority tier,Priority order,Business owner,Date migrated\n'
                           'workbook,orders-book,Migrate,Tier 1,1,Owner,\nworkbook,other,Defer,Tier 1,2,Owner,\n')
        self.cli('use_existing', tracker='inputs/priority.csv',
                 config=self.save('contracts/config.json', {'instance': 'dev.example'}))
        self.assertEqual(W.pilot_plan(self.root, project, passed=True)['status'], 'selected')
        with self.assertRaisesRegex(ValueError, 'migration.confirm_current_wave'):
            route.check_scope(self.root, project)
        preview = self.cli('preview')
        self.assertEqual(W.pilot_plan(self.root, project, requested=True)['status'], 'preview')
        with self.assertRaisesRegex(ValueError, 'migration.confirm_current_wave'):
            route.check_scope(self.root, project)
        result = self.cli('confirm', digest=preview['preview_sha256'], confirmation_ref='owner approved')
        self.assertEqual([item['asset_id'] for item in result['assets']], ['orders-book'])
        self.assertEqual(route.check_scope(self.root, project), result['wave']['sha256'])
        self.assertEqual(W.pilot_plan(self.root, project, passed=True)['status'], 'confirmed')
        tracker.write_text(tracker.read_text().replace('Defer', 'Migrate'))
        self.assertEqual(W.pilot_plan(self.root, project, passed=True)['status'], 'review_required')
        with self.assertRaisesRegex(ValueError, 'migration.confirm_current_wave'):
            route.check_scope(self.root, project)

    def test_preserve_create_skip_and_resume(self):
        self.init()
        self.assertIsNone(W.pilot_plan(self.root, P.load_project(self.root)[1], requested=True))
        self.assertNotIn('migration_workbook', P.stage_status(self.root))
        self.assertEqual(self.offer()['choices'], ['create', 'use_existing', 'continue'])
        created = self.cli('create', tracker='deliverables/scope.xlsx')
        self.assertEqual(created['status'], 'selected')
        first = (self.root / created['tracker']).read_bytes()
        self.assertEqual(self.cli('create', tracker=created['tracker']), created)
        self.assertEqual((self.root / created['tracker']).read_bytes(), first)
        self.assertEqual(self.cli('continue')['status'], 'continued')
        self.assertEqual(P.plan(self.root)['stage_gates']['migration_workbook']['status'], 'continued')
        self.assertEqual(self.offer()['status'], 'continued')
        self.assertEqual(P.plan(self.root)['migration_treatment'], 'preserve')

    def tracker(self):
        data = io.StringIO(newline='')
        writer = csv.writer(data)
        writer.writerow(['Asset type', 'Source ID', 'Scope decision', 'Priority tier', 'Priority order', 'Business owner', 'Date migrated'])
        writer.writerows([['dashboard', '07', 'Migrate', 'Tier 1', '1', 'Owner', ''],
                          ['look', '07', 'Migrate', 'Tier 1', '2', 'Owner', ''],
                          ['dashboard', '99', 'Defer', 'Tier 1', '3', 'Owner', '']])
        path = 'inputs/customer.csv'
        (self.root / path).write_text(data.getvalue())
        self.lifecycle('use_existing', tracker=path, config=self.save('contracts/config.json', {'instance': 'dev.example'}))
        return path

    def work(self, assets):
        assignment = {'schema_version': 1, 'task_id': 'priority-model', 'domain_id': 'north', 'stage': 'discovery',
                      'role': 'artifact-translator', 'scope_ids': ['source-contract'], 'objective': 'Inspect selected source',
                      'outputs': ['deliverables/observations.json'], 'acceptance': ['Observe the source fields'],
                      'dependency_paths': [], 'unknowns': [], 'authoring_mode': 'provisional', 'migration_assets': assets}
        request = self.save('requests/work.json', {'role': 'artifact-translator', 'inputs': ['contracts/metrics.json'],
                         'output': 'tasks/work.json', 'assignment': assignment})
        return B.call(self.root, 'execution_prepare', {'operation': 'work', 'request': request})

    def test_redesign_existing_review_dispatch_and_drift(self):
        self.init('redesign')
        gate_fixture = W.module('workbook_stage_fixture', BASE / 'tests/stage_gate_fixture.py')
        gate_fixture.bootstrap(self.root, P)
        self.offer()
        tracker = self.tracker()
        preview = self.lifecycle('preview')
        asset = {'asset_type': 'look', 'asset_id': '07'}
        with self.assertRaisesRegex(ValueError, 'confirm_current_wave'):
            self.work([asset])
        receipt = self.lifecycle('confirm', digest=preview['preview_sha256'], confirmation_ref='owner reply 4')
        self.assertEqual(len(receipt['assets']), 2)
        self.assertEqual(B.status(self.root)['stage']['migration_treatment'], 'redesign')
        with self.assertRaisesRegex(ValueError, 'outside_confirmed_wave'):
            self.work([{'asset_type': 'dashboard', 'asset_id': '99'}])
        index = P.packet_data(self.root, 'artifact-translator', ['contracts/metrics.json'])
        self.assertTrue(index['migration_assignment_required'])
        self.assertNotIn('migration_wave', index)
        with self.assertRaisesRegex(ValueError, 'requires_assigned_assets'):
            P.packet(self.root, 'artifact-translator', ['contracts/metrics.json'], None)
        result = self.work([asset])
        saved = P.read_json(self.root / result['packet'])[0]
        self.assertEqual(saved['migration_assets'], [receipt['assets'][1]])
        self.assertEqual(saved['migration_wave'], receipt['wave'])
        self.assertEqual(P.packet_check(self.root, result['packet'])['status'], 'consistent')
        with (self.root / tracker).open('a') as stream:
            stream.write('\r\n')
        status = self.cli('status')
        self.assertEqual(status['status'], 'review_required')
        self.assertNotIn('wave', status)
        self.assertEqual(P.packet_check(self.root, result['packet'])['status'], 'inconsistent')
        self.assertTrue((self.root / receipt['wave']['path']).exists())

    def test_no_offer_from_target_connection_or_net_new(self):
        self.init(None, 'net-new')
        self.save('inputs/omni.json', {'status': 'connected', 'target': 'omni'})
        with self.assertRaisesRegex(ValueError, 'requires_full_migration'):
            self.offer()
        self.assertEqual(self.cli('status')['status'], 'not_offered')
        self.assertNotIn('migration_workbook', B.status(self.root)['stage'])

    def test_dma_confirmation_requires_full_matching_receipt(self):
        self.init()
        self.offer()
        tracker = self.tracker()
        preview = self.lifecycle('preview')
        digest = preview['preview_sha256']
        ref = 'retained DMA owner decision'
        complete = W.register.confirm(self.inventory(), self.root / tracker, {'instance': 'dev.example'}, digest, ref)
        path = self.save('inputs/dma-confirmed.json', {**complete, 'assets': complete['assets'][:1]})
        with self.assertRaisesRegex(ValueError, 'handoff_confirmation_mismatch'):
            self.lifecycle('confirm', digest=digest, confirmation_ref=ref, handoff=path)
        self.assertEqual(self.lifecycle('status')['status'], 'preview')
        self.save(path, complete)
        adopted = self.lifecycle('confirm', digest=digest, confirmation_ref=ref, handoff=path)
        self.assertEqual(adopted['assets'], complete['assets'])

    def test_dma_skip_requires_same_source_capture(self):
        self.init()
        offer = self.offer()
        inv = self.inventory()
        entry = {'choice': 'continue', 'status': 'continued', 'source': {k: inv[k] for k in
                 ('platform', 'instance', 'scope', 'captured_at', 'coverage')}, 'inventory': offer['source']['capture']}
        path = self.save('inputs/dma-choice.json', {'migration_workbook': entry})
        self.assertEqual(self.lifecycle('continue', handoff=path)['status'], 'continued')
        entry['source']['instance'] = 'elsewhere'
        self.save(path, entry)
        with self.assertRaisesRegex(ValueError, 'handoff_skip_mismatch'):
            self.lifecycle('continue', handoff=path)

    def test_actual_looker_export_through_source_host(self):
        self.init()
        fixtures = W.module('workbook_looker_fixture', BASE / 'tests/test_looker_capture.py')
        bridge = W.module('workbook_mcp', SCRIPT.with_name('visual_mcp.py')).Bridge(self.root)
        request = fixtures.request()
        request['evidence_mode'] = 'manual_transfer'
        answer = bridge.call('looker_import_api', {
            'request': self.save('inputs/req.json', request), 'response': self.save('inputs/export.json', fixtures.dashboard()),
            'directory': 'inputs/retained-looker'})
        self.assertIn('migration_workbook', answer)
        inv = P.read_json(self.root / answer['migration_workbook']['inventory']['path'])[0]
        self.assertEqual([a['asset_id'] for a in inv['assets']], [fixtures.DID])
        self.assertEqual(inv['coverage'], 'partial')

    def test_connected_sigma_and_domo_portfolio_keep_only_independent_assets(self):
        self.init()
        fixture = W.module('workbook_sigma_fixture', BASE / 'tests/test_sigma_connected.py').ConnectedSigma()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        req = fixture.request('inventory')
        req['evidence_mode'] = 'live_tenant'
        env = fixture.envelope(req, {'workbooks': [{'workbookId': 'workbook-1', 'name': 'Sales', 'readable': True}],
                                     'dataModels': []})
        source = self.save('inputs/sigma.json', env)
        result = W.connected_listing(self.root, W.pin(self.root, source), req)
        inv = P.read_json(self.root / result['migration_workbook']['inventory']['path'])[0]
        self.assertEqual(inv['assets'], [{'asset_type': 'workbook', 'asset_id': 'workbook-1', 'title': 'Sales'}])
        self.assertEqual(W.connected_listing(self.root, W.pin(self.root, source), {**req, 'evidence_mode': 'synthetic_fixture'}), {})
        domo = W.module('workbook_domo_fixture', BASE / 'tests/test_domo_connected.py').ConnectedDomo()
        domo.setUp()
        self.addCleanup(domo.doCleanups)
        _, _, portfolio = domo.source_return_fixture()
        inv, _ = W.listing(self.root, {'source': self.save('inputs/domo.json', portfolio), 'access': 'approved_export',
                       'scope': 'sales', 'captured_at': '2026-01-04', 'reference': 'approved export'})
        self.assertEqual([(a['asset_type'], a['asset_id']) for a in inv['assets']], [('card', 'card-1')])

    def test_target_capabilities_and_traversal_leave_route_open(self):
        self.init()
        self.save('inputs/access.json', {'status': 'connected', 'model': 'omni-main'})
        for source in ('inputs/access.json', '../outside.json'):
            with self.assertRaises(ValueError):
                self.lifecycle('observe', access='read_only_listing', source=source, reference='target connection')
        self.assertNotIn('migration_workbook', B.status(self.root)['stage'])

    def test_projected_adapter_and_scoped_names(self):
        self.init()
        values = {'schema_version': 1, 'kind': 'source_adapter_result', 'source': 'Tableau',
                  'objects': [{'id': 'object:wb', 'native_id': '01', 'kind': 'workbook', 'name': 'Sales',
                               'details': {'view_count': 7}}, {'id': 'object:dash', 'native_id': 'Orders', 'kind': 'dashboard',
                               'name': 'Orders'}, {'id': 'object:no-id', 'kind': 'workbook', 'native_id': None, 'name': 'Cost'}],
                  'dependencies': [{'source_id': 'object:wb', 'target': 'semantic model'}]}
        result = self.lifecycle('observe', access='approved_export', source=self.save('inputs/tableau.json', values),
                          instance='site-a', scope='published workbooks', captured_at='2026-01-04T00:00:00Z',
                          reference='approved export S2')
        inv = P.read_json(self.root / result['inventory']['path'])[0]
        self.assertEqual((inv['platform'], inv['coverage'], len(inv['assets'])), ('Tableau', 'partial', 1))
        self.assertEqual((inv['assets'][0]['asset_id'], inv['assets'][0]['dependencies']), ('01', ['semantic model']))
        self.assertIn('view_count', inv['assets'][0]['usage'])
        self.assertEqual(result['source']['unidentified_assets'], 2)


if __name__ == '__main__':
    unittest.main()
