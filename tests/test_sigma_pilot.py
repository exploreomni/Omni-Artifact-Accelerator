"""Rehearse a Sigma pilot against independent synthetic observations, offline."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills/omni-artifact-accelerator/scripts'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


P = load(SCRIPTS / 'analyst_project.py')
R = P.routing_helper('migration_route')
X = P.routing_helper('sigma_express')
M = P.routing_helper('migration_fidelity')
F = load(TESTS / 'migration_route_fixture.py')
G = load(TESTS / 'stage_gate_fixture.py')


class Pilot(unittest.TestCase):
    baseline = 'contracts/source-baseline.json'
    observations = 'evidence/comparison.json'
    candidate = 'c' * 64

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = self.folder / 'pilot'
        _, self.source, self.target = F.capture(self.folder)

    def save(self, path, obj):
        (self.root / path).write_text(json.dumps(obj), encoding='utf-8')

    def prepare(self, *, filters=True, express=False):
        if not filters:
            self.source.update(controls=[], no_controls_evidence='observed-empty')
        if not express:
            self.source.update(tabs=2, placements=2, visible_tiles=2, queries=2)
        self.source = F.with_cases(self.source)
        for case in self.source['cases'].values():
            case['totals'] = {'sales': 17 if case['rows'] else 0}
        P.init(self.root, 'Orders', 'migration', 'workbook' if express else 'dashboard', 'none',
               migration_treatment='preserve', assessment=F.save(self.folder, self.source, self.target))
        spec = X.baseline(self.source, pilot=True)
        if not express:
            spec['views'].append(dict(id='details', title='Details', layout='Table', components=['other'],
                                      controls=[], evidence=[X.SOURCE]))
            for control in spec['controls']:
                control['exempt'] = ['other']
            for case in spec['cases']:
                case['outputs']['other'] = dict(rows_sha256=R.sha([3]), count=1, totals={})
        self.spec = spec
        self.save(self.baseline, spec)
        digest = M.baseline(self.root, self.baseline)['baseline_sha256']
        self.save('evidence/result.json', {'test': 'Synthetic independent target capture'})
        ref = ['evidence/result.json']
        self.observed = dict(schema_version=1, baseline_sha256=digest, candidate_sha256=self.candidate,
            views=[dict(id=v['id'], target_locator='tab-' + v['id'], components=list(v['components']),
                        evidence=ref) for v in spec['views']],
            controls=[dict(id=c['id'], target_locator='filter', source_views=['summary'],
                           affected=list(c['affected']), evidence=ref) for c in spec['controls']],
            cases=[dict(id=c['id'], persona=c['persona'], state=deepcopy(c['state']), context=deepcopy(c['context']),
                        outputs=deepcopy(c['outputs']), evidence=ref) for c in spec['cases']])

    def compare(self, status):
        self.save(self.observations, self.observed)
        result = M.parity(self.root, self.baseline, self.observations, self.candidate)
        self.assertEqual(result['status'], 'matched' if status == 'passed' else 'partial', result['findings'])
        review = result['pilot_review']
        self.assertEqual(review['status'], status, review)
        self.assertFalse(review['native_verified'] or result['acceptance_authority'] or review['authorizes_write'])
        return review

    def test_delivery_plan_never_changes_the_generated_source(self):
        self.prepare()
        P.interview(self.root, dict(revision=P.interview(self.root)['revision'], items=[
            dict(id='dashboard_delivery', status='confirmed', value='png', ref='turn-format')]))
        project = P.load_project(self.root)[1]
        base = X.baseline(self.source, pilot=True)
        original = base['views'][0]
        base['dashboard_exports'] = {original['id']: dict(document_id='summary', page='main',
            placements={'plot': original['components'][0]}, cases=['default'])}
        self.save(self.baseline, base)
        self.assertIn('dashboard_exports', M.baseline(self.root, self.baseline))
        self.assertTrue(X.matches_source(self.root, project, base, self.source, pilot=True))
        base['cases'][0]['outputs'] = {}
        self.assertFalse(X.matches_source(self.root, project, base, self.source, pilot=True))

    def test_two_tabs_all_states_and_optional_batch(self):
        self.prepare()
        self.assertEqual(self.compare('passed')['counts'], dict(passed=6, different=0, unverified=0))
        plan = P.plan(self.root)
        self.assertEqual(plan['pilot_review']['actions'], ['default', 'changed-orders.day', 'reset-orders.day'])
        self.assertEqual(plan['tracker']['status'], 'pilot_only')
        self.assertTrue(P.plan(self.root, plan_batch=True)['tracker']['offer_batch'])
        self.assertFalse((self.root / 'contracts/migration-workbook.json').exists())
        for event, step, when in [('requested', 'discovery', 1), ('blocked', 'access', 35),
                                  ('qualified', 'access', 300), ('result_checked', 'query', 450)]:
            X.M.record(self.root, event, step, now=when)
        progress = X.M.report([self.root])
        self.assertEqual(progress['from_request']['blocked_first'], 1)
        self.assertEqual(progress['from_request']['checked_after_blocker'], 1)
        self.assertEqual(progress['runs'][0]['request_to_blocker'], 34)
        self.assertIsNone(progress['median_seconds'])  # Only single-query pilots feed this measure.

    def test_missing_tab_and_skipped_reset_cannot_pass(self):
        self.prepare()
        self.observed['views'].pop()
        self.observed['cases'].pop()
        review = self.compare('unverified')
        self.assertEqual(review['counts']['unverified'], 4)
        self.assertNotIn('regional', json.dumps(review))

    def test_filter_applied_to_wrong_page_even_with_matching_numbers(self):
        self.prepare()
        c = self.observed['controls'][0]
        c['affected'].append('other')
        self.assertEqual(self.compare('different')['counts']['different'], 6)
        c.update(affected=['sales'], source_views=['details'])
        self.compare('different')
        c['source_views'] = ['summary', 'unknown']
        self.compare('different')
        c.pop('source_views')
        self.compare('unverified')

    def test_unaffected_result_changed_and_failed_reset(self):
        self.prepare()
        cases = self.observed['cases']
        cases[1]['outputs']['other']['rows_sha256'] = R.sha([8])
        cases[2]['outputs']['sales'] = deepcopy(cases[1]['outputs']['sales'])
        result = self.compare('different')
        self.assertEqual(result['counts']['different'], 2)
        for name in ('unaffected_result', 'reset'):
            self.assertTrue(any(name in c['reasons'] for c in result['checks']))

    def test_repeated_total_and_skipped_total(self):
        self.prepare()
        for c in self.observed['cases']:
            c['outputs']['sales']['totals']['sales'] = 17
        result = self.compare('different')
        self.assertEqual(result['counts']['different'], 1)
        self.assertIn('totals', result['checks'][2]['reasons'])
        self.observed['cases'][1]['outputs']['sales'].pop('totals')
        self.compare('unverified')

    def test_state_or_population_changed(self):
        self.prepare()
        row = self.observed['cases'][1]
        row['state']['orders.day'] = []
        self.compare('different')
        row['state'] = self.spec['cases'][1]['state']
        row['context']['population'] = 'another region'
        self.compare('unverified')

    def test_missing_source_reset_and_inventory_drift(self):
        self.prepare()
        self.spec['cases'].pop()
        self.observed['cases'].pop()
        self.spec['controls'][0]['exempt'] = []
        self.save(self.baseline, self.spec)
        self.observed['baseline_sha256'] = M.baseline(self.root, self.baseline)['baseline_sha256']
        review = self.compare('unverified')
        for name in ('missing_source_case', 'source_filter_scope'):
            self.assertTrue(any(name in c['reasons'] for c in review['checks']))

    def test_stale_or_reused_evidence(self):
        self.prepare()
        self.observed['candidate_sha256'] = 'd' * 64
        with self.assertRaisesRegex(ValueError, 'stale_candidate'):
            self.compare('passed')
        self.observed['candidate_sha256'] = self.candidate
        self.observed['views'][0]['evidence'] = [X.SOURCE]
        with self.assertRaisesRegex(ValueError, 'independent_target_evidence'):
            self.compare('passed')

    def test_express_keeps_total_and_historical_baselines(self):
        self.prepare(express=True)
        self.assertEqual(self.compare('passed')['counts']['passed'], 3)
        original = X.baseline(self.source)
        self.assertNotIn('totals', original['cases'][0]['outputs']['sales'])
        _, project = P.load_project(self.root)
        records = R.read_capture(F.save(self.folder, self.source, self.target))
        old = R.decision(records, 'preserve', 'accelerator', 'workbook', 'sigma', 'workbook', False, _pilot=False)
        project['migration_route'] = old
        self.save('project.json', project)
        self.save('contracts/migration-route.json', {'project': project['id'], 'route': old})
        self.assertNotIn('pilot_review', P.plan(self.root))
        self.save(self.baseline, original)
        self.observed['baseline_sha256'] = M.baseline(self.root, self.baseline)['baseline_sha256']
        self.observed.pop('views')
        self.observed['controls'][0].pop('affected')
        for case in self.observed['cases']:
            case['outputs']['sales'].pop('totals')
        self.save(self.observations, self.observed)
        result = M.parity(self.root, self.baseline, self.observations, self.candidate)
        self.assertEqual(result['status'], 'matched')
        self.assertNotIn('pilot_review', result)

    def test_frozen_candidate_gate_and_resume_without_filters(self):
        self.prepare(filters=False)
        flow = G.Lifecycle(self.root, P)
        flow.through('brief')
        offer = P.stage_record(self.root, dict(stage='options', migration_treatment='preserve',
                                               evidence={'source_baseline': self.baseline}))
        binding = offer['choice_bindings']['source-baseline']
        flow.host.grants[P.canonical(binding), 'receipt'] = 'fixture-source-owner'

        def carry(spec, design):
            handoff = design['experience_handoff']
            del handoff['concept_manifest_path']
            handoff['treatment_coverage'] = [dict(requirement_id=key, destination_ids=['main'],
                implementation='Preserve the original comparison in the main view.')
                for key in spec['product']['visual_experience']['follow_up']['requirement_ids']]
            handoff.update(schema_version=2, source_baseline_path=self.baseline,
                           source_baseline_sha256=self.observed['baseline_sha256'],
                           view_coverage=[dict(view_id=tab, destination_ids=['main'])
                                          for tab in ('summary', 'details')], control_coverage=[])

        with P.trusted_stage_provider(flow.host):
            P.stage_record(self.root, dict(stage='choice', receipt_ref='receipt', option_id='source-baseline'))
            path = G.selected_handoff(self.root, P, {'evidence': self.baseline}, transform=carry)
            P.stage_record(self.root, dict(stage='design', resolved=True, evidence={'design': path}))
            frozen = P.stage_record(self.root, dict(stage='candidate', iteration_id='one', builders=['builder'],
                                                     artifacts=[flow.evidence('candidate')]))
            self.candidate = self.observed['candidate_sha256'] = frozen['candidate_sha256']
            req = dict(stage='review', scope='qa', reviewer='independent', outcome='resolved', basis='source',
                       iteration_sha256=frozen['candidate']['event_sha256'], candidate_sha256=self.candidate,
                       evidence=dict(review=flow.evidence('qa'), migration_observations=self.observations))
            tab = self.observed['views'].pop()
            self.compare('unverified')
            with self.assertRaisesRegex(ValueError, 'control_parity_unresolved'):
                P.stage_record(self.root, req)
            P.stage_record(self.root, dict(req, outcome='changes_requested'))
            plan = P.plan(self.root)
            self.assertEqual(plan['pilot_review']['first_issue']['tab'], 'details')
            self.assertFalse(plan['tracker']['offer_batch'])
            self.observations = 'evidence/complete.json'
            req['evidence']['migration_observations'] = self.observations
            self.observed['views'].append(tab)
            self.compare('passed')
            self.assertEqual(P.stage_record(self.root, req)['migration_parity'], 'matched')
            self.assertFalse(P.plan(self.root)['tracker']['offer_batch'])
            for scope in flow.S.REVIEW_SCOPES:
                if scope != 'qa':
                    P.stage_record(self.root, dict(req, scope=scope, reviewer=scope + '-reviewer',
                                                   evidence=dict(review=flow.evidence('review-' + scope))))
            plan = P.plan(self.root)
            self.assertEqual(plan['pilot_review']['counts']['passed'], 2)
            self.assertTrue(plan['tracker']['offer_batch'])
            self.assertFalse(plan['tracker']['starts_work'])
            tracker = P.routing_helper('migration_workbook')
            self.save('inputs/list.json', dict(platform='sigma', instance='dev.example', scope='selected',
                captured_at='2026-01-04T00:00:00Z', coverage='partial',
                assets=[dict(asset_type='workbook', asset_id='orders-book', title='Sales')]))
            tracker.apply(self.root, dict(action='observe', access='read_only_listing',
                                          source='inputs/list.json', reference='approved read'))
            resumed = P.plan(self.root)
            self.assertEqual(resumed['tracker']['status'], 'offered')
            self.assertEqual(resumed['pilot_review']['status'], 'passed')
            with self.assertRaisesRegex(ValueError, 'confirm_current_wave'):
                P.stage_require(self.root, 'release')
            tracker.apply(self.root, dict(action='continue'))
            self.assertEqual(P.plan(self.root)['tracker']['status'], 'continued')
            self.save('evidence/result.json', {'changed': True})
            self.assertEqual(P.stage_status(self.root)['migration_parity'], 'stale')
            plan = P.plan(self.root)
            self.assertFalse(plan['tracker']['offer_batch'])
            self.assertEqual(plan['pilot_review']['status'], 'unverified')


if __name__ == '__main__':
    unittest.main()
