"""Synthetic Sigma workbook preparation, review and approved-host replay. No network or CLI."""
import copy
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills/omni-artifact-accelerator/scripts'


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = module(SCRIPTS / 'analytical_workbook.py')
F = module(TESTS / 'migration_route_fixture.py')
CANDIDATE = 'deliverables/workbook.json'
SPEC = 'contracts/workbook-spec.json'
ROWS = {'default': [{'orders.day': '2026-01-12', 'orders.amount': 17}],
        'changed': [], 'reset': [{'orders.day': '2026-01-12', 'orders.amount': 17}]}


def specs(root, baseline, action='create'):
    p = W.P.load_project(root)[1]['migration_route']
    s = W._read(root, 'inputs/route-source.json')[0]
    t = W._read(root, 'inputs/route-target.json')[0]
    c = s['controls'][0] if s['controls'] else None

    def date_filter(state):
        return {'type': 'date', 'kind': 'BETWEEN', 'left_side': c[state][0], 'right_side': c[state][1]}

    query = {'fields': ['orders.day', 'orders.amount'], 'table': 'orders', 'limit': 100,
             'filters': {'orders.day': date_filter('default')} if c else {},
             'sorts': [{'column_name': 'orders.day', 'sort_descending': False}], 'userEditedSQL': '',
             'fill_fields': [], 'calculations': [], 'pivots': [], 'column_totals': {}, 'row_totals': {}}
    tab = dict(name='Orders', type='query', topicName='orders', isSql=False, query=query)
    binding = dict(source_ids=p['source_ids'], revision=p['revision'], target=p['target'],
                   principal='analyst', baseline_sha256=baseline, query_sha256=W._hash(query),
                   access_sha256=W._hash(dict(principal='analyst', access=t['semantics']['access'])),
                   lineage_sha256=W._hash(t['semantics']), columns=[
                       dict(field='orders.day', label='Day', format='yyyy-MM-dd', source_field='Day'),
                       dict(field='orders.amount', label='Amount', format='currency', source_field='Total')],
                   date_control=dict(source_control_id=c['id'], field='orders.day',
                                     changed_filter=date_filter('changed')) if c else None,
                   result_sha256={k: W._hash(v) for k, v in ROWS.items() if c or k == 'default'})
    doc = dict(identifier='orders', draft_id=None if action == 'create' else 'test-draft',
               name='Orders', folder_id=None, visibility='private')
    spec = dict(action=action, document=doc, key='7', tab=tab, binding='inputs/workbook-binding.json')
    if action == 'patch_draft':
        before = dict(target=p['target'], target_revision=p['target_revision'], principal='analyst', document=doc,
                      access_sha256=binding['access_sha256'], lineage_sha256=binding['lineage_sha256'],
                      workbook_model_id='wm1', revision='r1', draft_conflict=False, has_app=False, has_dashboard=False,
                      state=dict(name='Orders', modelId=p['target']['model'], description='Preserve this',
                                 queryPresentations={'data': {'9': {'name': 'Other', 'type': 'query'},
                                                              '2': {'name': 'Unrelated', 'type': 'blank'}},
                                                     'order': ['9', '2']}))
        spec['before'] = 'inputs/before.json'
        W.P.write_json(root / spec['before'], before)
    W.P.write_json(root / spec['binding'], binding)
    W.P.write_json(root / SPEC, spec)
    return spec


def observations(plan, sha, phase='candidate'):
    state = copy.deepcopy(plan.get('before', {}).get('state', dict(
        name=plan['document']['name'], modelId=plan['target']['model'], queryPresentations={'data': {}})))
    updates = plan['request']['queryPresentations']
    state['queryPresentations']['data'].update(copy.deepcopy(updates['data']))
    if 'order' in updates:
        state['queryPresentations']['order'] = updates['order'][:]
    image = dict(**W._context(plan), phase=phase, editable=True, has_app=False, has_dashboard=False,
                 revision='r2', workbook_model_id='wm1', state=state, columns=copy.deepcopy(plan['binding']['columns']))
    runs = []
    for name in plan['binding']['result_sha256']:
        query = copy.deepcopy(updates['data']['7']['query'])
        if name == 'changed':
            query['filters']['orders.day'] = plan['binding']['date_control']['changed_filter']
        runs.append(dict(scenario=name, query=query, rows=copy.deepcopy(ROWS[name]), key='7', complete=True,
                         context=copy.deepcopy(plan['contexts'][name]),
                         principal='analyst', revision='r2', workbook_model_id='wm1'))
    return dict(candidate_sha256=sha, phase=phase, image=image, runs=runs)


