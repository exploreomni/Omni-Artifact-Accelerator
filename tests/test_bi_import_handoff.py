"""Offline importer adapter checks. The host, export and remote outcomes are synthetic."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/omni-artifact-accelerator/scripts/bi_import_handoff.py'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


B = load(SCRIPT)
P = B.P
F = load(ROOT / 'tests/migration_route_fixture.py')
G = load(ROOT / 'tests/stage_gate_fixture.py')


class SyntheticHost:
    def __init__(self):
        self.calls = []
        self.observed = []
        self.checks = ['export_definition', 'target_access', 'selected_scope', 'single_writer',
                       'shared_model_bindings', 'mapping_run', 'branch_creation']
        self.risks = []
        self.operations = [B.MODEL, B.CONTENT, B.MAPPING, B.STATUS]
        self.approved = []
        self.start = {'status': 'started', 'run_id': 'synthetic-run'}
        self.observation = {'state': 'BUILDING_DASHBOARD'}
        self.mapping = {'final': True, 'entries': ['private material']}

    def inspect_import(self, binding):
        self.observed.append(binding)
        return {'binding_sha256': B.digest(binding), 'operations': self.operations,
                'checks': self.checks, 'risks': self.risks}

    def authorize_import(self, binding):
        self.observed.append(binding)
        return {'binding_sha256': B.digest(binding), 'approved_risks': self.approved,
                'approval_reference': 'private-approval-fixture'}

    def authorize_import_read(self, binding):
        return {'binding_sha256': B.digest(binding), 'operations': [B.STATUS, B.MAPPING]}

    def reconcile_import(self, binding):
        return {'binding_sha256': B.digest(binding), 'status': 'started', 'run_id': 'recovered'}

    def invoke_import(self, operation, payload, binding):
        self.calls.append((operation, payload, binding))
        if operation == B.STATUS:
            return self.observation
        if operation == B.MAPPING:
            return self.mapping
        if isinstance(self.start, Exception):
            raise self.start
        return self.start


class ImportHandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / 'engagement'
        self.assessment, source, target = F.capture(self.base)
        self.init(self.root)
        self.host = SyntheticHost()
        self.raw = b'{"definition":"synthetic private export"}'
        self.export = 'inputs/fictional.json'
        P.private_write(self.root / self.export, self.raw)
        self.request = {'schema_version': 1, 'operation': B.CONTENT,
                        'objects': {source['source_ids'][0]: 'Fictional workbook'},
                        'files': [{'path': self.export, 'sha256': P.digest(self.raw)}]}

    def init(self, root, method='importer'):
        P.init(root, 'Example', 'migration', 'dashboard', 'none', migration_treatment='preserve',
               assessment=self.assessment, method=method)

    def submit(self):
        with mock.patch.object(P, 'stage_require', return_value={'tail_sha256': 'fixture'}):
            return B.start(self.root, self.request, self.host)

    def test_reject_ambient_tools_legacy_and_incomplete_stage(self):
        regular = self.base / 'regular'
        self.init(regular, 'accelerator')
        for name in ('net-new', 'enhancement', 'migration'):
            root = self.base / name
            P.init(root, name, name, 'dashboard')
            with self.assertRaisesRegex(ValueError, 'explicit_importer'):
                B.start(root, self.request, self.host)
        with self.assertRaisesRegex(ValueError, 'explicit_importer'):
            B.start(regular, self.request, self.host)
        with self.assertRaises(ValueError):
            B.start(self.root, self.request, self.host)
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.host.observed, [])
        self.assertFalse((self.root / B.RECEIPT).exists())

    def test_local_cli_and_read_only_preflight_never_transfer(self):
        path = 'inputs/plan.json'
        P.write_json(self.root / path, self.request)
        for args, expected in ((['preflight', '--request', path], 'needs_host_verification'),
                               (['status'], 'not_started')):
            result = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPT),
                                     '--project', str(self.root), *args],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['status'], expected)
            self.assertNotIn('private export', result.stdout)
        plan = B.preflight(self.root, self.request, self.host)
        self.assertEqual(plan['status'], 'needs_operation_approval')
        self.assertEqual(plan['plan']['parameters']['dashboards'], ['Fictional workbook'])
        self.assertFalse(plan['transfer_authorized'])
        self.assertNotIn('private export', str(self.host.observed))
        self.assertEqual(self.host.calls, [])

    def test_reject_scope_export_shape_revision_and_mapping_drift(self):
        for change in ({'objects': {'other': 'Wrong'}}, {'source': 'https://example.invalid'},
                       {'operation': 'accept-bi-import'}, {'mapping_run_id': ' '},
                       {'files': [{'path': self.export, 'sha256': '0' * 64}]},
                       {'files': [{'path': '../outside', 'sha256': '0' * 64}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                B.preflight(self.root, dict(self.request, **change), self.host)
        for i, (ext, value) in enumerate([('.json', b'[1]'), ('.json', b'{}'),
                                          ('.csv', b'month,revenue')]):
            path = 'inputs/other' + str(i) + ext
            P.private_write(self.root / path, value)
            with self.assertRaises(ValueError):
                B.preflight(self.root, dict(self.request, files=[{'path': path, 'sha256': P.digest(value)}]),
                            self.host)
        self.assertEqual(self.host.observed, [])
        for check in ('target_access', 'single_writer', 'shared_model_bindings', 'export_definition'):
            self.host.checks.remove(check)
            with self.assertRaisesRegex(ValueError, 'verify_definition'):
                self.submit()
            self.host.checks.append(check)
        self.host.operations.remove(B.STATUS)
        with self.assertRaisesRegex(ValueError, 'operations_unavailable'):
            self.submit()
        self.assertFalse(self.host.calls)
        self.assertEqual(B.status(self.root)['status'], 'not_started')

    def test_operation_specific_authority_and_risk_decision(self):
        self.host.risks = ['ai_reconstruction']
        with self.assertRaisesRegex(ValueError, 'risk_approval'):
            self.submit()
        self.assertFalse(self.host.calls)
        self.host.approved = ['ai_reconstruction']
        self.request['mapping_run_id'] = 'verified-source-run'
        self.submit()
        self.assertEqual(self.host.calls[0][1]['mapping_run_id'], 'verified-source-run')
        self.assertNotIn('topics', self.host.calls[0][1])
        self.assertEqual(self.host.calls[0][2]['status'], 'submitting')

    def test_model_only_and_no_automatic_follow_up(self):
        request = dict(self.request, operation=B.MODEL)
        with self.assertRaisesRegex(ValueError, 'invalid_mapping_run'):
            B.preflight(self.root, dict(request, mapping_run_id='previous'))
        self.assertEqual(B.start(self.root, request, self.host)['status'], 'started')
        self.assertEqual(self.host.calls[0][1]['topics'], ['Fictional workbook'])
        self.assertNotIn('dashboards', self.host.calls[0][1])
        self.host.observation = {'state': 'COMPLETE'}
        state = B.refresh(self.root, self.host)
        self.assertIn('verify_shared_model_or_discard', state['review'])
        with self.assertRaisesRegex(ValueError, 'reconcile_first'):
            self.submit()
        self.assertEqual([op for op, *_ in self.host.calls], [B.MODEL, B.STATUS, B.MAPPING])

    def test_preserved_source_real_design_gate_then_single_start_and_resume_by_id(self):
        flow = G.Lifecycle(self.root, P)
        flow.through('brief')
        source = flow.evidence('source')
        baseline = 'contracts/baseline.json'
        P.write_json(self.root / baseline, {'schema_version': 1, 'source_evidence': [source],
            'views': [{'id': 'summary', 'title': 'Sample', 'layout': 'One amount',
                       'components': ['total'], 'controls': [], 'evidence': [source]}],
            'controls': [], 'no_controls_evidence': [source], 'deviations': [],
            'cases': [{'id': 'open', 'action': 'Open sample', 'controls': [], 'persona': 'reader',
                       'state': {}, 'outputs': {'total': 2}, 'evidence': [source]}]})
        offer = P.stage_record(self.root, {'stage': 'options', 'migration_treatment': 'preserve',
                                            'evidence': {'source_baseline': baseline}})
        binding = offer['choice_bindings']['source-baseline']
        flow.host.grants[(P.canonical(binding), 'approval')] = 'fixture-source-owner'

        def carry(spec, design):
            handoff = design['experience_handoff']
            del handoff['concept_manifest_path']
            handoff['treatment_coverage'] = [{'requirement_id': key, 'destination_ids': ['main'],
                'implementation': 'Retain the original comparison.'}
                for key in spec['product']['visual_experience']['follow_up']['requirement_ids']]
            handoff.update(schema_version=2, source_baseline_path=baseline,
                           source_baseline_sha256=offer['migration_baseline']['baseline_sha256'],
                           view_coverage=[{'view_id': 'summary', 'destination_ids': ['main']}], control_coverage=[])

        with P.trusted_stage_provider(flow.host):
            P.stage_record(self.root, {'stage': 'choice', 'receipt_ref': 'approval', 'option_id': 'source-baseline'})
            path = G.selected_handoff(self.root, P, {'evidence': baseline}, transform=carry)
            P.stage_record(self.root, {'stage': 'design', 'resolved': True, 'evidence': {'design': path}})
            first = B.start(self.root, self.request, self.host)
        self.assertEqual(first['status'], 'started')
        self.assertEqual(B.start(self.root, self.request, self.host), first)
        self.assertEqual(P.stage_status(self.root)['migration_route']['import']['run_id'], 'synthetic-run')
        self.assertTrue(B.refresh(self.root, self.host)['pending'])
        self.assertEqual([op for op, *_ in self.host.calls], [B.CONTENT, B.STATUS])
        self.assertEqual(self.host.calls[1][1], {'run_id': 'synthetic-run'})
        self.assertEqual(self.host.calls[0][1]['files'][0]['text'], self.raw.decode())

    def test_ambiguous_start_reconciles_without_retry(self):
        self.host.start = TimeoutError('private response')
        self.assertEqual(self.submit()['status'], 'uncertain')
        self.assertEqual(self.submit()['status'], 'uncertain')
        with self.assertRaisesRegex(ValueError, 'reconcile_import_first'):
            P.routing_helper('migration_route').successor(self.root, self.assessment, 'dashboard', 'accelerator')
        self.assertEqual(B.reconcile(self.root, self.host)['run_id'], 'recovered')
        self.assertEqual(self.submit()['run_id'], 'recovered')
        self.assertEqual(len(self.host.calls), 1)
        self.assertNotIn('private', (self.root / B.RECEIPT).read_text())

    def test_refused_submission_is_not_a_started_run(self):
        self.host.start = {'status': 'refused', 'run_id': 'unstarted'}
        self.assertEqual(self.submit()['status'], 'uncertain')
        with self.assertRaisesRegex(ValueError, 'matching_started_run'):
            B.reconcile(self.root, self.host)
        with self.assertRaisesRegex(ValueError, 'reconcile_or_check'):
            B.refresh(self.root, self.host)
        self.host.reconcile_import = lambda b: dict(binding_sha256=B.digest(b), status='not_submitted',
                                                     evidence_reference='fixture-no-remote-job')
        self.assertFalse(B.reconcile(self.root, self.host)['pending'])
        self.assertEqual(self.submit()['status'], 'not_submitted')
        self.assertEqual(len(self.host.calls), 1)

    def test_readiness_and_mapping_have_separate_review_obligations(self):
        self.submit()
        self.host.observation = {'state': 'READY_FOR_REVIEW', 'run_id': 'other'}
        with self.assertRaisesRegex(ValueError, 'saved_run_id'):
            B.refresh(self.root, self.host)
        self.host.observation = {'state': 'READY_FOR_REVIEW', 'documents': [{'error': 'private message'}],
                                 'fidelity': {'clean': 4, 'approximated': 1, 'ai': 2, 'dropped': 3},
                                 'access_controls_withheld': 2, 'excluded': 1}
        self.host.mapping['final'] = False
        state = B.refresh(self.root, self.host)
        self.assertTrue(state['pending'])
        self.assertFalse(state['verified_delivery'])
        self.assertEqual(state['status'], 'review_required')
        for item in ('withheld_access_rules', 'ai', 'dropped', 'approximated', 'missing_or_failed_documents',
                     'excluded_objects', 'verify_saved_tile_queries', 'verify_filter_and_reset_states',
                     'final_mapping_unavailable'):
            self.assertIn(item, state['review'])
        self.assertNotIn('private', (self.root / B.RECEIPT).read_text())
        self.host.verify_import_disposition = lambda b: dict(
            binding_sha256=B.digest(b), run_id=b['run_id'], status='reviewed_no_pending_writes',
            evidence_reference='fixture-independent-disposition')
        self.assertFalse(B.release_ownership(self.root, self.host)['pending'])
        self.assertFalse(B.status(self.root)['verified_delivery'])
        self.assertTrue(all(op in (B.CONTENT, B.STATUS, B.MAPPING) for op, *_ in self.host.calls))

    def test_failed_job_stops_without_poll_or_repeat(self):
        self.submit()
        self.host.observation = {'state': 'FAILED', 'error': 'private failure'}
        self.assertFalse(B.refresh(self.root, self.host)['pending'])
        self.assertEqual(self.submit()['status'], 'failed')
        with self.assertRaisesRegex(ValueError, 'reconcile_or_check'):
            B.refresh(self.root, self.host)
        self.assertEqual(len(self.host.calls), 2)

    def test_compare_independent_observations_keeps_access_and_control_misses_visible(self):
        self.submit()
        self.host.observation = {'state': 'READY_FOR_REVIEW'}
        B.refresh(self.root, self.host)
        key = next(iter(self.request['objects']))
        source = {key: {'mapping': {'amount': 'orders.amount'}, 'access': {'scope': 'regional'},
                        'queries': {'amount': 'expected result'}, 'filters': {'date': {
                            'default': 'month', 'changed': 'week', 'reset': 'month'}}}}
        observed = json.loads(json.dumps(source))
        observed[key]['filters']['date']['reset'] = 'week'
        observed[key]['access']['scope'] = 'global'
        self.host.observe_import = lambda b: dict(binding_sha256=B.digest(b), run_id=b['run_id'],
            source=source, target=observed, evidence_reference='fixture-independent-reads')
        result = B.compare_import(self.root, self.host)
        self.assertEqual(result['comparison']['differences'], {key: ['access', 'filters']})
        self.assertNotIn('expected result', (self.root / B.RECEIPT).read_text())
        observed[key] = json.loads(json.dumps(source[key]))
        result = B.compare_import(self.root, self.host)
        self.assertEqual(result['comparison']['differences'], {})
        self.assertFalse(result['verified_delivery'])
        del source[key]['filters']['date']['changed']
        with self.assertRaisesRegex(ValueError, 'control_states_required'):
            B.compare_import(self.root, self.host)
        self.assertNotIn('comparison', B.refresh(self.root, self.host))

    def test_poll_failures_are_bounded_without_spending_retries_on_normal_progress(self):
        self.submit()
        for _ in range(3):
            self.assertEqual(B.refresh(self.root, self.host)['status'], 'started')
        self.host.observation = {'status_code': 429}
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, 'wait_for_rate_limit'):
                B.refresh(self.root, self.host)
        self.assertEqual(B.status(self.root)['read_failures'], 2)
        with self.assertRaisesRegex(ValueError, 'reconcile_read_transport'):
            B.refresh(self.root, self.host)
        self.assertEqual(len(self.host.calls), 6)
        self.host.observation = {'state': 'READY_FOR_REVIEW'}
        self.host.authorize_import_read = lambda b: dict(binding_sha256=B.digest(b),
            operations=[B.STATUS, B.MAPPING], recovery_reference='fixture-quota-recovered')
        state = B.refresh(self.root, self.host)
        self.assertNotIn('read_failures', state)
        self.assertIn('verify_access_controls', state['review'])
        self.assertEqual([op for op, *_ in self.host.calls].count(B.CONTENT), 1)

    def test_approval_replay_and_drift_never_write(self):
        self.host.authorize_import = lambda _: {'binding_sha256': 'recorded-grant'}
        with self.assertRaisesRegex(ValueError, 'host_binding_mismatch'):
            self.submit()

        def grant_after_drift(binding):
            P.private_write(self.root / 'inputs/route-source.json', b'{}', replace=True)
            return {'binding_sha256': B.digest(binding), 'approval_reference': 'fixture', 'approved_risks': []}

        self.host.authorize_import = grant_after_drift
        with self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.host.calls)
        self.assertFalse((self.root / B.RECEIPT).exists())

    def test_stale_receipt_and_concurrent_writer_block(self):
        with P.routing_helper('migration_route').writer(self.root, 'importer'):
            with self.assertRaises((OSError, ValueError)):
                self.submit()
        self.assertEqual(self.host.calls, [])
        self.submit()
        receipt = P.read_json(self.root / B.RECEIPT)[0]
        receipt['receipt']['run_id'] = 'other'
        P.write_json(self.root / B.RECEIPT, receipt, replace=True)
        with self.assertRaisesRegex(ValueError, 'receipt_changed'):
            self.submit()
        self.assertEqual(len(self.host.calls), 1)


if __name__ == '__main__':
    unittest.main()
