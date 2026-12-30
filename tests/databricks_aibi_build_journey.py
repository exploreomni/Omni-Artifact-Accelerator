"""Paired private authoring, comparison and recovery using an isolated synthetic host."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest


_spec = importlib.util.spec_from_file_location('validation_fixture',
                                              Path(__file__).with_name('databricks_aibi_validation_journey.py'))
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)
build = v.journey.load(v.journey.OAA, 'databricks_aibi_build')
digest, bound = v.digest, v.bound


def metadata(current):
    doc, = current['live']['documents']
    before = dict(schema=build.readback.SCHEMA, wave_sha256=current['wave_sha256'],
                  asset_id=v.BOARD, owner_id=doc['owner_id'], folder_id=doc['folder_id'],
                  document_id=doc['document_id'], destination=doc['destination'], draft_id=None, private=True,
                  revision=doc.get('revision'), absence_sha256=doc.get('absence_sha256'), model_id='model',
                  model_revision='r1', model_revision_sha256=digest('r1'), **v.prior.ACCOUNT)
    return dict(before, workbook_model_id='book' if doc['document_id'] else None,
                drift_sha256=build.readback.drift(doc) if doc['document_id'] else None,
                content_sha256=digest('previous body') if doc['document_id'] else None)


def pilot(difference):
    return dict(mode='rehearsal', restored=True, read_only=True, issues=int(difference),
                outcome='failed' if difference else 'matched', checked=1 if difference else 10, queries=4,
                run_sha256=digest(['control', difference]), evidence_sha256=digest(['proof', difference]),
                scope_sha256=digest('comparison'))


class Host(v.Host):
    def __init__(self, snap):
        super().__init__(snap)
        self.before = metadata(snap['evidence'])
        self.live = deepcopy(self.before)
        self.source = dict(instance='workspace-a', dashboard_id=v.BOARD, revision='draft-1',
                           normalized_sha256=self.asset['normalized_sha256'])
        self.actions, self.submitted, self.changes = [], [], {}
        self.actor = 'author'
        self.approved = True
        self.observed = 0
        self.candidate = dict(schema='databricks-aibi-candidate.v1', asset_id=v.BOARD, project_id='project',
                              document_id=self.before['document_id'] or 'new-doc',
                              wave_sha256=snap['evidence']['wave_sha256'], proposal_sha256=snap['proposal_sha256'],
                              destination=self.before['destination'], source_sha256=self.asset['source_sha256'],
                              source_revision='draft-1', qa_verified=False, content_sha256=digest('frozen'),
                              **build.access.pilot.OFFLINE, **{k: digest(k) for k in build.PINS})

    def describe_databricks_aibi_build(self, req):
        return bound(req, mode=self.mode, asset_id=v.BOARD, actor=self.actor, before=deepcopy(self.before),
                     choice_sha256=digest('surface'), rollback_sha256=digest('wrong') if self.fault == 'backup'
                     else self.before['content_sha256'] or digest('retention'))

    def verify_databricks_aibi_candidate(self, req):
        return bound(req, **dict(self.candidate, qa_verified=req['release']))

    def verify_databricks_aibi_pilot(self, req):
        if self.fault == 'pilot':
            return bound(req, scope_sha256=digest('unqualified'))
        scope = digest({k: v for k, v in req.items() if k != 'nonce'})
        difference = pilot(self.fault != 'no_difference')
        if self.fault == 'wrong_scope':
            difference['scope_sha256'] = digest('other scope')
        proof = dict(revisions_sha256=digest('revisions'), captures=[digest('source'), digest('target')],
                     differences=['control_difference' if self.fault == 'wrong_reason' else 'row_difference'])
        if self.fault != 'wrong_evidence':
            difference['evidence_sha256'] = digest([proof['revisions_sha256'], proof['captures'], proof['differences']])
        negative = digest([scope, digest(difference), proof])
        return bound(req, current=True, revoked=False, expires_at=int(time.time()) + 200,
                     scope_sha256=digest({k: v for k, v in req.items() if k != 'nonce'}), verification_sha256=digest('verified'),
                     negative_control_sha256=negative, negative_control=proof, cases=10, match=pilot(False),
                     difference=difference)

    def authorize_databricks_aibi_change(self, req):
        self.actions.append(req['operation'])
        if self.fault == 'change_after_approval' and req['operation'] != 'read_state':
            self.live['revision'] = 'newer'
        return bound(req, actor=self.actor, approved=self.approved or req['operation'] == 'read_state',
                     revoked=False, expires_at=int(time.time()) + 180, scope_sha256=digest({k: v for k, v in req.items() if k != 'nonce'}),
                     approval_sha256=digest(['event', req]))

    def verify_databricks_aibi_change(self, req):
        revoked = self.fault == 'revoked' and bool(self.changes) and req['operation'] != 'read_state'
        return bound(req, current=not revoked, revoked=revoked)

    def read_databricks_aibi_build_state(self, req):
        assert req['operation'] == 'read_state'
        self.observed += 1
        return bound(req, target=deepcopy(self.live), source=deepcopy(self.source))

    def read_databricks_aibi_change(self, req):
        return bound(req, **deepcopy(self.changes.get(req['operation'], {'state': 'absent'})))

    def reserve_databricks_aibi_change(self, req):
        operation = req['operation']
        if operation in self.changes:
            raise ValueError('already reserved')
        self.changes[operation] = dict(state='reserved')
        if self.fault == 'lost_reservation':
            raise TimeoutError()
        return bound(req, state='reserved', reservation_sha256=digest(req))

    def perform_databricks_aibi_private(self, req):
        raise AssertionError('live method unavailable in this fixture')

    def rehearse_databricks_aibi_private(self, req):
        op = req['operation']
        assert op in ('update_private', 'create_private', 'restore_private') and req['mode'] == 'rehearsal'
        assert req['expected_sha256'] == digest(self.live)
        self.submitted.append(op)
        event = {k: req[k] for k in ('slot_sha256', 'change_sha256', 'mode', 'operation', 'approval_sha256',
                                     'reservation_sha256')}
        if op == 'restore_private':
            event['prior'] = deepcopy(self.live)
            assert req['content_sha256'] == req['rollback_sha256'] == self.before['content_sha256']
            self.live = dict(self.before, revision='r3', content_sha256=req['content_sha256'])
        else:
            self.live.update(revision='r2', document_id=self.live['document_id'] or 'new-doc',
                             workbook_model_id='book', absence_sha256=None, drift_sha256=digest('updated items'),
                             content_sha256=req['content_sha256'])
        event.update(state='applied', transport_sha256=digest(req), after_sha256=digest(self.live))
        self.changes[op] = event
        if self.fault == 'lost_write':
            raise TimeoutError()
        if self.fault == 'concurrent':
            self.live['owner_id'] = 'another-owner'
        return bound(req, transport_sha256=digest(req))

    def confirm_databricks_aibi_change(self, req):
        event = self.changes[req['operation']]
        assert req['event_sha256'] == digest(event) and req['observed_sha256'] == digest(self.live)
        event['state'] = 'verified'
        if self.fault == 'lost_confirmation':
            raise TimeoutError()
        return bound(req, state='verified')

    def read_databricks_aibi_validation_receipt(self, req):
        if hasattr(self, 'private_scope') and req['scope_sha256'] == self.private_scope:
            return bound(req, state='recorded', receipt=self.private_qa)
        if self.saved['state'] == 'recorded' and self.saved['receipt']['scope_sha256'] != req['scope_sha256']:
            return bound(req, state='absent')
        return super().read_databricks_aibi_validation_receipt(req)

    def inspect_databricks_aibi_candidate_qa(self, req):
        result = dict(private=self.live, revoked=False, current=True, expires_at=self.snapshot['expires_at'],
                      assignment_sha256=digest('qa'), reviewer='author' if self.fault == 'self' else 'independent')
        if req['published']:
            result.update(publication=dict(change_sha256=req['change_sha256'], private_sha256=digest(self.live),
                                           approval_sha256=digest('publish'), publication_sha256=digest('release'),
                                           candidate_qa_sha256=digest(self.private_qa),
                                           target=dict(self.live, workbook_model_id='book-new', revision='r4')))
        return bound(req, **result)


class Authoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        v.prior.Review.setUpClass()

    def start(self, owner='oaa', surface='dashboard', initial=False, accepted=True):
        self.j = v.prior.Review()
        self.j.setUp()
        self.addCleanup(self.j.doCleanups)
        current = self.j.evidence(owner, surface, dashboard_id=v.BOARD)
        if not initial:
            v.existing(current)
        snap, self.active = self.j.save(current)
        self.host = Host(snap)
        if accepted:
            review = v.prior.review.actions(self.active, self.host)
            self.assertEqual(review['databricks_aibi_review_proposal']()['status'], 'proposal_accepted')
        return self.host

    def check(self, expected, action='build_private', peer=False):
        entry = self.j.da if peer else self.j.oa
        actions = entry.migration_review_actions(self.active, self.host)
        result = actions['databricks_aibi_' + action]()
        self.assertEqual(result['status'], expected, result)
        for key in ('target_write_authority', 'production_ready', 'authorizes_write', 'migration_accepted',
                    'publication_authorized', 'schedule_authorized', 'model_promotion_authorized'):
            self.assertIs(result[key], False)
        for marker in ('workspace-a', 'workspace-b', v.BOARD, 'new-doc', 'author-a', 'region_code'):
            self.assertNotIn(marker, json.dumps(result))
        return result

    def test_both_entries_and_destinations_and_no_implicit_write(self):
        for owner, surface, dest in [('dma', 'app', 'app'), ('oaa', 'dashboard', 'dashboard'),
                                     ('dma', 'both', 'app')]:
            with self.subTest(owner=owner, surface=surface):
                h = self.start(owner, surface, initial=True)
                self.assertEqual(self.check('rehearsal_ready', 'build_status')['destination'], dest)
                self.check('no_change', 'resume_build')
                self.assertFalse(h.actions or h.observed or h.submitted)
                result = self.check('rehearsal_checked', peer=owner == 'dma')
                self.assertEqual(result['destination'], dest)
                again = self.check('rehearsal_checked', 'resume_build', peer=owner != 'dma')
                self.assertEqual(again['receipt_sha256'], result['receipt_sha256'])
                self.check('rehearsal_checked')
                self.assertEqual(h.submitted, ['create_private'])
                self.assertEqual(h.calls.count('consume'), 1)
                self.assertEqual(h.actions.count('create_private'), 1)

    def test_new_document_is_retained_without_deletion(self):
        h = self.start(initial=True)
        self.check('rehearsal_checked')
        self.check('retained', 'restore_private', peer=True)
        self.assertEqual(h.submitted, ['create_private'])
        self.assertNotIn('restore_private', h.actions)

    def test_unchanged_payload_and_mismatched_backup_never_reach_the_writer(self):
        for surface in ('dashboard', 'app'):
            h = self.start(surface=surface)
            h.candidate['content_sha256'] = h.before['content_sha256']
            self.check('already_matches', peer=True)
            self.assertFalse(h.actions or h.submitted)
            h = self.start(surface=surface)
            h.fault = 'backup'
            self.check('candidate_required')
            self.assertFalse(h.actions or h.submitted)

    def test_rollback_requires_new_approval_and_verified_readback(self):
        h = self.start()
        self.check('rehearsal_checked')
        h.approved = False
        self.check('permission_required', 'restore_private')
        h.approved = True
        self.check('rehearsal_restored', 'restore_private', peer=True)
        self.check('rehearsal_restored', 'resume_build')
        self.assertEqual(h.live, dict(h.before, revision='r3'))
        self.assertEqual(h.submitted, ['update_private', 'restore_private'])

    def test_analyst_edit_stops_repeat_and_restore(self):
        h = self.start()
        self.check('rehearsal_checked')
        h.live['content_sha256'] = digest('analyst change')
        changed = deepcopy(h.live)
        self.check('target_changed')
        self.check('target_changed', 'restore_private', peer=True)
        self.assertEqual(h.live, changed)
        self.assertEqual(h.submitted, ['update_private'])

    def test_draft_account_owner_model_and_source_changes_stop_before_write(self):
        for key in ('draft_id', 'origin', 'account_id', 'owner_id', 'model_revision', 'workbook_model_id'):
            with self.subTest(field=key):
                h = self.start()
                h.live[key] = 'changed'
                self.check('target_changed')
                self.assertFalse(h.submitted)
        h = self.start()
        h.source['revision'] = 'different'
        self.check('source_changed')
        self.assertFalse(h.submitted)

    def test_lost_write_or_confirmation_recovered_on_peer(self):
        for fault in ('lost_write', 'lost_confirmation'):
            h = self.start()
            h.fault = fault
            self.check('change_pending')
            h.fault = None
            self.assertTrue(self.check('rehearsal_checked', 'resume_build', peer=True)['recovered'])
            self.assertEqual(h.submitted, ['update_private'])

    def test_pending_reservation_never_retried(self):
        for fault in ('revoked', 'lost_reservation'):
            h = self.start()
            h.fault = fault
            self.check('change_pending')
            self.check('change_pending', peer=True)
            self.assertFalse(h.submitted)
            self.assertEqual(h.actions.count('update_private'), 1)

    def test_rehearsal_or_incomplete_control_cannot_qualify_a_live_write(self):
        for mode, fault in [('connected', None), ('rehearsal', 'pilot'), ('rehearsal', 'no_difference'),
                            ('rehearsal', 'wrong_scope'), ('rehearsal', 'wrong_reason'), ('rehearsal', 'wrong_evidence')]:
            h = self.start()
            h.mode, h.fault = mode, fault
            self.check('pilot_required', 'build_status')
            self.check('pilot_required')
            self.assertFalse(h.actions)
            self.assertFalse(h.submitted)
            self.assertNotIn('update_private', h.actions)

    def test_review_and_write_are_independent(self):
        h = self.start(accepted=False)
        self.check('review_required')
        self.assertFalse(h.actions)
        h = self.start()
        h.approved = False
        self.check('permission_required')
        self.assertFalse(h.submitted)

    def test_asset_and_package_changes_stop_before_reservation(self):
        h = self.start()
        h.candidate['destination'] = 'app'
        self.check('candidate_required')
        self.assertFalse(h.actions)
        h = self.start()
        h.fault = 'change_after_approval'
        self.check('target_changed')
        self.assertFalse(h.changes or h.submitted)

    def test_readback_must_match_even_after_acknowledgement(self):
        h = self.start()
        h.fault = 'concurrent'
        self.check('target_changed')
        self.assertEqual(h.submitted, ['update_private'])
        self.assertEqual(h.changes['update_private']['state'], 'applied')

    def test_qa_matrix_bound_to_new_private_candidate(self):
        h = self.start(initial=True)
        self.check('rehearsal_checked')
        h.fault = 'self'
        self.check('review_required', 'check_candidate')
        self.assertFalse(h.views)
        h.fault = None
        matched = self.check('rehearsal_matched', 'check_candidate', peer=True)
        self.assertEqual(matched['checked'], 10)
        self.assertEqual(len(h.views), 20)
        self.assertEqual(h.target['document_id'], 'new-doc')
        self.check('historical_comparison', 'check_candidate')
        self.assertEqual(len(h.views), 20)
        self.assertEqual(h.submitted, ['create_private'])

    def test_qa_finds_deliberate_discrepancy(self):
        h = self.start()
        self.check('rehearsal_checked')
        h.fault = 'data'
        self.check('rehearsal_failed', 'check_candidate')
        self.assertEqual(h.submitted, ['update_private'])

    def test_post_publication_checks_new_workbook_and_never_publishes(self):
        h = self.start()
        self.check('rehearsal_checked')
        self.check('rehearsal_matched', 'check_candidate')
        h.private_qa = deepcopy(h.saved['receipt'])
        h.private_scope = h.private_qa['scope_sha256']
        self.check('rehearsal_matched', 'recheck_publication')
        self.assertEqual(h.target['workbook_model_id'], 'book-new')
        self.assertEqual(h.submitted, ['update_private'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', required=True, type=Path)
    v.journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