class Host:
    def __init__(self, root, plan, sha):
        self.root, self.plan = root, plan
        self.approved, self.available, self.conflict, self.timeout = True, True, False, False
        self.operations, self.runs = [], []
        self.before = plan.get('before', {**W._context(plan), 'identifier_available': True})
        self.observed = observations(plan, sha, 'published' if plan['action'] == 'create' else 'draft')

    def capabilities(self, binding):
        return dict(qualified=self.available, transport='mcp', target=binding['target'], principal='analyst',
                    operations=['authorize', 'inspect', self.plan['action'], 'readback', 'run_query', 'confirm_write'])

    def confirm_write(self, binding):
        return None if self.conflict else W._hash(binding)

    def authorize(self, binding):
        return dict(binding_sha256=W._hash(binding) if self.approved else 'x', authorized=True,
                    reference='mock-approval', approver='fixture-operator')

    def inspect(self, binding):
        return self.before

    def write(self, action, binding, body):
        assert W._read(self.root, W.INTENT)[0]['status'] == 'outcome_unknown'
        self.operations.append((action, binding, json.loads(body)))
        if self.conflict:
            return {'status': 409}
        if self.timeout:
            raise TimeoutError('mock hidden connector detail')
        return dict(status=201 if action == 'create' else 200, identifier='orders',
                    draftIdentifier=binding['document']['draft_id'])

    def create(self, binding, body):
        return self.write('create', binding, body)

    def patch_draft(self, binding, body):
        return self.write('patch_draft', binding, body)

    def readback(self, binding):
        return self.observed['image']

    def run_query(self, binding, revision, model, scenario, query):
        self.runs.append((scenario, query))
        result = next(r for r in self.observed['runs'] if r['scenario'] == scenario)
        assert revision == result['revision'] and model == result['workbook_model_id'] and query == result['query']
        return result


