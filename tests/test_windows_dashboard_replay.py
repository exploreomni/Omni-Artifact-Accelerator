"""Saved synthetic dashboard evidence. No live adapter, tenant, token or CLI."""
import copy
from dataclasses import asdict
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_standalone as fixtures

m, native = fixtures.m, fixtures.native
v = native.WORKFLOW
P = v.ap


class DashboardReplay(unittest.TestCase):
    write = fixtures.StandaloneTests.write

    def prepare_records(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name).resolve() / 'saved dashboard'
        P.init(root, 'Offline dashboard evidence', 'migration', 'dashboard')
        self.project = P.load_project(root)[1]
        fake = fixtures.SemanticOmni(root)
        target = asdict(native.TargetConfig('https://tenant.omniapp.co', 'migration', 'sales',
            'sales-draft', 'model-1', 'member-1', 'branch-1', 'OAA_TEST_TOKEN'))
        translator = fixtures.n.fixtures.t
        query = {'fields': ['orders.revenue']}
        facets = {'visual': 'bar', 'query': query, 'layout': {'order': 1}, 'filters': {},
                  'interactions': [], 'security': 'fixture-reader', 'content': 'Reviewed revenue'}
        self.write('source.json', {'schema_version': 1, 'kind': 'omni_analyst_inventory_input',
            'platform': 'synthetic', 'assets': [{'source_id': 'original-revenue', 'kind': 'visual',
            'scope': 'synthetic-sales', 'evidence_refs': ['synthetic-source'],
            'facets': {k: {'status': 'observed', 'value': val} for k, val in facets.items()}}]})
        self.write('inventory.json', translator.translate(P.read_bytes(root / 'source.json'), 'normalized-inventory'))
        v.prepare(root, 'source.json', 'inventory.json', 'requirements.json')
        req = v.load(root, 'requirements.json')
        req.update(route='reuse_existing', route_reference='synthetic-reuse')
        for item in req['items']:
            item['parity'] = {key: 'adapted' for key in item['parity']}
        self.write('requirements.json', req)
        tile = {'type': 'query', 'name': 'Reviewed revenue', 'topicName': 'orders',
                'query': query, 'visConfig': {'chartType': 'bar'}}
        payload = {'queryPresentations': {'data': {'2': tile}}}
        ownership = {'query_keys': ['2'], 'control_ids': [], 'container_keys': [], 'settings': [],
                     'metadata': [], 'tab_order': False, 'control_order': False}
        self.write('payload.json', payload)
        self.write('ownership.json', ownership)
        binding = {'source_asset_keys': [item['asset_key'] for item in req['items']], 'query_key': '2',
                   'topic': 'orders', 'query': query, 'field_ids': query['fields']}
        spec = {'schema_version': 1, 'kind': 'analyst_existing_omni_baseline_spec',
                'requirements_path': 'requirements.json', 'payload_path': 'payload.json',
                'ownership_path': 'ownership.json', 'review_ref': 'synthetic-review', 'bindings': [binding]}
        self.write('baseline-spec.json', spec)

        def pin(path):
            return m.pin(root, self.project, path)

        before = {'target': target, 'identity': fake.identity, 'draft_context': fake.meta, 'state': fake.state}
        before['snapshot_sha256'] = native.digest(before)
        snapshot = {'target': target, 'identity': fake.identity, 'draft_context': fake.meta,
                    'topics': {'orders': fake.topic}, 'models': fake.models, 'resolved_model': fake.yaml}
        baseline = m.cw.sealed({'schema_version': 1, 'kind': 'analyst_existing_omni_baseline',
            'project_id': self.project['id'], 'route': req['route'], 'route_reference': req['route_reference'],
            'organization': {'tenant_origin': target['base_url'], 'identifier_basis': 'configured_https_tenant_origin'},
            'target': target, 'spec': pin('baseline-spec.json'), 'requirements': pin('requirements.json'),
            'payload': pin('payload.json'), 'ownership': pin('ownership.json'), 'bindings': [binding],
            'review_ref': spec['review_ref'], 'source_files': [pin(p['path']) for p in req['source_files']],
            'inspection': {'inspected_at': '2026-01-01T00:00:00Z', 'semantic_snapshot': snapshot, 'native_document': before},
            'semantic_sha256': native.digest(snapshot),
            'definitions': native._standalone_module().semantic_definitions(snapshot, [binding]),
            'authorizes_target_write': False, 'native_verified': False, 'business_accepted': False})
        self.write('baseline.json', baseline)
        check = {'baseline_sha256': baseline['sha256'], 'semantic_sha256': baseline['semantic_sha256'],
                 'semantic_snapshot': snapshot, 'checked_at': '2026-01-01T00:01:00Z'}
        state = copy.deepcopy(fake.state)
        state['queryPresentations']['data']['2'] = tile
        candidate = {'contract': native.CONTRACT, 'target': target, 'before': before, 'expected_state': state,
            'payload': payload, 'ownership': ownership, 'standalone_baseline_check': check,
            'standalone_baseline': {key: baseline[key] for key in ('sha256', 'semantic_sha256')},
            'pins': {'source_files': [pin('requirements.json'), pin('source.json')], 'semantic_file': pin('baseline.json'),
                     'payload_file': pin('payload.json'), 'ownership_file': pin('ownership.json')},
            'visual_requirements': {'file': pin('requirements.json'), 'route': req['route'],
                'route_reference': req['route_reference'], 'source_files': req['source_files']}}
        sha = native.digest(candidate)
        candidate['candidate_sha256'] = sha
        candidate_path = f'.omni-native/candidates/{sha}.json'
        execution = f'.omni-native/executions/{sha}'
        (root / '.omni-native/candidates').mkdir(parents=True)
        (root / execution).mkdir(parents=True)
        self.write(candidate_path, candidate)
        intent = {'contract': native.CONTRACT, 'target': target, 'candidate_sha256': sha,
                  'authorization_ref': 'synthetic-only', 'status': 'intent_persisted'}
        self.write(execution + '/intent.json', intent)
        readback = {'target': target, 'identity': fake.identity, 'draft_context': fake.meta, 'state': state}
        readback['snapshot_sha256'] = native.digest(readback)
        self.write(execution + '/receipt.json', {**intent, 'status': 'readback_matched', 'readback': readback,
            'native_verified': False, 'business_accepted': False, 'published': False, 'standalone_baseline_check': check})
        fixtures.StandaloneTests.record_cases(self, req, {'path': candidate_path, 'candidate_sha256': sha})

        # Exercise the DMA return wrapper against the very same surface proof.
        # An unselected semantic catalog remains an explicit assessment gap.
        self.write('context.json', m.cw.sealed({'schema_version': 1, 'kind': 'analyst_dma_context',
            'migration_scope': 'full_dashboard', 'authorizes_target_write': False}))
        self.write('dma-scope-spec.json', {**v.load(root, 'scope-spec.json'), 'backend_context_path': 'context.json'})
        m.freeze(root, 'dma-scope-spec.json', 'dma-scope.json')
        delivery = {k: self.return_spec[k] for k in ('candidate_path', 'execution_receipt_path', 'coverage_path')}
        self.write('dma-return-spec.json', {'schema_version': 1, 'kind': 'analyst_migration_return_spec',
            'scope_sha256': v.load(root, 'dma-scope.json')['sha256'], 'candidate_review_sha256': None,
            'assets': [{'asset_id': 'sales', 'surface': 'dashboard', 'unit_ids': ['dashboard'],
                        'candidate_review_sha256': None, 'files': {role: [candidate_path] for role in m.FILE_ROLES}}],
            'surface_deliveries': {'dashboard': delivery}, 'unresolved': [], 'lanes': []})

    def test_proof_is_transport_free_and_checks_drift_on_both_routes(self):
        self.prepare_records()
        loader = importlib.util.spec_from_file_location
        getitem = type(os.environ).__getitem__

        def offline(name, path, *args, **kwargs):
            self.assertNotEqual(Path(path).name, 'cli_process.py')
            return loader(name, path, *args, **kwargs)

        def guarded(env, key):
            self.assertNotIn(key.upper(), ('OMNI_API_TOKEN', 'OAA_TEST_TOKEN'))
            return getitem(env, key)

        with patch.object(importlib.util, 'spec_from_file_location', offline), \
                patch.object(type(os.environ), '__getitem__', guarded), \
                patch('subprocess.Popen', side_effect=AssertionError('CLI invoked')), \
                patch('socket.socket.connect', side_effect=AssertionError('network access')):
            for prefix in ('', 'dma-'):
                with self.subTest(route=prefix or 'standalone'):
                    scope, spec, output = [prefix + p for p in ('scope.json', 'return-spec.json', 'return.json')]
                    m.prepare_return(self.root, scope, spec, output)
                    self.assertEqual(m.verify_return(self.root, output)['status'], 'consistent')
                    record = v.load(self.root, output)
                    self.assertFalse(record['authorizes_target_write'])
                    self.assertFalse(record['migration_accepted'])
                    proof = record['surface_deliveries']['dashboard'] if prefix else record
                    self.assertEqual(proof['native_verification'], 'recorded_readback_only')
                    self.assertEqual(v.load(self.root, 'coverage.json')['pending_cases'], [])
                    self.assertEqual(proof['gaps'], [] if prefix else [{'code': 'retained_source_gaps'}])
                    for path in ('payload.json', 'baseline.json', self.return_spec['execution_receipt_path']):
                        with self.subTest(path=path):
                            original = P.read_bytes(self.root / path)
                            try:
                                value = v.load(self.root, path)
                                if path == 'payload.json':
                                    value['queryPresentations']['data']['2']['query']['fields'] = ['orders.count']
                                    self.write(path, value)
                                elif path == 'baseline.json':
                                    value['inspection']['semantic_snapshot']['models'] = {}
                                    value.pop('sha256')
                                    self.write(path, m.cw.sealed(value))
                                else:
                                    (self.root / path).unlink()
                                with self.assertRaises(ValueError):
                                    m.build_return(self.root, self.project, scope, spec)
                            finally:
                                (self.root / path).write_bytes(original)

    def test_offline_object_cannot_dispatch_or_create_a_store(self):
        with tempfile.TemporaryDirectory() as fresh:
            evidence = native.DashboardEvidence(fresh, None)
            self.assertFalse(hasattr(evidence, 'execute'))
            self.assertFalse(hasattr(evidence, '_token'))
            self.assertFalse(hasattr(evidence, '_cli'))
            self.assertFalse(list(Path(fresh).iterdir()))
            with (Path(fresh) / 'legacy.yaml').open('wb') as stream:
                stream.truncate(native.MAX_JSON + 1)
            with self.assertRaisesRegex(native.NativeError, 'JSON exceeds bounded size'):
                evidence._read('legacy.yaml')
            self.assertEqual(evidence._pin('legacy.yaml')['bytes'], native.MAX_JSON + 1)


if __name__ == '__main__':
    unittest.main()
