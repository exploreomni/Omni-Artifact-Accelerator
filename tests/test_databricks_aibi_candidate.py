"""Synthetic private candidates and journal evidence. No service or renderer."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from runpy import run_path
import unittest


here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('candidate',
    here.parent / 'skills/omni-artifact-accelerator/scripts/databricks_aibi_candidate.py')
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)
P, digest = candidate.P, candidate.digest
authoring = candidate._load(Path(candidate.__file__).with_name('databricks_aibi_authoring.py'))
fixture = run_path(str(here / 'stage_gate_fixture.py'))
private_project = run_path(str(here / 'private_project.py'))['private_project']


class CandidateTests(unittest.TestCase):
    def prepare(self, surface='dashboard', *, security=True):
        root = self.root = private_project(self) / 'pilot'
        P.init(root, 'Activity', 'migration', surface, 'none',
               migration_treatment='preserve', source_platform='databricks_aibi')
        fixture['bootstrap'](root, P, app_release=True)
        life = self.life = fixture['Lifecycle'](root, P)
        life.through('brief')
        query = dict(datasetName='activity', fields=[dict(name='region', expression='region_code')])
        widget = dict(name='count', queries=[dict(name='main', query=query)], spec=dict(version=2, widgetType='table'))
        source = 'inputs/board.lvdash.json'
        P.write_json(root / source, dict(datasets=[dict(name='activity', datasetType='table',
            tableName='demo.events.activity', fields=[dict(name='region')])], pages=[dict(name='overview',
            layout=[dict(position=dict(x=0, y=0, width=2, height=2), widget=widget)])]))
        self.asset, = candidate.flow._local('databricks_aibi_source').reader.capture(
            (root / source).read_bytes(), instance='sample', dashboard_id='board', revision='draft-1',
            captured_at='2026-04-01T00:00:00Z', expected={'overview': ['count']})['assets']
        pid = self.pid = self.asset['placements'][0]['id']
        baseline = 'contracts/source-baseline.json'
        source_spec = dict(schema_version=1, source_evidence=[source],
            views=[dict(id='summary', title='Summary', layout='Region',
                        components=[pid], controls=[], evidence=[source])], controls=[], no_controls_evidence=[source],
            cases=[dict(id='open', action='Open summary', controls=[], persona='reader', state={},
                        outputs={pid: 2}, evidence=[source])], deviations=[])
        if surface == 'dashboard':
            source_spec['dashboard_scope'] = dict(source_dashboard_ids=['board'], request_evidence=[source])
            source_spec['views'][0]['source_dashboard_id'] = 'board'
        P.write_json(root / baseline, source_spec)
        offer = P.stage_record(root, dict(stage='options', migration_treatment='preserve',
                                          evidence=dict(source_baseline=baseline)))
        base = offer['migration_baseline']['baseline_sha256']
        life.host.grants[P.canonical(offer['choice_bindings']['source-baseline']), 'receipt'] = 'fixture-owner'
        self.enterContext(P.trusted_stage_provider(life.host))
        P.stage_record(root, dict(stage='choice', option_id='source-baseline', receipt_ref='receipt'))

        def source_design(intent, design):
            if surface == 'dashboard':
                design['destinations'][0]['document_key'] = 'summary'
            handoff = design['experience_handoff']
            del handoff['concept_manifest_path']
            handoff['treatment_coverage'] = [dict(requirement_id=key, destination_ids=['main'],
                implementation='Keep the approved visual treatment in the main view.')
                for key in intent['product']['visual_experience']['follow_up']['requirement_ids']]
            handoff.update(schema_version=2, source_baseline_path=baseline, source_baseline_sha256=base,
                           view_coverage=[dict(view_id='summary', destination_ids=['main'])], control_coverage=[])

        design = fixture['selected_handoff'](root, P, {'evidence': baseline}, transform=source_design)
        P.stage_record(root, dict(stage='design', resolved=True, evidence=dict(design=design)))
        tile = dict(name='Activity', type='query', topicName='weekly', isSql=False, visConfig=dict(chartType='bar'),
                    query=dict(fields=['weekly.region'], table='weekly', limit=20, calculations=[], column_totals={},
                               fill_fields=[], pivots=[], row_totals={}, userEditedSQL=''))
        saved = dict(data={'1': tile}, order=['1'])
        origin = 'https://sample.example'
        if surface == 'dashboard':
            self.state = dict(queryPresentations=saved, containers=[dict(type='page', instanceKey='main',
                children=[dict(instanceKey='summary-tile', referenceKey='1')])])
            artifact, app_spec = 'evidence/dashboard.json', None
            P.write_json(root / artifact, self.state)
            files = [artifact]
        else:
            artifact, app_spec = 'evidence/sample.html', 'evidence/app.json'
            html = ('<main id="summary" data-oaa-consumer="summary-tile"></main>'
                    '<script>bind("summary-tile","1")</script>')
            (root / artifact).write_text(html, encoding='utf-8', newline='\n')
            P.write_json(root / app_spec, dict(base_url=origin, slug='summary', model_id='model',
                name='Activity', description='', queryPresentations=saved))
            expected = life.evidence('independent')
            consumers = P.routing_helper('native_data_consumers')
            refresh = P.routing_helper('product_intent').refresh_report(P.intent_helper().load_selected(root)['spec'])
            P.write_json(root / consumers.MANIFEST, dict(schema_version=1, kind='native_data_consumers',
                document_id='summary', html_sha256=P.digest(html.encode()), presentations_sha256=P.digest(P.canonical(saved)),
                refresh_policy=refresh['policy'], consumers=[dict(id='summary-tile', element_id='summary', mode='live',
                    expectation=dict(path=expected, sha256=P.digest((root / expected).read_bytes())),
                    expectation_basis='independent_calculation', sources=[dict(query_key='1', fields=['weekly.region'],
                    tile_sha256=P.digest(P.canonical(tile)), script_fragment='bind("summary-tile","1")')])]))
            files = [artifact, app_spec, consumers.MANIFEST]
        frozen = P.stage_record(root, dict(stage='candidate', iteration_id='one', builders=['builder'], artifacts=files))
        self.scope = dict(proposal_sha256=digest('proposal'), wave_sha256=digest('wave'), asset_id='board',
            instance='sample', source_revision='draft-1', source_sha256=self.asset['source_sha256'], destination=surface,
            project_id=P.load_project(root)[1]['id'], model_id='model', document_id='summary', origin=origin,
            baseline_path=baseline, source_path=source, baseline_sha256=base, artifact_path=artifact, app_spec_path=app_spec,
            candidate_sha256=frozen['candidate_sha256'], iteration_sha256=frozen['candidate']['event_sha256'],
            artifacts=frozen['candidate']['artifacts'], packages=[], bindings={pid: dict(view_id='summary',
                target_page='main', target_id='summary-tile', queries=dict(main=dict(key='1', tile_sha256=digest(tile))))})
        if security:
            self.review('security')

    def review(self, name):
        evidence = dict(review=self.life.evidence(name))
        if name == 'qa':
            evidence['migration_observations'] = 'evidence/observations.json'
            P.write_json(self.root / evidence['migration_observations'], dict(schema_version=1,
                candidate_sha256=self.scope['candidate_sha256'], baseline_sha256=self.scope['baseline_sha256'],
                controls=[], cases=[dict(id='open', persona='reader', state={}, outputs={self.pid: 2},
                                        evidence=[self.life.evidence('observed', 'Observed count 2')])]))
        return P.stage_record(self.root, dict(stage='review', scope=name, reviewer='review-' + name,
            outcome='resolved', basis='source', evidence=evidence, iteration_sha256=self.scope['iteration_sha256'],
            candidate_sha256=self.scope['candidate_sha256']))

    def verify(self, *, scope=None, release=False):
        scope = self.scope if scope is None else scope
        return candidate.verify(self.root, self.asset, scope, digest(scope), release=release)

    def held(self, **changes):
        with self.assertRaisesRegex(ValueError, '^databricks_aibi.candidate_evidence_required$'):
            self.verify(scope=dict(self.scope, **changes))

    def approved(self, *, release=False, create=False):
        scope = self.scope
        request = {k: scope[k] for k in authoring._SHARED}
        before = {k: scope[k] for k in ('origin', 'model_id', 'asset_id', 'destination', 'wave_sha256')}
        before.update(private=True, draft_id=None, document_id=None if create else scope['document_id'],
                      absence_sha256=digest('absent') if create else None)
        request.update(before=before, nonce=digest('request'), mode='rehearsal', release=release,
                       asset_sha256=digest(self.asset), checkpoint_sha256=digest('checkpoint'),
                       decision_sha256=digest('decision'))
        action = authoring.verification_action(lambda r: (self.root, self.asset, scope, digest(scope)), self.life.host)
        for mutation in (dict(before=dict(before, model_id='another')), dict(instance='elsewhere'),
                         dict(before=dict(before, document_id='alternate')), dict(asset_sha256=digest('changed'))):
            with self.assertRaises(ValueError):
                action(dict(request, **mutation))
        answer = action(request)
        self.assertEqual(answer.pop('binding_sha256'), digest(request))
        self.assertEqual(answer.pop('document_id'), scope['document_id'])
        return answer

    def test_dashboard_security_and_independent_release_are_distinct(self):
        self.prepare(security=False)
        self.held()
        self.review('security')
        before = self.verify()
        self.assertEqual(before['content_sha256'], digest(self.state))
        with self.assertRaises(ValueError):
            self.verify(release=True)
        for name in ('ui_ux', 'product_owner', 'qa'):
            self.review(name)
        after = self.approved(release=True)
        self.assertEqual(after, dict(before, qa_verified=True))
        self.assertFalse(before['qa_verified'])
        for name in candidate.flow.OFFLINE:
            self.assertIs(after[name], False)
        self.assertTrue({'origin', 'bindings', 'artifact_path', 'packages'}.isdisjoint(after))

    def test_app_requires_frozen_consumer_and_personal_document(self):
        self.prepare('app')
        self.assertEqual(self.approved(create=True)['destination'], 'app')
        self.held(document_id='another')
        self.held(model_id='alternate')
        self.held(destination='dashboard')
        self.held(app_spec_path=None)

    def test_evidence_must_match_asset_and_consent(self):
        self.prepare()
        self.held(destination='app')
        self.held(source_revision='draft-2')
        self.held(artifacts=[])
        self.held(packages=[dict(name='fixture', version='1.0', source='https://sample.example', sha256=digest('sample'))])
        with self.assertRaises(ValueError):
            candidate.verify(self.root, self.asset, dict(self.scope, origin='https://other.example'), digest(self.scope))
        self.life.host.grants.clear()
        self.held()

    def test_saved_queries_and_placement_coverage_are_exact(self):
        self.prepare()
        self.held(bindings={})
        bindings = deepcopy(self.scope['bindings'])
        bindings[self.pid]['queries']['main']['tile_sha256'] = digest('other')
        self.held(bindings=bindings)
        self.held(bindings=dict(self.scope['bindings'], extra=bindings[self.pid]))
        (self.root / self.scope['artifact_path']).write_bytes(b'{}')
        self.held()