class Workbook(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.root = self.directory / 'project'
        _, self.source, self.target = F.capture(self.directory)
        self.init(F.save(self.directory, F.with_cases(self.source), self.target))
        self.gate = dict(required=True, migration_baseline={'baseline_sha256': '1' * 64})
        stages = patch.object(W.P, 'stage_require', return_value=self.gate)
        self.stage = stages.start()
        self.addCleanup(stages.stop)

    def init(self, assessment):
        W.P.init(self.root, 'orders', 'migration', 'workbook', migration_treatment='preserve', assessment=assessment)

    def build(self, action='create'):
        self.spec = specs(self.root, '1' * 64, action)
        self.receipt = W.prepare(self.root, SPEC, CANDIDATE)
        self.plan, self.sha = W._read(self.root, CANDIDATE)
        self.gate.update(candidate={'artifacts': [{'sha256': self.sha}]}, candidate_sha256='2' * 64)
        return Host(self.root, self.plan, self.sha)

    def test_create_serialized_without_dashboard_and_exact_saved_replay(self):
        host = self.build()
        self.assertEqual(self.receipt['status'], 'prepared_only')
        self.assertFalse(self.receipt['publication_authorized'])
        report = W.apply(self.root, CANDIDATE, host)
        self.assertEqual((report['status'], report['phase']), ('verified', 'published'))
        (op, binding, body), = host.operations
        self.assertEqual((op, binding['method'], binding['path']), ('create', 'POST', '/api/v2/documents'))
        self.assertTrue(binding['publishes_immediately'])
        self.assertIsNone(body['containers'])
        self.assertNotIn('app', body)
        self.assertNotIn('folderId', body)
        self.assertEqual([s for s, q in host.runs], ['default', 'changed', 'reset'])
        self.assertEqual(host.runs[0][1], host.runs[2][1])
        self.assertNotEqual(host.runs[0][1], host.runs[1][1])
        self.stage.assert_called_with(self.root, 'release')
        self.assertEqual(W.apply(self.root, CANDIDATE, host)['status'], 'already_verified')
        self.assertEqual(len(host.operations), 1)

    def test_named_draft_preserves_other_tabs_and_has_no_publish_operation(self):
        host = self.build('patch_draft')
        result = W.apply(self.root, CANDIDATE, host)
        self.assertEqual((result['status'], result['phase']), ('verified', 'draft'))
        (op, binding, body), = host.operations
        self.assertEqual((op, binding['method'], binding['path']),
                         ('patch_draft', 'PATCH', '/api/v2/documents/orders/draft/test-draft'))
        self.assertEqual(set(body), {'queryPresentations'})
        self.assertEqual(body['queryPresentations']['order'], ['9', '2', '7'])
        self.assertEqual(set(body['queryPresentations']['data']), {'7'})
        self.assertFalse(binding['publishes_immediately'])
        self.stage.assert_called_with(self.root, 'review')
        self.assertEqual(W.verify(self.root, CANDIDATE, result['evidence'])['status'], 'verified')

    def test_no_control_requires_source_evidence_and_one_query(self):
        self.root = self.directory / 'static'
        self.source.update(controls=[], no_controls_evidence='reviewed-definition')
        self.init(F.save(self.directory, F.with_cases(self.source), self.target))
        host = self.build()
        W.apply(self.root, CANDIDATE, host)
        self.assertEqual([r[0] for r in host.runs], ['default'])

    def test_existing_tab_replacement_keeps_order_and_only_changes_owned_tab(self):
        spec = specs(self.root, '1' * 64, 'patch_draft')
        before = W._read(self.root, spec['before'])[0]
        tabs = before['state']['queryPresentations']
        tabs['order'].insert(1, '7')
        tabs['data']['7'] = dict(spec['tab'], name='Old title')
        W.P.write_json(self.root / spec['before'], before, replace=True)
        W.prepare(self.root, SPEC, CANDIDATE)
        plan, sha = W._read(self.root, CANDIDATE)
        self.assertEqual(plan['request'], {'queryPresentations': {'data': {'7': spec['tab']}}})
        self.assertEqual(W.verify(self.root, CANDIDATE, observations(plan, sha))['status'], 'verified')

    def test_no_dashboard_conversion_or_ambiguous_draft(self):
        spec = specs(self.root, '1' * 64, 'patch_draft')
        before = W._read(self.root, spec['before'])[0]
        for change in (dict(has_dashboard=True), dict(has_app=True), dict(draft_conflict=True),
                       dict(state=dict(before['state'], containers=[])), dict(target_revision='other')):
            W.P.write_json(self.root / spec['before'], {**before, **change}, replace=True)
            with self.assertRaises(ValueError):
                W.prepare(self.root, SPEC, CANDIDATE)
        self.assertFalse((self.root / CANDIDATE).exists())

    def test_missing_gate_or_changed_assessment_blocks_before_write(self):
        host = self.build()
        self.gate['candidate']['artifacts'] = []
        with self.assertRaisesRegex(ValueError, 'frozen_candidate'):
            W.apply(self.root, CANDIDATE, host)
        self.gate['candidate']['artifacts'] = [{'sha256': self.sha}]
        W.P.write_json(self.root / 'inputs/route-target.json', dict(self.target, revision='stale'), replace=True)
        with self.assertRaises(ValueError):
            W.apply(self.root, CANDIDATE, host)
        self.assertEqual(host.operations, [])
        self.assertFalse((self.root / W.INTENT).exists())

    def test_cli_verifies_local_plan_and_redacts_results(self):
        specs(self.root, '1' * 64)
        with redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(W.main(['prepare', '--project', str(self.root), '--spec', SPEC, '--output', CANDIDATE]), 0)
        self.assertNotIn('orders.amount', stream.getvalue())
        plan, sha = W._read(self.root, CANDIDATE)
        W.P.write_json(self.root / 'evidence/local.json', observations(plan, sha))
        with redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(W.main(['verify', '--project', str(self.root), '--candidate', CANDIDATE,
                                     '--observations', 'evidence/local.json']), 0)
        self.assertEqual(json.loads(stream.getvalue())['phase'], 'candidate')
        self.assertNotIn('orders.amount', stream.getvalue())
        self.assertFalse((self.root / W.INTENT).exists())

    def test_recompiled_retained_artifact_and_candidate_qa(self):
        self.build()
        project = W.P.load_project(self.root)[1]
        frozen = 'evidence/retained.bin'
        W.P.private_write(self.root / frozen, (self.root / CANDIDATE).read_bytes())
        paths = {frozen: self.sha}
        self.assertEqual(W.validate_candidate(self.root, project, paths)['candidate'], frozen)
        envelope = dict(kind='analyst_candidate', project_id=project['id'], artifacts={CANDIDATE: self.sha},
                        artifact_roles={CANDIDATE: 'primary'}, retained={CANDIDATE: frozen})
        for role in ('primary', 'supporting'):
            envelope['artifact_roles'][CANDIDATE] = role
            path = 'evidence/candidate.json'
            W.P.write_json(self.root / path, envelope, replace=role == 'supporting')
            frozen_paths = {**paths, path: W._read(self.root, path)[1]}
            if role == 'primary':
                self.assertEqual(W.validate_candidate(self.root, project, frozen_paths)['candidate'], frozen)
            else:
                with self.assertRaisesRegex(ValueError, 'primary_workbook_required'):
                    W.validate_candidate(self.root, project, frozen_paths)
        self.assertEqual(W.verify(self.root, frozen, observations(self.plan, self.sha))['status'], 'verified')
        with self.assertRaisesRegex(ValueError, 'one_plan_required'):
            W.validate_candidate(self.root, project, {**paths, CANDIDATE: self.sha})
        self.plan['request'].pop('containers')
        W.P.write_json(self.root / frozen, self.plan, replace=True)
        with self.assertRaisesRegex(ValueError, 'candidate_changed'):
            W.validate_candidate(self.root, project, {frozen: W._read(self.root, frozen)[1]})

    def test_wrong_metadata_content_or_incomplete_replay_is_held(self):
        host = self.build('patch_draft')
        for group, key, value in [
                ('image', 'phase', 'published'), ('image', 'has_dashboard', True), ('image', 'has_app', True),
                ('image', 'columns', []), ('image', 'editable', False), ('image', 'access_sha256', 'x'),
                ('image', 'principal', 'other'), ('image', 'workbook_model_id', 'changed'),
                ('image', 'target', {}), ('image', 'document', {}), ('image', 'lineage_sha256', 'z'),
                ('image', 'revision', 'r1'), ('run', 'complete', False), ('run', 'rows', []),
                ('run', 'query', {}), ('run', 'principal', 'other'), ('run', 'revision', 'wrong'), ('run', 'context', {}),
                ('run', 'key', '2'), ('obs', 'runs', []), ('obs', 'candidate_sha256', 'x'),
                ('tabs', 'order', ['2', '9', '7']), ('query', 'sorts', []), ('unowned', 'name', 'lost')]:
            with self.subTest(group=group, field=key):
                obs = copy.deepcopy(host.observed)
                tabs = obs['image']['state']['queryPresentations']
                part = dict(obs=obs, image=obs['image'], run=obs['runs'][0], tabs=tabs,
                            query=tabs['data']['7']['query'], unowned=tabs['data']['9'])[group]
                part[key] = value
                self.assertEqual(W.verify(self.root, CANDIDATE, obs)['status'], 'blocked')

    def test_approval_drift_and_capability_fail_closed(self):
        host = self.build('patch_draft')
        host.available = False
        self.assertEqual(W.apply(self.root, CANDIDATE, host)['status'], 'blocked')
        self.assertEqual(W.apply(self.root, CANDIDATE, None)['status'], 'blocked')
        with patch.object(host, 'capabilities', side_effect=RuntimeError('mock confidential connector error')):
            with self.assertRaisesRegex(ValueError, '^analytical_workbook.host_preflight_unavailable$'):
                W.apply(self.root, CANDIDATE, host)
        host.available, host.approved = True, False
        with self.assertRaisesRegex(ValueError, 'approval'):
            W.apply(self.root, CANDIDATE, host)
        host.approved = True
        host.before['revision'] = 'other'
        with self.assertRaisesRegex(ValueError, 'drift'):
            W.apply(self.root, CANDIDATE, host)
        self.assertEqual(host.operations, [])
        self.assertFalse((self.root / W.INTENT).exists())

    def test_timeout_reconciles_only_the_readback(self):
        host = self.build()
        host.timeout = True
        result = W.apply(self.root, CANDIDATE, host)
        self.assertEqual(result['status'], 'reconciliation_required')
        self.assertNotIn('mock hidden', str(result))
        self.assertEqual(W.apply(self.root, CANDIDATE, host)['status'], 'reconciliation_required')
        self.assertEqual(W.reconcile(self.root, CANDIDATE, host)['status'], 'verified')
        self.assertEqual(len(host.operations), 1)

    def test_conflict_blocks_until_reconciliation(self):
        host = self.build('patch_draft')
        host.conflict = True
        self.assertIn('draft_or_identifier_conflict', W.apply(self.root, CANDIDATE, host)['findings'])
        self.assertEqual(W._read(self.root, W.INTENT)[0]['status'], 'outcome_unknown')
        self.assertEqual(W.reconcile(self.root, CANDIDATE, host)['status'], 'reconciliation_required')
        self.assertEqual(len(host.operations), 1)
        self.assertEqual(host.runs, [])

    def test_readback_drift_does_not_run_or_retry(self):
        host = self.build()
        host.observed['image']['has_dashboard'] = True
        self.assertEqual(W.apply(self.root, CANDIDATE, host)['status'], 'reconciliation_required')
        self.assertEqual(host.runs, [])
        self.assertEqual(W.reconcile(self.root, CANDIDATE, host)['status'], 'reconciliation_required')
        self.assertEqual(len(host.operations), 1)

    def test_control_omission_sql_and_wrong_topic_are_rejected(self):
        spec = specs(self.root, '1' * 64)
        b = W._read(self.root, spec['binding'])[0]
        for tab in (dict(isSql=True), dict(topicName='wrong'), dict(type='linked'),
                    dict(query=dict(spec['tab']['query'], userEditedSQL='SELECT 1')),
                    dict(query=dict(spec['tab']['query'], filters={'orders.day': {'sql': 'unreviewed'}})),
                    dict(query=dict(spec['tab']['query'], fields=['other.amount'], sorts=[]))):
            changed = dict(spec, tab={**spec['tab'], **tab})
            W.P.write_json(self.root / SPEC, changed, replace=True)
            W.P.write_json(self.root / spec['binding'], dict(b, query_sha256=W._hash(changed['tab']['query'])), replace=True)
            with self.assertRaises(ValueError):
                W.prepare(self.root, SPEC, CANDIDATE)
        W.P.write_json(self.root / SPEC, spec, replace=True)
        W.P.write_json(self.root / spec['binding'], dict(b, date_control=None), replace=True)
        with self.assertRaisesRegex(ValueError, 'control_coverage_required'):
            W.prepare(self.root, SPEC, CANDIDATE)

    def test_self_consistent_reference_hashes_must_match_source_rows(self):
        spec = specs(self.root, '1' * 64)
        b = W._read(self.root, spec['binding'])[0]
        b['result_sha256']['changed'] = b['result_sha256']['default']
        W.P.write_json(self.root / spec['binding'], b, replace=True)
        with self.assertRaisesRegex(ValueError, 'source_result_mismatch'):
            W.prepare(self.root, SPEC, CANDIDATE)


if __name__ == '__main__':
    unittest.main()
