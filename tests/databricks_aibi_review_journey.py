"""Paired offline AI/BI rehearsal with synthetic identities and a private form test double."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


journey = load('databricks_aibi_journey')
sample = load('test_databricks_aibi_content')
base = load('test_migration_chat_review')
proposal = journey.load(journey.OAA, 'databricks_aibi_proposal')
review = proposal.review
digest = review.digest
ACCOUNT = dict(account_id='workspace-b', origin='https://destination.invalid')
SUBJECT = 'synthetic-confidential-account'


class Host(base.Host):
    def __init__(self, snapshot, decision='accept', ledger=None):
        super().__init__('databricks_aibi', decision)
        self.snapshot = deepcopy(snapshot)
        self.proposal = self.snapshot['proposal']
        self.ledger = ledger if ledger is not None else {}
        self.lost = self.revoked = False

    def read_databricks_aibi_review(self):
        return deepcopy(self.snapshot)

    def qualify_migration_review(self, policy):
        self.scope = policy['scope']
        return dict(super().qualify_migration_review(policy), revoked=self.revoked)

    def verify_and_consume_migration_review(self, claim):
        proof = super().verify_and_consume_migration_review(claim)
        key = digest(claim['challenge']['scope'])
        self.ledger[key].update(reviewer_ref=claim['receipt']['reviewer_ref'], recorded_scope_sha256=key)
        if self.lost:
            raise TimeoutError('synthetic interruption')
        return proof


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        journey.Assessment.setUpClass()
        cls.model = journey.load(journey.DMA, 'databricks_aibi_model')
        cls.oa = journey.load(journey.OAA, 'accelerator_setup')
        cls.da = journey.load(journey.DMA, 'accelerator_setup')
        cls.peer = journey.load(journey.DMA, 'databricks_aibi_review')
        cls.converter = proposal.converter_sha256()

    def setUp(self):
        self.j = journey.Assessment()
        self.j.setUp()
        self.addCleanup(self.j.doCleanups)
        self.path = self.j.root / 'review.json'
        self.expires = int(time.time()) + 600

    def evidence(self, role='oaa', route='dashboard', *, missing=False, batch=None, dashboard_id='board'):
        j, options = self.j, {}
        inv = sample.sample_inventory(dashboard_id)
        if batch:
            inv = j.source.combine([inv, sample.sample_inventory('board-2')])
        context = j.context(role, route, inv, 'batch' if batch else 'selected')
        if batch:
            register = j.oa.register
            blank = j.root / (batch + '-blank.xlsx')
            register.create_workbook(inv, blank)
            headers, rows = register.excel.read(blank.read_bytes())
            updates = []
            for row in rows:
                item = dict(zip(headers, row))
                item.update({'Scope decision': 'Migrate' if item['Source ID'] == batch else 'Defer',
                             'Priority order': '1', 'Priority tier': 'Tier 1', 'Business owner': 'Owner'})
                updates.append(item)
            tracker = j.root / (batch + '-reviewed.xlsx')
            tracker.write_bytes(register.excel.build(updates, inv['instance']))
            preview = register.preview(inv, tracker)
            receipt = register.confirm(inv, tracker, None, preview['preview_sha256'], 'selected-batch')
            options = dict(tracker=tracker, config=None)
        else:
            receipt = j.oa.confirm_one(context, inv, dashboard_id, 'decision-1')
        name = batch or dashboard_id
        table = dict(name='activity', catalog_name='demo', schema_name='events', table_type='MANAGED',
                     table_id='t1', columns=[dict(name='region_code', type_text='string', nullable=False)])
        evidence = dict(asset_id=name, dataset_id='activity', dataset_sha256=digest(inv['assets'][0]['datasets'][0]),
                        tables=[table], grain='event', timezone='UTC', nulls='preserve', parameters=[], joins=[],
                        fields=[dict(id='region', kind='dimension', expression='region_code',
                                     data_type='string', aggregation='none')],
                        access=dict(mode='viewer', identity='role-a', audience=['team-a'], row_filters=[], masks=[]))
        semantic = dict(schema='databricks-aibi-semantic.v1', instance=inv['instance'],
                        inventory_sha256=digest(inv), datasets=[evidence])
        target = dict(schema='omni-model-snapshot.v1', model_id='model', revision='r1',
                      revision_sha256=digest('r1'), definitions=[], access=[], **ACCOUNT)
        inputs = context, inv, semantic, target, receipt
        initial = j.oa.wave(*inputs, **options)
        report = j.da.review(digest(initial), *inputs, **options)
        for row in report['mappings']:
            kind = row['kind']
            item = dict(source_id=row['source_id'], target_id='omni.' + row['source_id'], kind=kind,
                        definition=row['definition'], scope='shared', evidence_sha256=digest('evidence'))
            if kind == 'access':
                item['checks'] = {}
                for case in self.model._CASES[kind]:
                    if missing and case == 'denied':
                        continue
                    count = 0 if case in ('denied', 'missing_attribute') else 3
                    check = dict(source_sha256=digest(case), target_sha256=digest(case), source_rows=count,
                                 target_rows=count, ran=True, passed=True, subject='role-' + case)
                    check['scope_sha256'] = self.model.comparison_scope(initial, target, item, case, check)
                    item['checks'][case] = check
            target['access' if kind == 'access' else 'definitions'].append(item)
        wave = j.oa.wave(*inputs, **options)
        pin = digest(wave)
        report = j.da.review(pin, *inputs, **options)
        if not missing:
            self.assertEqual(report['blockers'], [])
        header = dict(wave_sha256=pin, coverage='complete', **ACCOUNT)
        destination = route if route != 'both' else 'app'
        doc = dict(asset_type='dashboard', asset_id=name, destination=destination, draft_id=None,
                   folder_id='f1', owner_id='owner-a', document_id=None, absence_sha256=digest('empty'))
        live = dict(header, schema='databricks-aibi-live.v1', documents=[doc])
        publication = dict(header, schema='databricks-aibi-publication.v1', documents=[])
        if route == 'both':
            options.update(destinations={name: destination})
        return dict(inputs=inputs, wave_sha256=pin, report=report, report_sha256=digest(report),
                    live=live, publication=publication, **options, **ACCOUNT)

    def save(self, current, *, path=None, expected='ready_to_review'):
        path = path or self.path
        p = proposal.build(current, self.converter)
        self.assertEqual(p['status'], expected, [i['feature'] for i in p['files']['content']['items']
                                               if i['status'] == 'blocked'] + p['files']['drift']['blockers'])
        pin = review.save(path, current, p, digest(p), self.converter, SUBJECT, self.expires)
        snap = dict(state='current', revoked=False, checkpoint_sha256=pin, expires_at=self.expires,
                    reviewer_ref=SUBJECT, evidence=current, proposal=p, proposal_sha256=digest(p),
                    converter_sha256=self.converter, **ACCOUNT)
        return snap, self.peer.reopen(path, pin, current['inputs'][0])

    def call(self, entry, host, active, name='review_proposal'):
        actions = entry.migration_review_actions(active, host)
        self.assertEqual(set(actions), {'databricks_aibi_' + x for x in review.ACTIONS})
        result = actions['databricks_aibi_' + name]()
        for key in ('production_ready', 'authorizes_read', 'authorizes_write', 'execution_performed',
                    'migration_accepted', 'target_write_authority', 'package_verified'):
            self.assertIs(result[key], False)
        self.assertEqual(result['native_validation'], 'not_run')
        self.assertTrue(result['next_step'])
        for marker in (SUBJECT, 'region_code', 'workspace-b', 'synthetic interruption', 'revoked'):
            self.assertNotIn(marker, json.dumps(result))
        return result

    def test_both_coordinators_and_all_routes(self):
        for role, route, start, other in [('oaa', 'app', self.oa, self.da), ('dma', 'dashboard', self.da, self.oa),
                                          ('dma', 'both', self.da, self.oa)]:
            with self.subTest(role=role, route=route):
                current = self.evidence(role, route)
                snap, active = self.save(current, path=self.path.with_name(role + route + '.json'))
                self.assertEqual(snap['proposal']['bindings']['coordinator'], role)
                self.assertNotIn('region_code', json.dumps(snap['proposal']))
                host = Host(snap)
                self.assertEqual(self.call(start, host, active, 'review_status')['status'], 'ready_to_review')
                self.assertEqual(host.calls, ['inspect'])
                first = self.call(start, host, active)
                self.assertEqual(first['status'], 'proposal_accepted')
                second = self.call(other, host, active, 'resume_review')
                self.assertEqual(second['review_status'], first['status'])
                self.assertEqual(second['receipt_sha256'], first['receipt_sha256'])
                self.assertEqual(host.calls.count('consume'), 1)

    def test_every_decision_recovers_after_lost_response_without_resubmission(self):
        snap, active = self.save(self.evidence())
        for decision, status in base.chat.DECISIONS.items():
            host = Host(snap, decision)
            host.lost = True
            result = self.call(self.oa, host, active)
            self.assertEqual(result['reason'], 'reconcile_review_with_host')
            restarted = Host(snap, ledger=host.ledger)
            resumed = self.call(self.da, restarted, active, 'resume_review')
            self.assertEqual(resumed['review_status'], status)
            again = self.call(self.oa, restarted, active)
            self.assertEqual(again['review_status'], status)
            self.assertEqual(resumed['receipt_sha256'], again['receipt_sha256'])
            self.assertFalse({'present', 'consume'} & set(restarted.calls))

    def test_renewal_does_not_reopen_rejected_proposal(self):
        current = self.evidence()
        snap, active = self.save(current)
        host = Host(snap, 'reject')
        self.assertEqual(self.call(self.da, host, active)['status'], 'proposal_rejected')
        self.expires += 300
        renewed, active = self.save(current, path=self.j.root / 'renewal.json')
        other = Host(renewed, ledger=host.ledger)
        self.assertEqual(self.call(self.oa, other, active)['review_status'], 'proposal_rejected')
        self.assertNotIn('present', other.calls)

    def test_no_private_form_or_session_preserves_recap_and_one_next_step(self):
        snap, active = self.save(self.evidence())
        for state in ('sign_in_required', 'private_form_unavailable', 'assignment_required', 'review_in_progress'):
            host = Host(dict(snap, state=state))
            result = self.call(self.da, host, active)
            self.assertEqual((result['reason'], result['next_step']), (state, review.STEPS[state]))
            self.assertEqual(result['summary']['dashboards'], 1)
            self.assertGreater(result['summary']['approximation'], 0)
            self.assertEqual(host.calls, [])
        self.assertEqual(self.call(self.oa, object(), active)['reason'], 'authenticated_review_unavailable')
        reopened = review.reopen(self.path, snap['checkpoint_sha256'], snap['evidence']['inputs'][0])
        self.assertEqual(self.call(self.oa, Host(snap), reopened)['status'], 'proposal_accepted')

    def test_only_confirmed_scope_mounts_actions(self):
        snap, active = self.save(self.evidence())
        host = Host(snap)
        for entry in (self.oa, self.da):
            self.assertEqual(entry.migration_review_actions(snap['evidence']['inputs'][0], host), {})
            for key, val in dict(method='importer', mode='net-new', source_version='published',
                                 coordinator='another', treatment='redesign', destination='other',
                                 selection=None, source_platform='databricks', scope_sha256='',
                                 target_write_authority=True).items():
                self.assertEqual(entry.migration_review_actions(dict(active, **{key: val}), host), {})
            self.assertEqual(entry.migration_review_actions(dict(active, mode='refactor'), host), {})
        self.assertFalse(host.calls)

    def test_wrong_account_reviewer_installation_and_expired_or_revoked_grant(self):
        snap, active = self.save(self.evidence())
        for key, val in dict(account_id='different', reviewer_ref='other', origin='https://other.invalid',
                             expires_at=0, revoked=True, proposal_sha256='0'*64, checkpoint_sha256='1'*64,
                             converter_sha256='2'*64, state='unknown').items():
            host = Host(dict(snap, **{key: val}))
            self.assertEqual(self.call(self.oa, host, active)['status'], 'review_pending')
            self.assertFalse(host.calls)
        for key, val in dict(mode='refactor', coordinator='dma', instance='workspace-c',
                             engagement_id='different', destination='app', model_id='another').items():
            with self.assertRaises(ValueError):
                self.peer.reopen(self.path, snap['checkpoint_sha256'], dict(snap['evidence']['inputs'][0], **{key: val}))

    def test_access_observations_cannot_follow_model_to_another_account(self):
        current = self.evidence()
        for key, val in dict(account_id='other', origin='https://other.invalid').items():
            args = deepcopy(current['inputs'])
            args[3][key] = val
            report = self.j.da.review(digest(self.j.oa.wave(*args)), *args)
            self.assertTrue(any(b.startswith('access_comparison_required') for b in report['blockers']))

    def test_converter_requalification_including_recovery(self):
        snap, active = self.save(self.evidence())
        host = Host(snap)
        self.call(self.da, host, active)
        host.revoked = True
        result = self.call(self.oa, host, active, 'resume_review')
        self.assertEqual(result['reason'], 'converter_review_unavailable')
        self.assertNotIn('review_status', result)
        with patch.object(proposal, 'converter_sha256', side_effect=[self.converter, '0'*64]):
            with self.assertRaises(ValueError):
                proposal.build(snap['evidence'], self.converter)

    def test_cannot_replay_event_for_different_reviewer_or_proposal(self):
        snap, active = self.save(self.evidence())
        host = Host(snap)
        self.call(self.oa, host, active)
        for key, val in dict(reviewer_ref='other', proposal_sha256='3'*64, recorded_scope_sha256='4'*64).items():
            ledger = deepcopy(host.ledger)
            next(iter(ledger.values()))[key] = val
            other = Host(snap, ledger=ledger)
            self.assertEqual(self.call(self.da, other, active)['reason'], 'reconcile_host_receipt')
            self.assertNotIn('present', other.calls)

    def test_assignment_or_target_changes_while_form_open(self):
        snap, active = self.save(self.evidence())
        for key in ('draft', 'account', 'revocation'):
            host = Host(snap)
            present = host.present_migration_review

            def change(challenge, p):
                if key == 'draft':
                    host.snapshot['evidence']['live']['documents'][0]['draft_id'] = 'outside'
                elif key == 'account':
                    host.snapshot['account_id'] = 'other'
                else:
                    host.revoked = True
                return present(challenge, p)

            host.present_migration_review = change
            self.assertEqual(self.call(self.da, host, active)['status'], 'review_pending')
            self.assertNotIn('consume', host.calls)

    def test_model_source_receipt_and_destination_changes_hold(self):
        snap, active = self.save(self.evidence(route='both'))
        for field, value in enumerate(('instance', 'revision', 'datasets', 'revision', 'confirmation_ref')):
            host = Host(snap)
            host.snapshot['evidence']['inputs'][field][value] = 'different'
            self.assertEqual(self.call(self.da, host, active)['status'], 'review_pending')
            self.assertNotIn('present', host.calls)
        for key in ('report', 'live', 'publication'):
            host = Host(snap)
            host.snapshot['evidence'][key]['wave_sha256'] = 'e'*64
            self.assertEqual(self.call(self.da, host, active)['status'], 'review_pending')
        for routes in (None, {}, {'board': 'dashboard'}):
            with self.assertRaises(ValueError):
                proposal.build(dict(snap['evidence'], destinations=routes), self.converter)

    def test_tampered_proposal_and_changed_checkpoint_remain_held(self):
        snap, active = self.save(self.evidence())
        host = Host(snap)
        host.proposal['files']['content']['items'].pop()
        host.snapshot['proposal_sha256'] = digest(host.proposal)
        self.assertEqual(self.call(self.da, host, active)['status'], 'review_pending')
        self.assertFalse(host.calls)
        with self.assertRaises((FileExistsError, ValueError)):
            self.save(snap['evidence'])
        with self.assertRaises(ValueError):
            review.reopen(self.path, 'e'*64, snap['evidence']['inputs'][0])
        changed = deepcopy(active)
        changed['review_checkpoint']['summary']['direct'] += 1
        self.assertEqual(self.call(self.da, Host(snap), changed)['status'], 'review_pending')

    def test_access_gap_and_draft_hold_even_with_an_authenticated_host(self):
        for reason in ('resolve_model_gaps', 'preserve_analyst_changes'):
            current = self.evidence(missing=reason == 'resolve_model_gaps')
            if reason == 'preserve_analyst_changes':
                current['live']['documents'][0]['draft_id'] = 'outside'
            snap, active = self.save(current, path=self.path.with_name(reason + '.json'), expected=reason)
            host = Host(snap)
            self.assertEqual(self.call(self.oa, host, active)['reason'], reason)
            self.assertFalse(host.calls)

    def test_exclusions_require_exact_approved_owner_decision(self):
        current = self.evidence()
        p = proposal.build(current, self.converter)
        note = next(r for r in p['files']['content']['items'] if r['excludable'])
        exclusions = {note['id']: dict(owner='owner-a', reason='Omit the static note.')}
        current['exclusions'] = exclusions
        with self.assertRaises(ValueError):
            proposal.build(current, self.converter)
        current['approved_exclusions_sha256'] = review.exclusion_scope(p, exclusions)
        snap, active = self.save(current)
        self.assertEqual(self.call(self.oa, Host(snap), active)['summary']['excluded'], 1)
        exclusions[note['id']]['owner'] = 'other'
        with self.assertRaises(ValueError):
            proposal.build(current, self.converter)
        item = next(r for r in p['files']['content']['items'] if r['feature'] == 'access')
        current['exclusions'] = {item['id']: dict(owner='owner-a', reason='Review later.')}
        with self.assertRaises(ValueError):
            review.exclusion_scope(p, current['exclusions'])

    def test_batch_log_and_changed_selection_on_same_inventory(self):
        current = self.evidence('dma', batch='board')
        snap, active = self.save(current)
        pins = review.log_batch(self.j.root, current, snap['proposal'], actor='lead', at='2026-04-01T01:00:00Z')
        self.assertEqual(len(pins), 1)
        self.assertEqual(self.call(self.da, Host(snap), active)['status'], 'proposal_accepted')
        other = self.evidence('dma', batch='board-2')
        self.assertEqual(current['inputs'][0], other['inputs'][0])
        self.assertNotEqual(current['wave_sha256'], other['wave_sha256'])
        replaced, _ = self.save(other, path=self.path.with_name('other.json'))
        self.assertEqual(self.call(self.oa, Host(replaced), active)['status'], 'review_pending')
        self.assertEqual(self.call(self.oa, Host(dict(snap, evidence=other)), active)['status'], 'review_pending')

    def test_no_cli_network_or_target_operation(self):
        with patch('socket.socket.connect', side_effect=AssertionError('network')) as connect, \
                patch('subprocess.Popen', side_effect=AssertionError('process')) as process:
            snap, active = self.save(self.evidence())
            self.assertEqual(self.call(self.da, Host(snap), active)['status'], 'proposal_accepted')
            connect.assert_not_called()
            process.assert_not_called()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', required=True, type=Path)
    journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
