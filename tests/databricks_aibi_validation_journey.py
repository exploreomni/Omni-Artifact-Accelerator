"""Paired synthetic read-only validation. No network, native sessions or account data."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest


_spec = importlib.util.spec_from_file_location('prior', Path(__file__).with_name('databricks_aibi_review_journey.py'))
prior = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prior)
journey = prior.journey
validation = journey.load(journey.OAA, 'databricks_aibi_validation')
visual = prior.load('test_databricks_aibi_visual')
cases, digest = validation.cases, validation.digest
BOARD = '1' * 32


def bound(req, **data):
    return dict(binding_sha256=digest(req), **data)


def existing(current):
    doc, = current['live']['documents']
    doc.pop('absence_sha256')
    doc.update(document_id='dashboard-a', revision='r1', structure_sha256=digest('layout'),
               items=[dict(target_id='a', content_sha256=digest('item'), placement_sha256=digest('position'))])
    previous = deepcopy(doc)
    previous.pop('draft_id')
    previous['items'][0]['origin'] = 'generated'
    current['publication']['documents'] = [previous]


def meta(role):
    return dict(subject='role-' + role, masks=[], hidden=[], drill=[], download=[], limit=None,
                refreshed_at='2026-04-01T00:00:00Z', columns=[dict(name='id', type='integer', unit='key'),
                                                             dict(name='amount', type='currency', unit='USD', scale=2)])


def policy(current, asset):
    _, _, semantic, model, _ = current['inputs']
    chart, control, _, fixed = [p['id'] for p in asset['placements']]
    row = dict(default=[], change=['East'], required=False, affected=[chart])
    result = dict(permission_mode='viewer', controls={control: row}, interactions=[], exports=[],
                  source_access_sha256=digest({d['dataset_id']: d['access'] for d in semantic['datasets']}),
                  target_access_sha256=digest(model['access']), grants_sha256=digest('roles'),
                  interaction_review_sha256=digest('controls'), delivery_decision_sha256=digest('choice'),
                  snapshot_sha256=digest('snapshot'), query_budget=60, seconds=100, expectations={},
                  identities={s: {r: digest([s, r]) for r in cases.ROLES} for s in validation.SIDES})
    for case in cases.states(asset, result['controls'], []):
        role = case['role']
        expected = result['expectations'][digest(case)] = {}
        for key in (chart, fixed):
            count = 0 if role in cases.ROLES[2:] else 1
            if role == 'allowed' and (key == fixed or case['state'] != 'change'):
                count = 2
            expected[key] = dict(meta(role), role=role, keys=['id'], expected_keys=[[i + 1] for i in range(count)])
    return result


class Host(prior.Host):
    def __init__(self, snap):
        super().__init__(snap)
        current = snap['evidence']
        self.asset, = current['inputs'][1]['assets']
        self.policy = policy(current, self.asset)
        self.fault = None
        self.grants, self.opened, self.restored, self.views = [], [], [], []
        self.source_reads = 0
        self.saved = dict(state='absent')
        self.mode = 'rehearsal'

    def describe_databricks_aibi_validation(self, req):
        self.target = req['omni']
        self.resources = {s: digest(req[s]) for s in validation.SIDES}
        return bound(req, policy=self.policy, target=dict(self.target, private=self.fault != 'public'))

    def inspect_databricks_aibi_access(self, req):
        readers = {}
        for side, operations in req['operations'].items():
            readers[side] = {op: {'browser' if op == 'browser' else 'mcp': digest([side, op])} for op in operations}
        if self.fault == 'reader':
            readers['omni'].pop('browser')
        return bound(req, mode=self.mode, readers=readers)

    def authorize_databricks_aibi(self, req):
        key = req['side'], req['operation']
        self.grants.append(key)
        return bound(req, route=next(iter(req['options'])), approved=self.fault != 'deny' or key[0] != 'omni',
                     approval_sha256=digest(req), revoked=False, expires_at=int(time.time()) + 60)

    def verify_databricks_aibi_access(self, req):
        revoked = self.fault == 'revoke' and bool(self.views)
        return bound(req, current=not revoked, revoked=revoked)

    def read_databricks_aibi_metadata(self, req):
        self.source_reads += 1
        body = dict(dashboard_id=BOARD, display_name='Sample', etag='draft-1', lifecycle_state='ACTIVE',
                    serialized_dashboard=json.dumps(prior.sample.sample_inventory(definition_only=True)))
        if self.fault == 'stale' and self.source_reads > 1:
            body['etag'] = 'draft-2'
        return bound(req, status=200, body=body)

    def read_databricks_aibi_target(self, req):
        target = dict(self.target)
        if self.fault == 'draft':
            target['draft_id'] = 'new'
        return bound(req, **target)

    def read_databricks_aibi_validation_receipt(self, req):
        return bound(req, **deepcopy(self.saved))

    def begin_databricks_aibi_validation(self, req):
        self.saved = dict(state='in_progress')
        return bound(req, state='reserved')

    def finish_databricks_aibi_validation(self, req):
        self.saved = dict(state='recorded', receipt=req['receipt'])
        if self.fault == 'lost':
            raise TimeoutError('synthetic interruption')
        return bound(req, state='recorded', receipt_sha256=digest(req['receipt']))

    def interrupt_databricks_aibi_validation(self, req):
        self.saved = dict(state='interrupted', restored=req['restored'], scope_sha256=req['scope_sha256'],
                          run_sha256=req['run_sha256'])
        return bound(req, state='interrupted')

    def snapshot_databricks_aibi_session(self, req):
        return bound(req, session_sha256=digest(req), state_sha256=digest([req['side'], req['role']]))

    def open_databricks_aibi_session(self, req):
        self.opened.append(req['session_sha256'])
        if self.fault == 'opening' and len(self.opened) == 2:
            raise TimeoutError()
        return bound(req, session_sha256=req['session_sha256'], opened=True)

    def restore_databricks_aibi_session(self, req):
        self.restored.append(req['session_sha256'])
        return bound(req, restored=self.fault != 'restore', state_sha256=req['state_sha256'])

    def observe_databricks_aibi_case(self, req):
        self.views.append(req)
        side, case = req['side'], req['case']
        role, fault = case['role'], self.fault if side == 'omni' else None
        if fault == 'interrupt':
            raise KeyboardInterrupt()
        context = dict(subject=req['subject'], permission_mode='viewer', identity_sha256=digest([side, role]),
                       grants_sha256=self.policy['grants_sha256'], resource_sha256=self.resources[side],
                       policy_sha256=self.policy[('target' if side == 'omni' else 'source') + '_access_sha256'],
                       snapshot_sha256=digest('changed' if fault == 'cut' else 'snapshot'))
        chart, _, _, fixed = [p['id'] for p in self.asset['placements']]
        rows, plots = {}, {}
        for key in (chart, fixed):
            data = [[1, '1.00'], [2, '2.00']]
            if role == 'restricted' or case['state'] == 'change' and key == chart:
                data.pop()
            if role in ('denied', 'missing_attribute') and fault != 'access':
                data = []
            if fault == 'data' and data:
                data[0][1] = '1.01'
            rows[key] = dict(meta(role), complete=True, rows=data, totals=[], subtotals=[])
            plots[key] = dict(has_rows=bool(data), plotted_sha256=digest(data) if data else None)
        rules = dict(rows=plots, controls=cases._filters(self.policy, case), excluded=[], exports=[])
        appearance = visual.sample_visual(self.asset, case, rules, target=side == 'omni')
        if fault == 'filter' and case['state'] == 'change':
            appearance['placements'][fixed]['applied'] = deepcopy(appearance['placements'][chart]['applied'])
        if fault == 'blank':
            appearance['placements'][chart]['blank'] = True
        return bound(req, queries=4 if fault == 'budget' else 2, context=context, results=rows, visual=appearance,
                     capture_sha256=digest('same' if fault == 'repeat' else req))


class Validation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prior.Review.setUpClass()

    def start(self, owner='oaa', destination='dashboard', *, initial=False, accepted=True):
        self.j = prior.Review()
        self.j.setUp()
        self.addCleanup(self.j.doCleanups)
        current = self.j.evidence(owner, destination, dashboard_id=BOARD)
        if not initial:
            existing(current)
        snap, self.active = self.j.save(current)
        self.host = Host(snap)
        if accepted:
            review = prior.review.actions(self.active, self.host)
            self.assertEqual(review['databricks_aibi_review_proposal']()['status'], 'proposal_accepted')

    def run_case(self, status, action='validate_private', peer=False, fault=None):
        self.host.fault = fault
        entry = self.j.da if peer else self.j.oa
        actions = entry.migration_review_actions(self.active, self.host)
        result = actions['databricks_aibi_' + action]()
        self.assertEqual(result['status'], status, result)
        for key in ('production_ready', 'authorizes_read', 'authorizes_write', 'target_write_authority',
                    'migration_accepted'):
            self.assertIs(result[key], False)
        for marker in (prior.SUBJECT, BOARD, 'workspace-b', 'region_code', 'synthetic interruption', '1.01'):
            self.assertNotIn(marker, json.dumps(result))
        return result

    def test_full_rehearsal_and_recovery_across_both_accelerators(self):
        for owner, dest in [('oaa', 'dashboard'), ('dma', 'app')]:
            with self.subTest(owner=owner):
                self.start(owner, dest)
                status = self.run_case('validation_available', 'validation_status', owner == 'dma')
                self.assertEqual((status['cases'], status['query_limit']), (10, 60))
                self.run_case('no_receipt', 'resume_validation')
                self.assertFalse(self.host.grants or self.host.source_reads)
                result = self.run_case('rehearsal_matched', peer=owner == 'dma')
                self.assertEqual((result['queries'], result['checked']), (40, 10))
                self.assertEqual(len(set(self.host.grants)), 6)
                self.assertCountEqual(self.host.opened, self.host.restored)
                self.assertEqual(len(self.host.opened), 8)
                again = self.run_case('rehearsal_matched', 'resume_validation', owner != 'dma')
                self.assertEqual(result['receipt_sha256'], again['receipt_sha256'])
                self.assertTrue(again['recovered'])
                self.assertEqual(self.host.calls.count('consume'), 1)
                self.assertEqual(self.host.source_reads, 2)
                self.assertTrue(all('expectations' not in r and 'results' not in r for r in self.host.views))

    def test_cross_filter_and_required_drill_remain_separate_cases(self):
        self.start()
        chart, _, _, fixed = [p['id'] for p in self.host.asset['placements']]
        p = self.host.policy
        for kind in ('cross_filter', 'drill'):
            p['interactions'].append(dict(kind=kind, control_id=fixed,
                                          selection=dict(default=['all'], change=['East'], affected=[chart],
                                                         required=kind == 'drill')))
        matrix = cases.states(self.host.asset, p['controls'], p['interactions'])
        self.assertEqual(len(matrix), 20)
        self.assertFalse(any(c['state'] == 'clear' and c['kind'] == 'drill' for c in matrix))
        for case in matrix:
            if case['kind'] in ('drill', 'cross_filter'):
                field = dict(case, kind='field', control_id=next(iter(p['controls'])))
                p['expectations'][digest(case)] = deepcopy(p['expectations'][digest(field)])
        p['query_budget'] = 120
        self.assertEqual(self.run_case('rehearsal_matched')['checked'], 20)

    def test_incomplete_reader_surface_never_offers_a_run(self):
        self.start()
        self.host.restore_databricks_aibi_session = None
        self.run_case('reader_required', 'validation_status')
        self.run_case('reader_required')
        self.assertFalse(self.host.grants)

    def test_no_simulation_can_represent_missing_evidence_as_a_match(self):
        self.start()
        actual = self.host.observe_databricks_aibi_case

        def partial(request):
            item = actual(request)
            item['results'].clear()
            return item

        self.host.observe_databricks_aibi_case = partial
        self.run_case('evidence_required')
        self.assertEqual(self.host.saved['state'], 'interrupted')
        self.assertEqual(self.host.opened[::-1], self.host.restored)

    def test_status_and_resume_cannot_be_promoted_to_execution(self):
        self.start()
        actions = self.j.oa.migration_review_actions(self.active, self.host)
        for name in ('validation_status', 'resume_validation'):
            with self.assertRaises(TypeError):
                actions['databricks_aibi_' + name]('validate_private')
        self.assertFalse(self.host.grants or self.host.views)

    def test_required_decision_and_private_target(self):
        self.start(accepted=False)
        self.run_case('review_required')
        self.assertFalse(self.host.grants)
        self.start(initial=True)
        self.run_case('target_required')
        self.assertFalse(self.host.grants)
        self.start()
        self.run_case('target_required', fault='public')
        self.run_case('reader_required', fault='reader')
        self.assertFalse(self.host.grants)
        self.run_case('permission_required', fault='deny')
        self.assertFalse(self.host.source_reads or self.host.opened)

    def test_preflight_budgets_and_draft_state(self):
        self.start()
        self.host.policy['query_budget'] = 59
        self.run_case('budget_reached')
        self.assertFalse(self.host.grants)
        self.host.policy['query_budget'] = 60
        self.run_case('target_changed', fault='draft')
        self.assertFalse(self.host.views)

    def test_independent_results_access_and_filter_differences(self):
        for fault in ('data', 'access', 'filter', 'blank'):
            with self.subTest(fault=fault):
                self.start()
                result = self.run_case('rehearsal_failed', fault=fault)
                self.assertGreater(result['issues'], 0)
                self.assertLess(result['checked'], result['cases'])
                self.assertCountEqual(self.host.opened, self.host.restored)
                again = self.run_case('rehearsal_failed', 'resume_validation', peer=True)
                self.assertEqual(again['receipt_sha256'], result['receipt_sha256'])

    def test_lost_open_or_cancel_restores_and_reconciles_without_observing_again(self):
        for fault, status in [('opening', 'validation_pending'), ('interrupt', 'cancelled'),
                              ('revoke', 'permission_required'), ('cut', 'access_required'),
                              ('repeat', 'evidence_required'), ('budget', 'budget_reached')]:
            with self.subTest(fault=fault):
                self.start()
                self.run_case(status, fault=fault)
                self.assertEqual(self.host.opened[::-1], self.host.restored)
                self.assertEqual(len(self.host.restored), 2)
                counts = len(self.host.views), len(self.host.grants)
                self.run_case('interrupted', 'resume_validation', peer=True)
                self.assertEqual(counts, (len(self.host.views), len(self.host.grants)))

    def test_failed_restore_stays_open(self):
        self.start()
        self.run_case('restore_required', fault='restore')
        self.run_case('restore_required', 'resume_validation', peer=True)
        self.assertEqual(self.host.opened[::-1], self.host.restored)
        self.assertFalse(self.host.saved['restored'])

    def test_stale_source_after_observation_cannot_close(self):
        self.start()
        self.run_case('source_changed', fault='stale')
        self.assertEqual(self.host.saved['state'], 'interrupted')
        self.assertCountEqual(self.host.opened, self.host.restored)

    def test_lost_receipt_is_recovered_without_replaying_the_reads(self):
        self.start()
        self.run_case('receipt_pending', fault='lost')
        for action in ('resume_validation', 'validate_private'):
            matched = self.run_case('rehearsal_matched', action, peer=True)
            self.assertTrue(matched['recovered'])
        self.assertEqual(len(self.host.grants), 6)
        self.assertEqual(self.host.source_reads, 2)
        self.assertEqual(len(self.host.views), 20)
        self.assertEqual(self.host.calls.count('consume'), 1)

    def test_no_mode_or_role_replay_and_no_incomplete_match(self):
        self.start()
        self.run_case('rehearsal_matched')
        self.host.mode = 'connected'
        self.run_case('receipt_pending', 'resume_validation')
        self.host.mode = 'rehearsal'
        self.host.saved['receipt']['checked'] -= 1
        self.run_case('receipt_pending', 'resume_validation')
        self.host.saved['receipt']['checked'] += 1
        self.host.policy['identities']['source']['allowed'] = digest('different')
        self.run_case('receipt_pending', 'resume_validation')
        self.host.revoked = True
        self.run_case('review_required', 'resume_validation')

    def test_access_and_resets_must_have_expected_evidence(self):
        self.start()
        p = self.host.policy
        old = deepcopy(p)
        restricted = next(value for value in p['expectations'].values()
                          if next(iter(value.values()))['role'] == 'restricted')
        for value in restricted.values():
            value['expected_keys'] = [[1], [2]]
        self.run_case('access_required')
        self.host.policy = old
        old['controls'].clear()
        self.run_case('control_required')
        self.assertFalse(self.host.grants)

    def test_exports_are_separately_gated_and_only_for_requested_dashboards(self):
        self.start()
        self.host.policy['exports'] = ['png']
        self.run_case('reader_required')
        self.assertFalse(self.host.grants)
        self.start(destination='app')
        self.host.policy['exports'] = ['pdf']
        self.run_case('delivery_required')
        self.assertFalse(self.host.grants)

    def test_missing_or_replayed_delivery_cannot_pass(self):
        self.start()
        self.host.policy['exports'] = ['png']
        self.host.verify_databricks_aibi_delivery = lambda req: bound(req, delivery=dict(binding_sha256=digest('old')))
        self.run_case('delivery_required')
        self.assertIn(('omni', 'files'), self.host.grants)
        self.assertNotIn(('source', 'files'), self.host.grants)
        self.assertCountEqual(self.host.opened, self.host.restored)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', required=True, type=Path)
    journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
