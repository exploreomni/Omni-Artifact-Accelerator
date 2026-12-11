"""Source-neutral publication receipts use the existing registry and qualified host evidence."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/custom_chart_publication.py'
spec = importlib.util.spec_from_file_location('tested_chart_publication', path)
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)
R = pub._registry_tools()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'project'
        R.P.init(self.root, 'Synthetic', 'net-new', 'dashboard', 'none')
        self.target = dict(origin='https://tenant.invalid', folder_id='folder', document_id='doc', owner_id='user')
        self.source = dict(platform='net-new', origin='https://tenant.invalid', dashboard_id='brief')
        self.candidate = 'e' * 64
        self.gate = patch.object(R.P, 'stage_require', return_value={'required': True,
            'release_ready': True, 'candidate_sha256': self.candidate}).start()
        self.freeze = patch.object(R, 'freeze_check').start()
        self.addCleanup(patch.stopall)
        self.config = R.CHARTS.rules().stamp_config({'spec': {'mark': 'point',
            'encoding': {'x': {'field': 'x', 'type': 'quantitative'}}}})
        self.tile = {'type': 'query', 'query': {'fields': ['x', 'n']}, 'visConfig': {'visConfig':
            {'visType': 'vegalite', 'config': self.config}}}
        self.body = {'queryPresentations': {'order': ['1'], 'data': {'1': self.tile}}, 'controls': {},
                     'containers': [], 'name': 'Synthetic'}
        self.bindings = {'1': {'source_type': 'scatter', 'model_reference': 'native-model-r1',
            'model_fields': {'x': 'number', 'n': 'number'}, 'code_chart': {'need': 'specialized_scatter',
            'native_sufficient': False, 'native_capability': 'scatter', 'reason': 'layered series',
            'interaction_tradeoff': 'fixed legend'}}}
        self.build = {'schema_version': 'custom-chart-publication-build.v1', 'source': self.source,
            'target': self.target, 'operation': 'create', 'generated_keys': ['1'], 'builder_sha256': R.builder_sha256(),
            'pins': {'payload': self.pin('payload', self.body, size=True), 'expected_state': self.pin('expected', self.body),
                     'bindings': self.pin('bindings', self.bindings), 'source_capture': self.pin('source', {'source_identity': self.source})}}
        self.staged = {'phase': 'candidate', 'state': self.body, 'candidate_sha256': self.candidate,
                       'target': {**self.target, 'revision': 'draft-r1'}}
        self.live = deepcopy(self.staged)
        self.live['phase'] = 'published'
        self.live['target']['revision'] = 'main-r2'
        renderer = R.sibling('dashboard_render').CUSTOM
        chart = renderer.binding(self.tile, '1', R.CHARTS)
        labels = {'axis': '2', 'value': '3'}
        fixture = {'schema_version': 'chart-probe.v1', 'query_sha256': chart['query_sha256'],
            'runtime_profile_sha256': 'a' * 64, 'field_metadata_ref': 'source', 'field_types': {'x':'number','n':'number'},
            'field_metadata': self.pin('meta', {'schema_version': 'chart-field-metadata.v1', 'query_sha256': chart['query_sha256'],
                                               'fields': {'x': 'number', 'n': 'number'}, 'model_ref': 'native-model-r1'}),
            'probe': {'axis_field': 'x', 'value_field': 'n'}, 'rows': [{'x': 2, 'n': 3}], 'expected_labels': [labels]}
        fix_pin = self.pin('fixture', fixture)
        observations = []
        for i, case in enumerate(renderer.requests(fixture, chart, fix_pin['sha256'])):
            observations.append(self.pin('obs' + str(i), {'request': case, 'schema_version': 'chart-render-observation.v1',
                'runtime': {'engine': 'vega-scenegraph', 'version': 'fixture', 'profile_sha256': 'a' * 64},
                'drawn_renderer': 'vegalite', 'fallback': False, 'observed_zone': case['zone'],
                'marks': [{'row_index': 0, 'tooltip': labels, 'coordinate': 1, 'axis_coordinate': 1}]}))
        self.checks = {'1': {'fixture': fix_pin, 'offline': observations}}
        self.trusted = True

    def pin(self, name, content, size=False):
        raw = json.dumps(content).encode()
        path = 'evidence/' + name + '.json'
        (self.root / path).write_bytes(raw)
        pin = {'path': path, 'sha256': R.P.digest(raw)}
        if size:
            pin['bytes'] = len(raw)
        return pin

    def publication_evidence(self, binding):
        return self.pin('proof', {'binding': binding, 'approval_reference': 'scoped-auth',
            'staged': self.pin('staged', self.staged), 'published': self.pin('live', self.live),
            'custom_chart_checks': self.checks})

    def verify_publication(self, binding):
        return self.trusted and binding['target'] == self.target and binding['candidate_sha256'] == self.candidate

    def record(self, previous=None):
        return pub.record_publication(self.root, self.pin('build', self.build), self.candidate,
                                      self, previous_stamp_sha256=previous)

    def test_new_dashboard_registered_and_retry_is_idempotent(self):
        result = self.record()
        self.assertEqual(result['status'], 'recorded')
        self.assertEqual(self.record(), {**result, 'status': 'already_recorded'})
        stamp = R.prior_target(self.root, self.target)
        self.assertEqual(stamp['tiles']['1']['origin'], 'generated')
        self.assertEqual(stamp['tiles']['1']['config_sha256'], R.CHARTS.digest(self.tile['visConfig']))
        self.assertTrue(self.freeze.called)

    def test_non_looker_source_uses_same_registry(self):
        self.source['platform'] = 'tableau'
        self.build['pins']['source_capture'] = self.pin('source', {'source_identity': self.source})
        self.assertEqual(self.record()['status'], 'recorded')
        self.assertEqual(R.prior_target(self.root, self.target)['source']['platform'], 'tableau')

    def test_target_lint_and_published_full_state(self):
        self.live['state']['controls']['value'] = False
        with self.assertRaisesRegex(ValueError, 'content_drift'):
            self.record()
        self.live['state']['controls'] = {}
        self.staged['target']['folder_id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'exact_staged'):
            self.record()
        self.staged['target']['folder_id'] = self.target['folder_id']
        self.build['pins']['bindings'] = self.pin('bindings', {})
        with self.assertRaisesRegex(ValueError, 'typed_custom'):
            self.record()
        self.assertFalse(R.registry(self.root))

    def test_refuses_unauthenticated_or_unobserved_publication(self):
        self.trusted = False
        with self.assertRaisesRegex(ValueError, 'authenticated_publication'):
            self.record()
        self.trusted = True
        self.checks.clear()
        with self.assertRaisesRegex(ValueError, 'render_required'):
            self.record()
        self.assertFalse(R.registry(self.root))

    def test_forged_generated_claim_or_submitted_query(self):
        self.build['generated_keys'] = []
        with self.assertRaisesRegex(ValueError, 'generated_keys'):
            self.record()
        self.build['generated_keys'] = ['1']
        other = deepcopy(self.body)
        other['queryPresentations']['data']['1']['query']['fields'] = ['analyst-field']
        self.build['pins']['payload'] = self.pin('payload',other, size=True)
        with self.assertRaisesRegex(ValueError, 'submitted_presentation_content_drift'):
            self.record()

    def test_render_cannot_substitute_another_model(self):
        self.bindings['1']['model_reference'] = 'unrelated-model'
        self.build['pins']['bindings'] = self.pin('different-bindings', self.bindings)
        with self.assertRaisesRegex(ValueError, 'render_model_field_bindings_differ'):
            self.record()

    def test_release_and_frozen_artifact_gate(self):
        self.gate.return_value['release_ready'] = False
        with self.assertRaisesRegex(ValueError, 'current_publication_reviews'):
            self.record()
        self.gate.return_value['release_ready'] = True
        self.freeze.side_effect = ValueError('frozen_artifact_changed')
        with self.assertRaisesRegex(ValueError, 'frozen_artifact_changed'):
            self.record()

    def test_native_only_update_carries_existing_generated_tile_forward(self):
        self.record()
        old = R.prior_target(self.root, self.target)
        self.build['operation'] = 'update'
        self.build['pins']['baseline'] = self.pin('before', self.live)
        self.build['generated_keys'] = []
        updated = deepcopy(self.body)
        native = {'type': 'query', 'query': {'fields': ['n']}, 'visConfig': {'chartType': 'bar'}}
        updated['queryPresentations']['data']['2'] = native
        updated['queryPresentations']['order'].append('2')
        self.build['pins'].update(payload=self.pin('patch', {'queryPresentations': {
            'data': {'2': native}, 'order': ['1', '2']}}, size=True),
            expected_state=self.pin('new-expected', updated), bindings=self.pin('new-bindings', {}))
        self.staged['state'] = deepcopy(updated)
        self.live['state'] = deepcopy(updated)
        self.live['target']['revision'] = 'main-r3'
        self.checks = {}
        self.assertEqual(self.record(R.hash_json(old))['status'], 'recorded')
        stamp = R.prior_target(self.root, self.target)
        self.assertEqual(stamp['tiles']['1']['origin'], 'generated')
        self.assertEqual(stamp['tiles']['2']['origin'], 'reviewed_native')

    def test_cas_and_external_changes_block_record(self):
        with self.assertRaisesRegex(ValueError, 'concurrent_dashboard_delivery'):
            self.record('incorrect')
        self.record()
        prior = R.prior_target(self.root,self.target)
        before = deepcopy(self.live)
        before['state']['queryPresentations']['data']['1']['analyst-added'] = 'preserve'
        self.build.update(operation='update')
        self.build['pins']['baseline'] = self.pin('before', before)
        with self.assertRaisesRegex(ValueError, 'external_presentation_write_refused'):
            self.record(R.hash_json(prior))
        self.assertEqual(prior, R.prior_target(self.root,self.target))


if __name__ == '__main__':
    unittest.main()
