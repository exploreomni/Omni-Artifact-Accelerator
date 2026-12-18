"""Read-only Lightdash pilot on two synthetic hosts. No network or credentials."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import time
import unittest


spec = importlib.util.spec_from_file_location('review', Path(__file__).with_name('lightdash_review_journey.py'))
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
digest = review.digest
ROLE = ('allowed', 'restricted', 'denied', 'missing_attribute')


class Reader(review.Host):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reads = []
        self.grants = []
        self.modify = lambda value, case: None
        self.authorize = lambda grant: grant
        self.finish = lambda receipt: receipt
        self.desktop = 'codex'
        self.platform = 'darwin'

    def authorize_lightdash_validation(self, request):
        self.grants.append(request)
        self.plan = request
        if request['read_only'] is not True:
            raise AssertionError('write requested')
        targets = {}
        for key, asset in request['assets'].items():
            targets[key] = dict(origin='https://example.invalid', model_id='demo', document_id='private-copy',
                                revision='p1', destination=asset['destination'], private=True, model_revision_sha256='4'*64,
                                changes={name:[2] for name in asset['controls']})
        return self.authorize(dict(binding_sha256=digest(request), expires_at=int(time.time()) + 120,
                                   snapshot_sha256=digest('data-cut'), mode='rehearsal', platform=self.platform,
                                   desktop_host=self.desktop, targets=targets))

    def read_lightdash_validation_case(self, request):
        self.reads.append(deepcopy(request))
        role, state = request['role'], request['state']
        # Actual synthetic observations, calculated independently of the validation code.
        asset = self.proposal['files']['content']['assets'][0]
        filters = {}
        for rule in asset['filters']:
            ref = rule['targets'][request['tile_id']]
            if rule['default'].get('disabled') or ref is False:
                continue
            values = rule['default']['values']
            if request['control_id'] == rule['id']:
                values = {'change':[2], 'clear':[]}.get(state, values)
            filters[rule['id']] = dict(rule['default'], target_id=ref['target_id'], values=values)
        selected = filters.get('order', {}).get('values')
        rows = [[1, 250], [2, 500], [3, 725]] if role == 'allowed' else [[1, 250]] if role == 'restricted' else []
        rows = [r for r in rows if not selected or r[0] in selected]
        totals = [[None, sum(r[1] for r in rows)]] if rows else []
        data = dict(rows=rows, subtotals=deepcopy(totals), totals=totals, columns=['id', 'amount'], complete=True)
        render = dict(state='data' if rows else 'empty', clipped=False, unexpected_scroll=False,
                      layout=digest(request['tile_id']), marks=digest(rows), labels=digest('labels'),
                      formatting=digest('currency'), interactions=digest('detail'))
        capture = dict(binding_sha256=digest(request), snapshot_sha256=digest('data-cut'),
                       evidence_sha256=digest(['native observation', request]),
                       revision='r1' if request['side'] == 'lightdash' else 'p1',
                       document_id='d1' if request['side'] == 'lightdash' else 'private-copy',
                       subject_ref='synthetic-confidential-' + role, result=data, filters=filters, render=render)
        self.modify(capture, request)
        return capture

    def read_lightdash_validation_receipt(self, request):
        decisions = {k:dict(owner_ref='synthetic-confidential-reviewer', evidence_sha256=digest(k),
                            outcome='disabled' if v == 'excluded' else 'verified')
                     for k, v in self.plan['dispositions'].items()}
        return self.finish(dict(binding_sha256=digest(request), current=True, dispositions=decisions,
                                receipt_sha256=digest(['receipt', request])))


class Pilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        review.ReviewJourney.setUpClass()

    def setUp(self):
        self.j = review.ReviewJourney()
        self.addCleanup(self.j.doCleanups)

    def prepare(self, decision='accept', side='oa', **kwargs):
        current = self.j.prepare(coordinator='oaa' if side == 'oa' else 'dma', **kwargs)
        host = Reader(self.j.snapshot(current), decision)
        if decision:
            answer = self.j.actions(host, side)['lightdash_review_proposal']()
            self.assertEqual(answer['status'], review.base.chat.DECISIONS[decision])
        return host

    def run_check(self, host, expected, side='da', action='lightdash_validate_pilot'):
        result = self.j.actions(host, side)[action]()
        self.j.check_safe(result)
        self.assertIs(result['production_ready'], False)
        self.assertEqual(result['status'], expected, result)
        self.assertNotIn('private-copy', json.dumps(result))
        self.assertEqual('validation_sha256' in result, expected == 'rehearsal_matched')
        return result

    def test_one_review_then_read_only_validation_from_either_start(self):
        for side, peer in [('oa', 'da'), ('da', 'oa')]:
            original = self.prepare(side=side, control=dict(values=[1], singleValue=True))
            host = Reader(deepcopy(original.snapshot), ledger=json.loads(json.dumps(original.ledger)))
            ready = self.run_check(host, 'validation_available', peer, 'lightdash_validation_status')
            self.assertEqual((ready['cases'], ready['compared'], host.reads, host.grants), (32, 0, [], []))
            result = self.run_check(host, 'rehearsal_matched', peer)
            self.assertEqual((result['compared'], len(host.reads), len(host.grants)), (32, 64, 1))
            self.assertEqual({(r['role'], r['state'], r['tile_id'], r['side']) for r in host.reads},
                             {(a,b,c,d) for a in ROLE for b in ('default','change','clear','reset')
                              for c in ('t1','t2') for d in ('lightdash','omni')})
            self.assertEqual(len(host.ledger), 1)
            self.assertFalse(set(host.calls) - {'inspect', 'resume'})

    def test_prior_acceptance_and_separate_authorization_required(self):
        snap = self.j.snapshot(self.j.prepare(summary=True))
        limited = review.Host(snap)
        self.assertEqual(set(self.j.actions(limited)), {'lightdash_review_status', 'lightdash_resume_review',
                                                       'lightdash_review_proposal'})
        host = Reader(snap)
        self.assertEqual(self.run_check(host, 'review_required')['reason'], 'comparison_evidence_required')
        self.assertFalse(host.grants or host.reads)
        for decision in (None, 'reject', 'request_changes'):
            host = self.prepare(decision=decision)
            self.run_check(host, 'review_required')
            self.assertFalse(host.grants or host.reads)
        host = self.prepare()
        host.authorize = lambda grant: None
        self.run_check(host, 'authorization_required')
        self.assertFalse(host.reads)
        host.read_lightdash_validation_receipt = None
        self.run_check(host, 'host_required')
        self.assertEqual(len(host.grants), 1)

    def test_wrong_project_actor_route_and_other_workflows_are_inert(self):
        host = self.prepare()
        ctx = host.snapshot['evidence']['inputs'][0]
        for scripts in (review.journey.OAA, review.journey.DMA):
            setup = review.journey.load(scripts, 'accelerator_setup')
            for patch in [dict(method='importer'), dict(mode='refactor'), dict(mode='net-new'),
                          dict(mode='pre-migration-refactor'), dict(coordinator='unknown')] + [
                          dict(source_platform=k) for k in setup.SOURCES if k != 'lightdash']:
                self.assertEqual(setup.migration_review_actions(dict(ctx, **patch), host), {})
            actions = setup.migration_review_actions(dict(ctx, project_id='elsewhere'), host)
            self.assertEqual(actions['lightdash_validate_pilot']()['status'], 'review_required')
        host.snapshot['reviewer_ref'] = 'replacement'
        self.run_check(host, 'review_required')
        self.assertFalse(host.grants or host.reads)

    def test_private_target_and_control_scope(self):
        host = self.prepare(control=dict(values=[1], singleValue=True))
        for patch in (dict(private=False), dict(model_id='other'), dict(document_id=None), dict(destination='app'),
                      dict(origin='https://another.invalid'), dict(revision=''), dict(model_revision_sha256='9'*64)):
            def mutate(grant):
                grant['targets']['dashboard:d1'].update(patch)
                return grant
            host.authorize = mutate
            self.run_check(host, 'private_target_required')
        for changes in ({}, {'order':[1]}, {'order':[]}, {'order':[2,3]}):
            def change(grant):
                grant['targets']['dashboard:d1']['changes'] = changes
                return grant
            host.authorize = change
            self.run_check(host, 'control_required')
        self.assertFalse(host.reads)

    def test_stale_grant_and_stale_or_reused_captures(self):
        host = self.prepare()
        for update in [dict(expires_at=0), dict(binding_sha256='a'*64), dict(platform='unsupported'), dict(mode='unknown')]:
            host.authorize = lambda value: dict(value, **update)
            self.run_check(host, 'authorization_required')
        self.assertFalse(host.reads)
        host.authorize = lambda value: value
        for patch in [dict(binding_sha256='a'*64), dict(snapshot_sha256='c'*64),
                      dict(evidence_sha256='a'*64), dict(extra='synthetic-confidential')]:
            host.modify = lambda v,r: v.update(patch)
            self.run_check(host, 'evidence_required')
        host.modify = lambda v,r: v.update(revision='stale')
        self.run_check(host, 'review_changed')

    def test_access_and_incomplete_data(self):
        host = self.prepare()
        for role in ('denied', 'missing_attribute'):
            def leak(v, r):
                if r['role'] == role:
                    v['result']['totals'] = [[None, 1]]
            host.modify = leak
            self.run_check(host, 'access_difference')
        host.modify = lambda v,r: v.update(subject_ref='different')
        self.run_check(host, 'access_difference')
        host.modify = lambda v,r: v['result'].update(rows=[])
        self.run_check(host, 'access_difference')
        host.modify = lambda v,r: v['result'].update(complete=False)
        self.run_check(host, 'invalid_result')

    def test_numeric_and_render_differences_are_separate(self):
        host = self.prepare()
        for key in ('totals', 'subtotals', 'rows'):
            def change(v,r):
                if r['side'] == 'omni':
                    v['result'][key][0][1] += 1
            host.modify = change
            issue = self.run_check(host, 'data_difference')
            self.assertEqual(issue['at']['placement'], 1)
        for patch in (dict(clipped=True), dict(unexpected_scroll=True), dict(state='blank'),
                      dict(labels='f'*64), dict(marks='a'*64), dict(interactions='b'*64)):
            host.modify = lambda v,r: v['render'].update(patch) if r['side']=='omni' else None
            self.run_check(host, 'render_difference')

    def test_required_and_disabled_controls(self):
        for control, count in [(dict(required=True, values=[1]),24), (dict(disabled=True, values=[1]),8)]:
            host = self.prepare(control=control)
            self.assertEqual(self.run_check(host, 'rehearsal_matched')['cases'], count)
            self.assertNotIn('clear', {r['state'] for r in host.reads})

    def test_reset_and_exclusions_must_restore_original_results(self):
        host = self.prepare(control=dict(values=[1], tileTargets={'t2':False}))
        for state in ('reset', 'change'):
            def tamper(v,r):
                if r['state']==state and r['tile_id']=='t2':
                    v['result']['rows'][0][1] += 10
            host.modify = tamper
            self.run_check(host, 'filter_difference')
        host.modify = lambda v,r: v['filters'].clear()
        self.run_check(host, 'filter_difference')

    def test_new_ledger_decision_or_revoked_target_is_held(self):
        host = self.prepare()
        host.finish = lambda receipt: dict(receipt,current=False)
        self.run_check(host, 'evidence_required')
        host.finish = lambda receipt: dict(receipt, dispositions={})
        self.run_check(host, 'disposition_required')
        def revoke(receipt):
            host.ledger.clear()
            return receipt
        host.finish = revoke
        self.run_check(host, 'review_required')

    def test_fixed_null_rule_cannot_require_a_value_or_silently_change_operators(self):
        host = self.prepare(control=dict(operator='isNull', required=True, values=[]))
        self.assertEqual(self.run_check(host, 'rehearsal_matched')['cases'], 8)
        self.assertEqual(host.plan['assets']['dashboard:d1']['controls'], [])
        host.modify = lambda v, r: v['filters']['order'].update(operator='notNull')
        self.run_check(host, 'filter_difference')
        host.modify = lambda v, r: v['filters']['order'].update(settings={'unitOfTime':'week'})
        self.run_check(host, 'filter_difference')

    def test_required_totals_at_changed_values_even_when_both_omit_them(self):
        host = self.prepare(control=dict(values=[1]), table_options=dict(showResultsTotal=True, showSubtotals=True))
        for section in ('totals', 'subtotals'):
            def omit(value, case):
                if case['state'] == 'change':
                    value['result'][section] = []
            host.modify = omit
            failure = self.run_check(host, 'invalid_result')
            self.assertEqual(failure['at']['state'], 'change')

    def test_excluded_visual_stays_disabled_without_losing_data_or_access_checks(self):
        current = self.j.prepare(unsupported=True)
        proposal = review.route.lightdash_proposal(current)
        current['exclusions'] = {key:dict(owner='reviewer', reason='unsupported') for key in
                                 proposal['files']['content']['blockers']}
        host = Reader(self.j.snapshot(current))
        self.assertEqual(self.j.actions(host)['lightdash_review_proposal']()['status'], 'proposal_accepted')
        self.run_check(host, 'disposition_required')
        def disable(value, case):
            if case['side'] == 'omni':
                value['render'] = {'state':'disabled'}
        host.modify = disable
        self.run_check(host, 'rehearsal_matched')
        def leak(value, case):
            disable(value, case)
            if case['role']=='denied':
                value['result']['rows'] = [[1, 250]]
        host.modify = leak
        self.run_check(host, 'access_difference')

    def test_native_claim_requires_the_observed_platform(self):
        import sys
        host = self.prepare()
        host.platform = 'win32' if sys.platform != 'win32' else 'darwin'
        host.authorize = lambda grant: dict(grant, mode='native')
        self.run_check(host, 'authorization_required')
        self.assertFalse(host.reads)

    def test_host_failure_does_not_expose_data(self):
        host = self.prepare()
        def unavailable(v,r):
            raise ValueError('synthetic-confidential')
        host.modify = unavailable
        self.run_check(host, 'evidence_required')

    def test_sql_tiles_mixed_destination_and_desktop_bindings(self):
        host = self.prepare(sql=True, destination='multiple')
        for host.platform in ('darwin', 'win32'):
            for host.desktop in ('claude_code', 'codex', 'cursor'):
                result = self.run_check(host, 'rehearsal_matched')
                self.assertEqual((result['platform'], result['desktop_host'], result['compared']),
                                 (host.platform, host.desktop, 12))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', type=Path, required=True)
    review.journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[__file__], verbosity=2)
