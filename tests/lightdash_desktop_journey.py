"""Paired Lightdash desktop contract rehearsal. Synthetic sessions only."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
import time
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('review', Path(__file__).with_name('lightdash_review_journey.py'))
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
digest = review.digest
desktop = review.journey.load(review.journey.OAA, 'lightdash_desktop')


def _rows(side, role, selected):
    if side == 'lightdash':
        data = {'allowed': [[1, 250], [2, 500]], 'restricted': [[1, 250]]}.get(role, [])
        return [r for r in data if not selected or r[0] == selected[0]]
    db = sqlite3.connect(':memory:')
    try:
        # Static test SQL only. Neither side consumes the other side's observations.
        query = """WITH orders(id, cents) AS (VALUES (1,100),(2,500),(1,150))
                   SELECT id, SUM(cents) FROM orders
                    WHERE (:role = 'allowed' OR (:role = 'restricted' AND id = 1))
                      AND (:choice IS NULL OR id = :choice) GROUP BY id ORDER BY id"""
        return [list(r) for r in db.execute(query, dict(role=role, choice=selected[0] if selected else None))]
    finally:
        db.close()


class Session:
    def __init__(self, host, binding):
        self.host, self.binding = host, binding
        self.states = []
        self.closed = False

    def read_state(self, request):
        assert not self.closed and all(request[k] == v for k, v in self.binding.items())
        assert set(request) == set(self.binding) | {'placements', 'state', 'control_id'}
        side, role, state = request['side'], request['role'], request['state']
        self.states.append(state)
        values = {'default': [1], 'change': [2], 'clear': [], 'reset': [1]}[state]
        rule = self.host.proposal['files']['content']['assets'][0]['filters'][0]
        tiles = {}
        for tile in request['placements']:
            target = rule['targets'][tile]
            filters = {} if target is False else {'order': dict(rule['default'], values=values,
                                                                target_id=target['target_id'])}
            rows = _rows(side, role, values if filters else [])
            totals = [[None, sum(row[1] for row in rows)]] if rows else []
            result = dict(complete=True, columns=['id','amount'], rows=rows, totals=totals, subtotals=[])
            render = dict(state='data' if rows else 'empty', clipped=False, unexpected_scroll=False,
                          layout=[dict(tile=tile)], labels=[dict(title='synthetic-confidential')],
                          marks=[dict(amount=row[1]) for row in rows],
                          formatting=[dict(unit='cents')], interactions=[])
            tiles[tile] = dict(filters=filters, result=result, render=render, evidence_sha256=digest([request,tile]))
        response = dict(binding_sha256=digest(request), placements=tiles, subject_ref='synthetic-confidential-' + role,
                        document_id='d1' if side == 'lightdash' else 'private-copy',
                        revision='r1' if side == 'lightdash' else 'p1', snapshot_sha256=digest('cut'))
        self.host.observed(request, response)
        self.host.captures.append((deepcopy(request), deepcopy(response)))
        return response

    def restore(self, request):
        assert request == {'session_sha256':digest(self.binding)} and not self.closed
        self.closed = True
        return dict(binding_sha256=digest(request), restored=self.binding['side'] != self.host.fail_restore)


class Desktop(review.Host):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.sessions, self.previews, self.grants = [], [], []
        self.receipts, self.records, self.captures = [], [], []
        self.fail_restore = self.block = self.fail_open = None
        self.observed = lambda request, response: None
        self.target = dict(origin='https://example.invalid', model_id='demo', document_id='private-copy',
                           revision='p1', destination='dashboard', private=True, model_revision_sha256='4'*64,
                           changes={'order':[2]})
        self.platform, self.desktop = 'darwin', 'codex'

    def metadata(self, request):
        return dict(binding_sha256=digest(request), expires_at=int(time.time()) + 300, mode='rehearsal',
                    platform=self.platform, desktop_host=self.desktop, snapshot_sha256=digest('cut'),
                    targets={'dashboard:d1':deepcopy(self.target)})

    def inspect_lightdash_desktop(self, request):
        self.previews.append(request)
        assert request['operation'] == 'inspect_desktop' and request['read_only'] is True
        if self.block:
            return dict(binding_sha256=digest(request), blocked=self.block)
        return self.metadata(request)

    def authorize_lightdash_validation(self, request):
        self.grants.append(request)
        assert request['scope_sha256'] and request['read_only'] is True
        self.captures.clear()
        self.grant = self.metadata(request)
        return self.grant

    def open_lightdash_session(self, request):
        assert set(request) == {'role','side','asset','run_sha256','scope_sha256'}
        assert request['scope_sha256'] == self.grants[-1]['scope_sha256']
        assert request['run_sha256'] == digest(self.grant)
        if request['side'] == self.fail_open:
            raise TimeoutError('synthetic-confidential')
        session = Session(self, request)
        self.sessions.append(session)
        return session

    def read_lightdash_validation_receipt(self, request):
        assert all(s.closed for s in self.sessions)
        # Replay the two independently collected batches in the approved placement order.
        pins = []
        for source, target in zip(self.captures[::2], self.captures[1::2]):
            left, right = [desktop.observations(*pair, digest) for pair in (source, target)]
            for tile in source[0]['placements']:
                case = {k:source[0][k] for k in ('asset','role','state','control_id')}
                pins.append([digest(dict(case, tile_id=tile)), digest(left[tile]), digest(right[tile])])
        assert len(pins) == request['cases'] and digest(pins) == request['evidence_sha256']
        assert request['scope_sha256'] == self.grants[-1]['scope_sha256']
        self.receipts.append(request)
        decisions = {k:dict(owner_ref='synthetic-confidential', evidence_sha256=digest(k), outcome='verified')
                     for k in self.grants[-1]['dispositions']}
        now = int(time.time())
        receipt = digest(['receipt', request])
        self.records.append(dict(request, receipt_sha256=receipt, mode='rehearsal', platform=self.platform,
                                 desktop_host=self.desktop, completed_at=now, expires_at=now+120))
        return dict(current=True, binding_sha256=digest(request), dispositions=decisions, receipt_sha256=receipt)

    def read_lightdash_coverage(self, request):
        return dict(current=True, binding_sha256=digest(request), records=self.records)


class DesktopJourney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        review.ReviewJourney.setUpClass()

    def setUp(self):
        self.j = review.ReviewJourney()
        self.addCleanup(self.j.doCleanups)

    def prepare(self, side='oa', decision='accept'):
        control = dict(values=[1], tileTargets={'t2':False})
        current = self.j.prepare(coordinator='oaa' if side=='oa' else 'dma', control=control,
                                 table_options=dict(showResultsTotal=True))
        host = Desktop(self.j.snapshot(current), decision)
        if decision:
            self.j.actions(host, side)['lightdash_review_proposal']()
        return host

    def check(self, host, status, action='lightdash_validate_pilot', side='da'):
        result = self.j.actions(host, side)[action]()
        self.j.check_safe(result)
        self.assertEqual(result['status'], status, result)
        self.assertIs(result['production_ready'], False)
        for private in ('private-copy', 'scope_sha256', 'subject_ref', 'evidence_sha256', 'amount'):
            self.assertNotIn(private, json.dumps(result))
        self.assertEqual('validation_sha256' in result, status == 'rehearsal_matched')
        return result

    def test_accepted_decision_crosses_packages_and_coverage_survives_restart(self):
        for side, peer in [('oa','da'),('da','oa')]:
            host = self.prepare(side)
            status = self.check(host, 'rehearsal_available', 'lightdash_validation_status', peer)
            self.assertFalse(host.sessions or host.grants)
            self.assertEqual(status['cases'], 32)
            run = self.check(host, 'rehearsal_matched', side=peer)
            self.assertEqual(run['compared'], 32)
            self.assertEqual((len(host.captures), len(host.sessions), len(host.receipts)), (32, 8, 1))
            for session in host.sessions:
                self.assertEqual(session.states, ['default','change','clear','reset'])
                self.assertTrue(session.closed)
            restarted = Desktop(deepcopy(host.snapshot), ledger=json.loads(json.dumps(host.ledger)))
            restarted.records = deepcopy(host.records)
            result = self.check(restarted, 'coverage_pending', 'lightdash_desktop_coverage', side)
            self.assertEqual((len(result['remaining']),result['completed']), (6,[]))
            self.assertFalse(restarted.grants or restarted.sessions)
            self.assertFalse(set(restarted.calls) - {'resume','inspect'})

    def test_no_read_before_review_or_on_other_routes(self):
        for decision in (None,'reject','request_changes'):
            host = self.prepare(decision=decision)
            self.check(host, 'review_required')
            self.assertFalse(host.previews or host.sessions or host.grants)
        ctx = host.snapshot['evidence']['inputs'][0]
        for root in (review.journey.OAA, review.journey.DMA):
            setup = review.journey.load(root,'accelerator_setup')
            for patch in [dict(source_platform=s) for s in setup.SOURCES if s!='lightdash'] + [
                    dict(method='importer'),dict(mode='refactor'),dict(mode='pre-migration-refactor'),dict(mode='net-new')]:
                self.assertEqual(setup.migration_review_actions(dict(ctx, **patch), host), {})

    def test_preflight_blocks_before_requesting_consent(self):
        host = self.prepare()
        for issue in sorted(desktop.BLOCKERS):
            host.block = issue
            self.check(host, issue, 'lightdash_validation_status')
        host.block = 'synthetic-confidential'
        self.check(host, 'authorization_required')
        self.assertFalse(host.sessions or host.grants)

    def test_no_downgrade_when_reader_is_missing(self):
        host = self.prepare()
        host.open_lightdash_session = None
        host.read_lightdash_validation_case = lambda request: self.fail('legacy fallback')
        self.check(host, 'host_required')
        self.assertFalse(host.sessions or host.grants)

    def test_changed_grant_stops_before_sessions(self):
        host = self.prepare()
        authorize = host.authorize_lightdash_validation
        host.authorize_lightdash_validation = lambda request: dict(authorize(request), snapshot_sha256=digest('new'))
        self.check(host, 'review_changed')
        self.assertFalse(host.sessions)

    def test_changed_target_during_run_cannot_receive_a_receipt(self):
        host = self.prepare()
        host.observed = lambda q,r: host.target.update(revision='p2')
        self.check(host, 'review_changed')
        self.assertFalse(host.receipts)
        self.assertTrue(all(s.closed for s in host.sessions))

    def test_both_sessions_restored_after_read_failure_and_retry(self):
        host = self.prepare()
        def interrupt(q, r):
            if q['side']=='omni' and q['state']=='change':
                raise TimeoutError('synthetic-confidential')
        host.observed = interrupt
        self.check(host, 'evidence_required')
        self.assertTrue(all(s.closed for s in host.sessions))
        self.assertFalse(host.receipts)
        host.observed = lambda q,r: None
        self.check(host, 'rehearsal_matched', side='oa')
        self.assertEqual(len(host.ledger), 1)
        self.assertNotEqual(host.grants[0]['nonce'],host.grants[1]['nonce'])

    def test_cleanup_if_second_session_does_not_open(self):
        host = self.prepare()
        host.fail_open = 'omni'
        self.check(host, 'evidence_required')
        self.assertEqual(len(host.sessions), 1)
        self.assertTrue(host.sessions[0].closed)
        self.assertFalse(host.receipts)

    def test_partial_or_reused_reader_cannot_apply_a_control(self):
        host = self.prepare()
        start = host.open_lightdash_session
        def incomplete(q):
            session = start(q)
            session.restore = None
            return session
        host.open_lightdash_session = incomplete
        self.check(host, 'restore_required')
        self.assertFalse(host.captures)
        host.sessions.clear()
        host.open_lightdash_session = lambda q: host.sessions[0] if host.sessions else start(q)
        self.check(host, 'evidence_required')
        self.assertTrue(host.sessions[0].closed)
        self.assertEqual(host.sessions[0].states, ['default'])

    def test_expiry_while_opening_prevents_the_first_read(self):
        host = self.prepare()
        start = host.open_lightdash_session
        with patch.object(time, 'time', return_value=time.time()) as clock:
            def slow_open(q):
                clock.return_value += 305
                return start(q)
            host.open_lightdash_session = slow_open
            self.check(host, 'authorization_required')
        self.assertTrue(host.sessions[0].closed)
        self.assertFalse(host.captures)

    def test_lost_receipt_reply_does_not_repeat_the_comparison(self):
        host = self.prepare()
        finish = host.read_lightdash_validation_receipt
        def lost(q):
            finish(q)
            raise TimeoutError('synthetic-confidential')
        host.read_lightdash_validation_receipt = lost
        self.check(host, 'receipt_pending')
        self.check(host, 'coverage_pending', 'lightdash_desktop_coverage', 'oa')
        self.assertEqual((len(host.ledger),len(host.grants),len(host.receipts)), (1,1,1))

    def test_drift_during_coverage_read_invalidates_the_matrix(self):
        host = self.prepare()
        lookup = host.read_lightdash_coverage
        def changed(q):
            host.target['revision'] = 'p2'
            return lookup(q)
        host.read_lightdash_coverage = changed
        self.check(host, 'review_changed', 'lightdash_desktop_coverage')
        self.assertFalse(host.grants or host.sessions)

    def test_visible_marks_on_both_denied_reports_fail_even_with_no_rows(self):
        host = self.prepare()
        def leak(q, r):
            if q['role']=='denied':
                r['placements']['t1']['render']['marks'] = [{'amount':250}]
        host.observed = leak
        self.check(host, 'access_difference')
        self.assertFalse(host.receipts)

    def test_reviewed_exclusion_with_controls_and_denied_access(self):
        current = self.j.prepare(control=dict(values=[1]), unsupported=True)
        proposal = review.route.lightdash_proposal(current)
        current['exclusions'] = {k:dict(owner='reviewer',reason='unsupported')
                                 for k in proposal['files']['content']['blockers']}
        host = Desktop(self.j.snapshot(current))
        self.j.actions(host)['lightdash_review_proposal']()
        receipt = host.read_lightdash_validation_receipt
        def dispositions(q):
            proof = receipt(q)
            for k, item in proof['dispositions'].items():
                if host.grants[-1]['dispositions'][k]=='excluded':
                    item['outcome'] = 'disabled'
            return proof
        host.read_lightdash_validation_receipt = dispositions
        def excluded(q,r):
            for item in r['placements'].values():
                if q['role']=='denied':
                    item['render']['state'] = 'denied'
                    item['filters'] = {}
                if q['side']=='omni':
                    item['render'] = {'state':'disabled'}
        host.observed = excluded
        self.check(host, 'rehearsal_matched')

    def test_restore_failure_stops_evidence_even_on_a_match(self):
        host = self.prepare()
        host.fail_restore = 'omni'
        self.check(host, 'restore_required')
        self.assertEqual(len(host.sessions), 2)
        self.assertTrue(all(s.closed for s in host.sessions))
        self.assertFalse(host.receipts)

    def test_raw_views_must_match_at_each_placement(self):
        host = self.prepare()
        def change(q, r):
            if q['side']=='omni':
                r['placements']['t2']['render']['labels'][0]['title'] = 'changed'
        host.observed = change
        result = self.check(host, 'render_difference')
        self.assertEqual(result['at']['placement'], 2)
        self.assertTrue(all(s.closed for s in host.sessions))
        self.assertFalse(host.receipts)

    def test_reject_missing_placements_replayed_bindings_and_opaque_marks(self):
        host = self.prepare()
        for mutate in [lambda q,r:r['placements'].pop('t2'),
                       lambda q,r:r.update(binding_sha256=digest('old')),
                       lambda q,r:r['placements']['t1']['render'].update(marks=digest('no marks'))]:
            host.observed = mutate
            self.check(host, 'evidence_required')
        self.assertFalse(host.receipts)

    def test_denied_or_missing_identity_cannot_expose_aggregate_data(self):
        host = self.prepare()
        def tamper(q, r):
            if q['role']=='missing_attribute':
                r['placements']['t1']['result']['totals'] = [[None, 250]]
        host.observed = tamper
        self.check(host, 'access_difference')
        self.assertFalse(host.receipts)

    def test_no_credit_for_unverified_records_or_different_target(self):
        host = self.prepare()
        self.check(host, 'rehearsal_matched')
        host.records[0]['mode'] = 'native'
        self.check(host, 'coverage_required', 'lightdash_desktop_coverage')
        host.records[0]['mode'] = 'rehearsal'
        host.target['revision'] = 'p2'
        self.check(host, 'coverage_required', 'lightdash_desktop_coverage')
        host.read_lightdash_coverage = lambda req: dict(binding_sha256=digest(req),current=False,records=[])
        self.check(host, 'coverage_required', 'lightdash_desktop_coverage')

    def test_each_desktop_shares_only_the_same_scope(self):
        host = self.prepare()
        for host.platform in ('darwin','win32'):
            for host.desktop in ('claude_code','codex','cursor'):
                self.check(host, 'rehearsal_matched')
        self.assertEqual(len({item['scope_sha256'] for item in host.records}), 1)
        self.assertEqual(len({item['run_sha256'] for item in host.records}), 6)
        result = self.check(host, 'coverage_pending', 'lightdash_desktop_coverage')
        self.assertEqual(len(result['remaining']), 6)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', type=Path, required=True)
    review.journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[__file__], verbosity=2)
