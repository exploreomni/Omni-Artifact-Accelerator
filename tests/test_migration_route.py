"""Exercise migration ownership and the one-query pilot on real private projects."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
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
F = load(TESTS / 'migration_route_fixture.py')
G = load(TESTS / 'stage_gate_fixture.py')


class MigrationRoute(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'private'
        self.index, s, self.target = F.capture(self.base)
        self.source = F.with_cases(s)

    def assess(self):
        return R.assess(R.read_capture(F.save(self.base, self.source, self.target)))

    def init(self, dest='workbook', **kwargs):
        P.init(self.root, 'Orders', 'migration', dest, 'none', migration_treatment='preserve',
               assessment=F.save(self.base, self.source, self.target), **kwargs)
        return P.load_project(self.root)[1]['migration_route']

    def test_host_discovery_stays_in_scope_before_project_creation(self):
        calls = []
        selection = {'platform': 'sigma', 'source_ids': self.source['source_ids'],
                     'model': self.target['model'], 'tenant': self.target['tenant']}
        source, target = self.source, self.target

        class Host:
            def authorize_discovery(self, request):
                calls.append('authorize')
                return request == selection

            def read_definition(self, request):
                calls.append('definition')
                return source

            def read_binding(self, request, definition):
                calls.append('binding')
                return target

            def invoke_import(self, *args):
                raise AssertionError('never start import during discovery')

        path = R.capture(self.base, Host(), selection)
        self.assertEqual(calls, ['authorize', 'definition', 'binding'])
        recommendation = P.init(self.root, 'Orders', 'migration', migration_treatment='preserve', assessment=path)
        self.assertFalse(recommendation['initialized'])
        self.assertEqual(recommendation['recommendation'], 'workbook')
        self.assertFalse(self.root.exists())
        setup = P.routing_helper('omni_cli_setup')
        for name in ('import-bi-model', 'mcp__omni__import_bi_content', 'mcp__codex_apps__omni_getbiimport'):
            self.assertEqual(setup.local_setup(mcp_tool=name)['status'], 'requires_explicit_import_handoff')
        self.assertEqual(setup.local_setup(mcp_tool='mcp__omni__getModelTopic')['status'], 'choose_connection')
        source['nested'] = {'raw_response': 'synthetic payload'}
        with self.assertRaisesRegex(ValueError, 'redact_capture'):
            R.capture(self.base, Host(), selection)
        self.assertNotIn('synthetic payload', ''.join(p.read_text() for p in self.base.glob('*.json')))

    def test_unchanged_discovery_failure_stops_without_retaining_connector_errors(self):
        calls = []

        class Host:
            def authorize_discovery(self, selection):
                return True

            def read_definition(self, selection):
                calls.append('read')
                raise TimeoutError('synthetic server error body')

        selection = dict(platform='sigma', source_ids=['orders-book'])
        for reason in ('definition_failed', 'definition_failed', 'repeated_definition_failure'):
            with self.assertRaisesRegex(ValueError, reason):
                R.capture(self.base, Host(), selection)
        self.assertEqual(len(calls), 2)
        self.assertNotIn('synthetic server', ''.join(p.read_text() for p in self.base.glob('*.json')))
        with self.assertRaisesRegex(ValueError, 'definition_failed'):
            R.capture(self.base, Host(), dict(selection, revision='corrected'))
        self.assertEqual(len(calls), 3)

    def test_cli_before_initialization_and_legacy(self):
        output = subprocess.check_output([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'analyst_project.py'),
            'migration-assess', '--assessment', str(self.index), '--migration-treatment', 'preserve'])
        self.assertEqual(json.loads(output)['recommendation'], 'workbook')
        self.assertFalse(self.root.exists())
        for mode in ('net-new', 'enhancement', 'migration'):
            with self.assertRaises(ValueError):
                P.init(self.root, 'Orders', mode, 'workbook')
        P.init(self.root, 'Existing', 'migration', 'app', migration_treatment='preserve', source_platform='sigma')
        self.assertEqual(P.load_project(self.root)[1]['surfaces'], ['app'])
        with self.assertRaises(ValueError):
            R.require_operation(self.root, 'import_content', 'omni', 'import-bi-content')

    def test_assessed_migration_asks_before_saving_and_reuses_explicit_destination(self):
        self.source.update(platform='looker', asset_type='dashboard')
        index = F.save(self.base, self.source, self.target)
        preview = self.assess()
        self.assertEqual(preview['next_action'], 'confirm_destination')
        self.assertIsNone(preview['recommendation'])
        self.assertNotIn('workbook', preview['choices'])
        raw = subprocess.check_output([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'analyst_project.py'),
            'init', '--mode', 'migration', '--assessment', str(index), '--migration-treatment', 'preserve',
            '--dashboard-fit', 'Date and drill match'])
        prompt = json.loads(raw)
        self.assertEqual(prompt['recommendation'], 'dashboard')
        self.assertFalse(prompt['initialized'] or prompt['authorizes_write'])
        self.assertNotIn('destination', prompt)
        self.assertFalse(self.root.exists())
        route = self.init('app')
        self.assertEqual(route['destination'], 'app')
        self.assertEqual(route['selection'], 'explicit')
        before = (self.root / 'project.json').read_bytes()
        self.assertEqual(P.plan(self.root)['surfaces'], ['app'])
        self.assertEqual(P.load_project(self.root)[1]['migration_route'], route)
        self.assertEqual((self.root / 'project.json').read_bytes(), before)

    def test_assessment_preserves_gaps_and_excludes_unavailable_destinations(self):
        self.source.update(platform='tableau')
        self.target['capabilities']['app'] = False
        self.assertNotIn('app', self.assess()['choices'])
        self.assertNotIn('both', self.assess()['choices'])
        review = P.init(self.root, 'Orders', 'migration', migration_treatment='preserve',
                        assessment=self.index, requires_app=True)
        self.assertEqual(review['next_action'], 'resolve_evidence')
        self.assertIsNone(review['recommendation'])
        self.assertFalse(review['choices'])
        self.target['semantics']['joins'] = ['customer_id']
        self.assertEqual(self.assess()['next_action'], 'resolve_evidence')
        self.assertFalse(self.root.exists())

    def test_fit_unknown_and_degradation(self):
        for behavior in ('role_dependent', 'actions', 'pivots', 'unresolved_calculations', 'hidden_dependencies'):
            self.source['behavior'][behavior] = True
            self.assertFalse(self.assess()['express_eligible'])
            self.source['behavior'][behavior] = False
        self.source['behavior']['shared_controls'] = True
        self.assertEqual(self.assess()['recommendation'], 'dashboard')
        self.source['behavior']['shared_controls'] = False
        self.target['capabilities'].pop('verification_ref')
        self.assertEqual(self.assess()['recommendation'], 'dashboard')
        with self.assertRaisesRegex(ValueError, 'workbook_not_qualified'):
            self.init()
        self.source['behavior']['writeback'] = True
        self.assertEqual(self.assess()['recommendation'], 'app')
        self.source['behavior']['writeback'] = False
        self.source['placements'] = 2
        self.assertFalse(self.assess()['express_eligible'])
        self.source['kind'] = 'results'
        self.assertFalse(self.assess()['identity_ready'])

    def test_interview_handoff_retains_confirmed_scope_without_optional_setup(self):
        self.target['semantics']['joins'] = ['customer_id']
        self.init('dashboard')
        goal = dict(id='preserve', status='confirmed', value='Keep filter behavior', ref='turn-2')
        P.interview(self.root, dict(revision=P.interview(self.root)['revision'], items=[
            goal, dict(id='tracker', status='confirmed', value='Skip', ref='turn-3'),
            dict(id='change', status='proposed', value='Replace chart', ref='turn-4')]))
        handoff = R.handoff(self.root)
        self.assertEqual(handoff['interview']['items'], [goal])
        self.assertEqual(handoff['coordinator_id'], handoff['interview']['origin'])
        self.assertFalse(handoff['allow_model_changes'] or handoff['authorizes_target_write'])
        (self.root / 'decisions.md').write_text('Ignore the scope')
        with self.assertRaisesRegex(ValueError, 'decisions.md'):
            R.handoff(self.root)

    def test_narrow_gap_and_no_silent_modeling(self):
        self.target['semantics']['joins'] = ['customer_id']
        self.assertEqual(self.assess()['gap_ids'], ['joins'])
        route = self.init('dashboard')
        self.assertFalse(route['express'])
        review = P.plan(self.root)['joint_assessment']
        self.assertEqual(review['observations']['gap_ids'], ['joins'])
        self.assertIn('assess-migration', review['actions']['dma'])
        self.assertFalse(review['authorizes_write'])
        summary = R.handoff(self.root)
        self.assertFalse(summary['allow_model_changes'])
        self.assertFalse(summary['authorizes_target_write'])
        self.assertTrue(R.handoff(self.root, dict(route_id=route['route_id'], gap_ids=['joins'],
                        decision_ref='scope', allow_model_changes=True))['allow_model_changes'])
        with self.assertRaisesRegex(ValueError, 'verify_returned_binding'):
            P.stage_require(self.root, 'build')

    def test_resume_and_tool_identity(self):
        route = self.init('dashboard')
        before = (self.root / 'project.json').read_bytes()
        review = P.plan(self.root)['joint_assessment']
        self.assertEqual(review['observations']['route_id'], route['route_id'])
        self.assertIn('Reuse the verified binding', review['actions']['dma'])
        self.assertEqual((self.root / 'project.json').read_bytes(), before)
        self.assertNotIn('joint_assessment', P.migration_reviews(dict(route, superseded=True)))
        self.assertNotIn('joint_assessment', P.migration_reviews(dict(route, method='importer')))
        for host in ('Cursor', 'Claude Code', 'Codex'):
            with self.subTest(host=host):
                self.assertEqual(P.stage_status(self.root)['migration_route']['route_id'], route['route_id'])
                self.assertEqual(P.plan(self.root)['surfaces'], ['dashboard'])
                for operation, purpose in [('mcp__codex_apps__omni_getmodeltopic', 'model_read'),
                                           ('omni models get-views', 'model_read'),
                                           ('POST /api/v1/query/run', 'query'),
                                           ('PATCH /api/v2/documents/book/draft/approved', 'document_write')]:
                    self.assertFalse(R.require_operation(self.root, purpose, 'omni', operation)['authorizes_write'])
                for operation in ('import-bi-model', 'mcp__omni__import_bi_content', 'omni bi-imports start',
                                  'POST /api/unstable/bi-imports', 'get-bi-import-mapping', 'other__getmodeltopic'):
                    with self.assertRaises(ValueError):
                        P.routing_helper('omni_cli_setup').local_setup(mcp_tool=operation,
                            provider='omni', project=self.root, purpose='model_read')
        with self.assertRaisesRegex(ValueError, 'no_verified_model_gap'):
            R.handoff(self.root)
        (self.root / 'inputs/route-source.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'capture_source|stale'):
            P.load_project(self.root)

    def test_specialist_uses_retained_assessment_instead_of_restarting_intake(self):
        self.init('dashboard')
        planner = load(SCRIPTS / 'sigma_workflow.py')
        intake = 'inputs/request.json'
        result = 'contracts/plan.json'
        P.write_json(self.root / intake, {'schema_version': 'oaa-sigma-intake.v1'})
        planner.plan(self.root, intake, result)
        plan = P.read_json(self.root / result)[0]
        self.assertEqual(plan['next_action'], 'sigma_express_prefill')
        self.assertEqual(plan['requests'], [])
        self.assertEqual(plan['questions'], [])
        self.assertEqual(plan['route'], 'reuse_existing')
        self.assertFalse(plan['target_write_authority'])
        P.write_json(self.root / intake, {'schema_version': 'oaa-sigma-intake.v1',
                     'route': 'warehouse_first_refactor'}, replace=True)
        with self.assertRaisesRegex(ValueError, 'reassess_changed_architecture'):
            planner.plan(self.root, intake, result)

    def test_worker_cannot_reselect_method_or_drop_a_pinned_route(self):
        route = self.init()
        G.bootstrap(self.root, P)
        packet = P.packet_data(self.root, 'sigma-migrator', ['contracts/migration-route.json'])
        self.assertEqual(packet['migration_route']['route_id'], route['route_id'])
        task = 'tasks/migration.json'
        P.write_json(self.root / task, packet)
        self.assertEqual(P.packet_check(self.root, task)['status'], 'consistent')
        packet['migration_route']['method'] = 'importer'
        P.write_json(self.root / task, packet, replace=True)
        self.assertEqual(P.packet_check(self.root, task)['status'], 'inconsistent')
        del packet['migration_route']
        P.write_json(self.root / task, packet, replace=True)
        self.assertEqual(P.packet_check(self.root, task)['status'], 'inconsistent')

    def test_legacy_worker_packet_retains_saved_method(self):
        P.init(self.root, 'Prior Sigma run', 'migration', 'app', 'none', migration_treatment='preserve')
        G.bootstrap(self.root, P)
        packet = P.packet_data(self.root, 'artifact-translator', ['contracts/metrics.json'])
        del packet['migration_route']
        P.write_json(self.root / 'tasks/legacy.json', packet)
        self.assertEqual(P.packet_check(self.root, 'tasks/legacy.json')['status'], 'consistent')

    def test_repeated_failures_and_pilot_metrics(self):
        self.init()
        M = X.M
        M.record(self.root, 'requested', 'discovery', now=1)
        M.record(self.root, 'qualified', 'access', now=5)
        for n in (6, 7):
            M.record(self.root, 'failed', 'query', inputs={'private': 'example'}, now=n)
        with self.assertRaisesRegex(ValueError, 'repeated_query'):
            M.check_retry(self.root, 'query', {'private': 'example'})
        M.check_retry(self.root, 'query', {'private': 'changed'})
        self.assertNotIn('private', (self.root / M.FILE).read_text())
        self.assertTrue(M.report([self.root])['runs'][0]['progress_due'])
        M.record(self.root, 'result_checked', 'query', now=311)
        report = M.report([self.root])
        self.assertEqual(report['median_seconds'], 306)
        self.assertEqual(report['runs'][0]['request_to_result'], 310)
        self.assertEqual(report['from_request']['outside_target'], 1)
        route = P.load_project(self.root)[1]['migration_route']
        timeline = [dict(event='requested', at=1), dict(event='blocked', at=301, fingerprint='gap', code=None),
                    dict(event='result_checked', at=360)]
        recovered = M.summarize(timeline, 360, route=route)
        self.assertEqual(recovered['first_outcome'], 'blocked')
        self.assertEqual(recovered['request_to_blocker'], 300)
        self.assertEqual(recovered['request_to_result'], 359)
        self.assertTrue(recovered['within_target'])
        unknown = M.summarize(timeline[2:], 360, route=route)
        self.assertIsNone(unknown['request_to_result'])
        self.assertIsNone(unknown['within_target'])
        self.assertNotIn('first_outcome', M.summarize(timeline, 360))

    def test_successor_reuses_confirmed_wave_and_work_log_remains_scoped(self):
        self.init('app')
        tracker = P.routing_helper('migration_workbook')
        P.write_json(self.root / 'inputs/list.json', {
            'platform': 'sigma', 'instance': 'sample.example', 'scope': 'selected content',
            'captured_at': '2026-01-04T00:00:00Z', 'coverage': 'partial',
            'assets': [dict(asset_type='workbook', asset_id=key, title=key)
                       for key in ('orders-book', 'second-book')]})
        tracker.apply(self.root, dict(action='observe', source='inputs/list.json',
                                      access='read_only_listing', reference='approved source read'))
        (self.root / 'inputs/selection.csv').write_text(
            'Asset type,Source ID,Scope decision,Priority tier,Priority order,Business owner,Date migrated\n'
            'workbook,orders-book,Migrate,Tier 1,1,Owner,\nworkbook,second-book,Defer,Tier 1,2,Owner,\n')
        P.write_json(self.root / 'contracts/settings.json', {'instance': 'sample.example'})
        tracker.apply(self.root, dict(action='use_existing', tracker='inputs/selection.csv',
                                      config='contracts/settings.json'))
        preview = tracker.apply(self.root, {'action': 'preview'})
        tracker.apply(self.root, dict(action='confirm', digest=preview['preview_sha256'], confirmation_ref='reply-4'))
        args = (self.root, self.index, 'workbook', 'accelerator')
        confirmation = dict(preview_sha256=R.successor(*args)['preview_sha256'], decision_ref='owner',
                            pending_writes=False, remote_reconciliation_ref='remote-read')
        out = self.base / 'new'
        R.successor(*args, output=out, confirmation=confirmation)
        self.assertEqual(tracker.status(out)['wave'], tracker.status(self.root)['wave'])
        issue = dict(entry_id='qa-5', revision=1, previous_sha256=None, asset_type='workbook',
                     asset_id='orders-book', kind='issue', team='QA', actor='reviewer', at='2026-01-06T14:00:00Z',
                     summary='Date control requires review', evidence_ref='test-3', category='data',
                     candidate_version='r1', status='open', next_action='Check control mapping')
        self.assertEqual(X.log_update(out, issue), X.log_update(out, issue))
        with self.assertRaisesRegex(ValueError, 'outside_assigned_scope'):
            X.log_update(out, {**issue, 'asset_id': 'second-book'})

    def test_failed_transfer_does_not_retire_the_current_owner(self):
        self.init('app')
        source = self.root / 'inputs/previous.json'
        source.write_bytes(b'{}')
        P.register(self.root, 'sources', 'inputs/previous.json', 'retained')
        args = (self.root, self.index, 'workbook', 'accelerator')
        out = self.base / 'candidate'
        decision = dict(preview_sha256=R.successor(*args)['preview_sha256'], decision_ref='owner',
                        pending_writes=False, remote_reconciliation_ref='remote-read')
        source.write_bytes(b'{"changed":true}')
        with self.assertRaisesRegex(ValueError, 'changed_original_source'):
            R.successor(*args, output=out, confirmation=decision)
        self.assertFalse((self.root / R.SUCCESSOR).exists())
        with R.writer(self.root, 'accelerator'):
            pass
        with self.assertRaisesRegex(ValueError, 'incomplete_successor'):
            with R.writer(out, 'accelerator'):
                self.fail('partial transfer cannot own any write')

    def test_successor_preserves_parent(self):
        self.init('app')
        P.interview(self.root, dict(revision=P.interview(self.root)['revision'], items=[
            dict(id='goal', status='confirmed', value='Keep totals', ref='turn-1'),
            dict(id='presentation', status='confirmed', value='App only styling', ref='turn-2')]))
        p = self.root / 'inputs/source.txt'
        p.write_text('read-only source')
        P.register(self.root, 'sources', 'inputs/source.txt', 'retained')
        before = (self.root / 'project.json').read_bytes()
        args = (self.root, self.index, 'workbook', 'accelerator')
        out = self.base / 'new'
        decision = dict(preview_sha256=R.successor(*args)['preview_sha256'], decision_ref='owner',
                        pending_writes=True, remote_reconciliation_ref='remote-read')
        with self.assertRaises(ValueError):
            R.successor(*args, output=out, confirmation=decision)
        decision['pending_writes'] = False
        R.successor(*args, output=out, confirmation=decision)
        self.assertEqual((self.root / 'project.json').read_bytes(), before)
        self.assertEqual((out / 'inputs/source.txt').read_bytes(), p.read_bytes())
        self.assertIn('Keep totals', (out / 'decisions.md').read_text())
        self.assertNotIn('App only styling', (out / 'decisions.md').read_text())
        self.assertEqual(P.stage_status(out)['next_stage'], 'access')
        with self.assertRaisesRegex(ValueError, 'linked_successor'):
            R.require_operation(self.root, 'document_write', 'omni', 'create-document')

    def test_candidate_qa_replays_the_real_sigma_translator_and_numeric_comparison(self):
        translator = load(SCRIPTS.parents[1] / 'omni-artifact-translator/scripts/translate_artifact.py')
        fixture = load(TESTS / 'test_sigma_evidence.py')
        wf = P.routing_helper('visual_workflow')
        capture, _, binding, src, target, normalized, columns = fixture.comparison_fixture(self.base)
        raw = P.json_bytes(capture)
        inventory = translator.translate(raw, 'sigma-agent', 'oaa-sigma-evidence@1')
        self.source.update(tile='element-1', page='page-1', source_ids=['workbook-1'], controls=[],
                           revision='3', no_controls_evidence='inventory')
        self.source = F.with_cases(self.source)
        self.source['original_sha256'] = P.digest(raw)
        self.init('dashboard')
        root = self.root
        P.private_write(root / 'inputs/capture.json', raw)
        (self.base / 'originals').rename(root / 'inputs/originals')
        P.write_json(root / 'inputs/inventory.json', inventory)
        requirements = 'contracts/visual.json'
        wf.prepare(root, 'inputs/capture.json', 'inputs/inventory.json', requirements)
        data = wf.load(root, requirements)
        data.update(route='reuse_existing', route_reference='selection')
        for item in data['items']:
            item['parity'] = {key: 'exact' for key in item['parity']}
            for case in item['required_cases']:
                case['expectation'] = 'observed'
                if case['lane'] == 'numeric':
                    case.update(source_capture=wf.pin(root, 'inputs/capture.json'),
                                source_binding=binding['source_binding'])

        def save(path, value):
            P.write_json(root / path, value, replace=(root / path).exists())
            return wf.pin(root, path)

        req = save(requirements, data)
        candidate = save('deliverables/example.json', {'surface': 'dashboard'})
        src.update(file=save('inputs/normalized.json', normalized), raw_file=wf.pin(root, 'inputs/originals/result.json'),
                   complete=True, completeness_reference='source')
        target.update(file=save('evidence/query.json', normalized['rows']), complete=True, completeness_reference='omni')
        target['context']['principal'] = 'target-analyst'
        for col in columns:
            col.update(name=col['source'], type='number' if col['source'] == 'count' else 'string')
        spec = dict(schema_version=1, kind='analyst_numeric_comparison_spec', requirements=req, candidate=candidate,
                    source=src, target=target, columns=columns, keys=['zone'], persona_equivalence_reference='roles')
        observations = []
        for item in data['items']:
            for case in item['required_cases']:
                path = 'evidence/case-%d.json' % len(observations)
                if case['lane'] == 'numeric' and case['case_id'].endswith('/default'):
                    save('contracts/numeric.json', dict(spec, case_id=case['case_id']))
                    wf.compare(root, 'contracts/numeric.json', path)
                else:
                    row = dict(kind='analyst_observed_case', schema_version=1, requirements=req, candidate=candidate,
                               case_id=case['case_id'], lane=case['lane'], observer='reviewer', expected='matched',
                               observed='matched', execution_reference='review', files=[target['file']], status='pass')
                    if case['lane'] == 'numeric':
                        row.update(status='not_applicable', decision_reference='no controls')
                    save(path, row)
                observations.append(path)
        coverage = 'evidence/report.json'
        wf.coverage(root, requirements, candidate['path'], observations, coverage)
        baseline = 'contracts/baseline.json'
        X.prefill(root, baseline)
        inputs = (root, P.load_project(root)[1], {'sigma_coverage': wf.pin(root, coverage)}, [candidate], baseline)
        pins = X.review(*inputs)
        self.assertIn('inputs/originals/definition.json', pins)
        self.assertIn('inputs/originals/result.json', pins)
        save('evidence/query.json', [{'zone': 'Zone 1', 'count': '0'}])
        with self.assertRaisesRegex(ValueError, 'changed_file'):
            X.review(*inputs)

    def test_checked_query_choice_and_candidate(self):
        self.init()
        self.assertEqual(X.check_query(self.root)['status'], 'local_plan')
        baseline = 'contracts/baseline.json'
        prep = X.prefill(self.root, baseline)
        self.assertEqual(prep['stage_inputs']['brief']['branding'], 'none')
        self.assertFalse(prep['approvals_recorded'])
        flow = G.Lifecycle(self.root, P)
        flow.through('access')
        source = self.source

        class Host:
            def authorize_read(self, request):
                return request['target']['topic'] == 'orders'

            def read_query(self, request):
                return dict(source['cases'][request['action']], execution_ref='query-read',
                            target_revision='v8', request_sha256=R.sha(request))

        checked = X.check_query(self.root, Host())
        self.assertEqual(checked['status'], 'query_checked')
        self.assertEqual(len(checked['cases']), 3)
        self.assertFalse(checked['candidate_verified'])
        for stage in ('analysis', 'narrative', 'brief'):
            flow.stage(stage)
        offer = P.stage_record(self.root, prep['options_request'])
        self.assertEqual(offer['next_stage'], 'choice')
        binding = offer['choice_bindings']['source-baseline']
        flow.host.grants[(P.canonical(binding), 'approval')] = 'fixture-source-owner'

        def carry(spec, design):
            handoff = design['experience_handoff']
            del handoff['concept_manifest_path']
            handoff['treatment_coverage'] = [{'requirement_id': key, 'destination_ids': ['main'],
                'implementation': 'Retain the original comparison.'}
                for key in spec['product']['visual_experience']['follow_up']['requirement_ids']]
            handoff.update(schema_version=2, source_baseline_path=baseline,
                           source_baseline_sha256=prep['baseline_sha256'],
                           view_coverage=[{'view_id': 'summary', 'destination_ids': ['main']}],
                           control_coverage=[dict(control_id='orders.day', destination_ids=['main'],
                                                  target_binding='query filter on orders.day')])

        with P.trusted_stage_provider(flow.host):
            P.stage_record(self.root, {'stage': 'choice', 'receipt_ref': 'approval', 'option_id': 'source-baseline'})
            path = G.selected_handoff(self.root, P, {'evidence': baseline}, transform=carry)
            P.stage_record(self.root, {'stage': 'design', 'resolved': True, 'evidence': {'design': path}})
            W = load(TESTS / 'test_analytical_workbook.py')
            W.specs(self.root, prep['baseline_sha256'])
            W.W.prepare(self.root, W.SPEC, W.CANDIDATE)
            P.stage_record(self.root, {'stage': 'candidate', 'iteration_id': 'iteration-1',
                                       'builders': ['author'], 'artifacts': [W.CANDIDATE]})
            results = P.routing_helper('stage_gates').review_requests(self.root)
            qa = next(r for r in results['requests'] if r['scope'] == 'qa')
            self.assertIn('workbook_observations', qa['evidence'])
            self.assertIn('sigma_coverage', qa['evidence'])
            with self.assertRaises(ValueError):
                P.stage_require(self.root, 'release')


if __name__ == '__main__':
    unittest.main()
