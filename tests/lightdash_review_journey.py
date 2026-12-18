"""Cross-accelerator content and private review rehearsal. The host and its ledger are synthetic."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


journey = load('lightdash_journey')
base = load('test_migration_chat_review')
route = journey.load(journey.OAA, 'migration_route')
digest = base.chat.digest
SUBJECT = 'synthetic-confidential-account'


class Host(base.Host):
    def __init__(self, snapshot, decision='accept', ledger=None):
        super().__init__(decision=decision)
        self.snapshot = snapshot
        self.proposal = snapshot['proposal']
        self.ledger = ledger if ledger is not None else {}
        self.lost_ack = False

    def read_lightdash_review(self):
        return deepcopy(self.snapshot)

    def qualify_migration_review(self, policy):
        self.scope = policy['scope']
        return super().qualify_migration_review(policy)

    def verify_and_consume_migration_review(self, claim):
        proof = super().verify_and_consume_migration_review(claim)
        key = digest(claim['challenge']['scope'])
        self.ledger[key].update(reviewer_ref=claim['receipt']['reviewer_ref'], recorded_scope_sha256=key)
        if self.lost_ack:
            raise TimeoutError('synthetic-confidential')
        return proof


class ReviewJourney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        journey.Journey.setUpClass()

    def prepare(self, coordinator='oaa', destination='dashboard', *, denied=False, unsupported=False,
                sql=False, alert=False, summary=False, control=None, joined=None, table_options=None):
        j = journey.Journey()
        j.setUp()
        self.addCleanup(j.doCleanups)
        j.context.update(coordinator=coordinator, destination=destination)
        if sql:
            query = dict(uuid='sq1', name='By month', slug='trend', spaceSlug='main', chartKind='bar',
                         sql='select month, amount from private_sales')
            j.raw['sqlCharts'] = [query]
            j.raw['dashboards'][0]['tiles'].append(dict(uuid='t3', type='sql_chart', properties={'savedSqlUuid':'sq1'}))
            j.sem['sql_charts'] = {'sq1': dict(explore='orders', sql_sha256=digest(query['sql']),
                                                 content_sha256=digest(query))}
        if joined is not None:
            explore = j.sem['explores'][0]
            shop = dict(name='shops', sqlTable='analytics.shops', primaryKey=['id'], metrics={},
                        dimensions={k: dict(table='shops', name=k, type='string', sql=k) for k in ('region', 'id')})
            explore['tables']['shops'] = shop
            explore['joinedTables'] = [dict(table='shops', relationship='many-to-one', sqlOn='orders.id = shops.id')]
            ref = dict(tableName='shops', fieldId=joined)
            rule = dict(target=ref, operator='equals', values=['east'])
            j.raw['dashboards'][0]['filters'] = dict(dimensions=[dict(rule, id='region')])
            j.raw['charts'][0]['metricQuery'].update(filters=dict(dimensions={'and':[rule]}),
                                                     sorts=[dict(ref, descending=False)])
        if control is not None:
            rule = dict(id='order', operator='equals', target=dict(tableName='orders', fieldId='orders_id'))
            j.raw['dashboards'][0]['filters'] = dict(dimensions=[dict(rule, **control)])
        if table_options:
            j.raw['charts'][0]['chartConfig']['config'] = table_options
        if alert:
            j.raw['dashboards'][0]['alerts'] = ['weekly']
        if unsupported:
            j.raw['charts'][0]['chartConfig']['type'] = 'privatePlugin'
        j.inv = j.source.capture(j.raw)
        j.receipt = j.oa.confirm_one(j.context, j.inv, 'dashboard', 'd1', 'owner-message')
        initial, report, _ = j.handoff()

        def comparison(item, case):
            subject = 'synthetic-confidential-' + case
            observed = {'allowed':[1, 2], 'restricted':[1], 'rows':[1, 2]}.get(case, [])
            pin = digest([item['source_id'], case, observed])
            result = dict(source_sha256=pin, target_sha256=pin)
            if not summary:
                result.update(case=case, ran=True, passed=True, status='passed',
                              source_subject=subject, target_subject=subject,
                              expected_rows=len(observed), source_rows=len(observed), target_rows=len(observed))
                result['scope_sha256'] = j.oa.evidence.comparison_scope(initial, j.target, item, result)
            return result

        for row in report['mappings']:
            item = dict(source_id=row['source_id'], target_id='omni.' + row['source_id'], kind=row['kind'],
                        definition=row['definition'], evidence_sha256='3'*64, scope='shared')
            if row['kind'] == 'join':
                item['fanout_sha256'] = digest('synthetic-many-to-one')
            if row['kind'] in ('sql_chart', 'access'):
                item['checks'] = {key: comparison(item, key)
                                  for key in ('allowed', 'denied', 'missing_attribute', 'restricted')}
                if denied:
                    item['checks'].pop('missing_attribute')
            if row['kind'] == 'sql_chart':
                item['row_comparison'] = comparison(item, 'rows')
            if row['kind'] == 'access':
                j.target['access'].append(item)
            else:
                j.target['definitions'].append(item)
        wave, report, _ = j.handoff()
        origin = 'https://example.invalid'
        target = dict(asset_type='dashboard', asset_id='d1', folder_id='private', owner_id='user',
                      document_id=None, absence_sha256=digest('fresh lookup'),
                      destination='app' if destination == 'multiple' else destination)
        scope = {k: wave[k] for k in ('instance', 'engagement_id', 'model_id', 'project_id')}
        live = dict(scope, origin=origin, coverage='complete', schema='lightdash-live.v1', documents=[target])
        publication = dict(live, schema='lightdash-publication.v1', documents=[])
        return dict(inputs=j.inputs(), report=report, report_sha256=digest(report), wave_sha256=digest(wave),
                    origin=origin, treatment='preserve', live=live, publication=publication)

    def snapshot(self, current):
        proposal = route.lightdash_proposal(current)
        return dict(evidence=current, proposal=proposal, converter_sha256=route.lightdash_converter_sha256(),
                    proposal_sha256=digest(proposal), reviewer_ref=SUBJECT, expires_at=int(time.time()) + 600)

    def actions(self, host, side='oa'):
        scripts = journey.OAA if side == 'oa' else journey.DMA
        setup = journey.load(scripts, 'accelerator_setup')
        context = host.snapshot['evidence']['inputs'][0] if host else {}
        return setup.migration_review_actions(context, host)

    def check_safe(self, result):
        for key in ('target_write_authority', 'migration_accepted', 'package_verified'):
            self.assertIs(result[key], False)
        self.assertNotIn('synthetic-confidential', json.dumps(result))
        self.assertNotIn('Café', json.dumps(result, ensure_ascii=False))
        self.assertTrue(result['next_step'])

    def test_shared_scope_one_private_form_and_single_use_decision(self):
        for side, peer, coordinator in [('oa', 'da', 'oaa'), ('da', 'oa', 'dma')]:
            snapshot = self.snapshot(self.prepare(coordinator))
            proposal = snapshot['proposal']
            self.assertEqual(proposal['status'], 'ready_to_review', proposal['files']['content']['items'])
            self.assertEqual(len(proposal['files']['content']['assets'][0]['tiles']), 2)
            for choice, expected in base.chat.DECISIONS.items():
                h = Host(snapshot, choice)
                actions = self.actions(h, side)
                self.assertEqual(actions['lightdash_review_status']()['status'], 'ready_to_review')
                self.assertEqual(h.calls, ['inspect'])
                result = actions['lightdash_review_proposal']()
                self.check_safe(result)
                self.assertEqual(result['status'], expected)
                self.assertEqual((h.calls.count('present'), h.calls.count('consume'), len(h.ledger)), (1, 1, 1))
                # Simulate a new signed-in host process with only the durable server record.
                restart = Host(deepcopy(snapshot), ledger=json.loads(json.dumps(h.ledger)))
                for action in ('lightdash_resume_review', 'lightdash_review_proposal'):
                    saved = self.actions(restart, peer)[action]()
                    self.check_safe(saved)
                    self.assertEqual(saved['review_status'], expected)
                    self.assertEqual(saved['receipt_sha256'], result['receipt_sha256'])
                self.assertFalse({'present', 'consume'} & set(restart.calls))

    def test_lost_ack_resumes_the_original_ledger_event(self):
        snap = self.snapshot(self.prepare('dma', 'app'))
        host = Host(snap)
        host.lost_ack = True
        result = self.actions(host, 'da')['lightdash_review_proposal']()
        self.check_safe(result)
        self.assertEqual(result['status'], 'review_pending')
        self.assertEqual(host.calls.count('consume'), 1)
        restarted = Host(snap, ledger=host.ledger)
        confirmed = self.actions(restarted)['lightdash_resume_review']()
        self.assertEqual(confirmed['review_status'], 'proposal_accepted')
        self.assertEqual(restarted.calls, ['inspect', 'resume'])

    def test_proposal_or_scope_change_cannot_inherit_a_decision(self):
        snap = self.snapshot(self.prepare())
        host = Host(snap)
        self.assertEqual(self.actions(host)['lightdash_review_proposal']()['status'], 'proposal_accepted')
        for key in ('reviewer', 'expires_at', 'source', 'model', 'selection', 'treatment', 'route', 'converter',
                    'target', 'content', 'proposal', 'exclusions', 'origin', 'ledger'):
            with self.subTest(change=key):
                new = deepcopy(snap)
                current = new['evidence']
                ctx, inv, _, target, _ = current['inputs']
                if key == 'reviewer':
                    new['reviewer_ref'] = 'other'
                elif key == 'expires_at':
                    new['expires_at'] += 1
                elif key == 'source':
                    inv['revision'] = 'new'
                elif key == 'model':
                    target['revision'] = 'new'
                elif key == 'selection':
                    current['wave_sha256'] = 'c'*64
                elif key == 'treatment':
                    current['treatment'] = 'redesign'
                elif key == 'route':
                    ctx['destination'] = 'app'
                elif key == 'converter':
                    new['converter_sha256'] = 'd'*64
                elif key == 'target':
                    current['live']['documents'][0]['owner_id'] = 'new'
                elif key == 'content':
                    new['proposal']['files']['content']['assets'][0]['title'] = 'other'
                elif key == 'proposal':
                    new['proposal_sha256'] = 'a'*64
                elif key == 'exclusions':
                    current['exclusions'] = {'new': {}}
                elif key == 'origin':
                    current['origin'] = 'https://different.invalid'
                else:
                    current['publication']['coverage'] = 'partial'
                restart = Host(new, ledger=host.ledger)
                response = self.actions(restart, 'da')['lightdash_resume_review']()
                self.check_safe(response)
                self.assertEqual(response['status'], 'review_pending')
                self.assertNotIn('review_status', response)
                self.assertNotIn('consume', restart.calls)

    def test_stale_event_rebound_to_new_nonce_cannot_be_replayed(self):
        snap = self.snapshot(self.prepare())
        host = Host(snap)
        self.actions(host)['lightdash_review_proposal']()
        original = next(iter(host.ledger.values()))
        for wrong in (dict(reviewer_ref='other'), dict(recorded_scope_sha256='4'*64),
                      dict(receipt_sha256=None), dict(proposal_sha256='f'*64)):
            restart = Host(snap)
            restart.state = 'review_recorded'
            restart.resume_migration_review = lambda p: dict(original, binding_sha256=digest(p), **wrong)
            response = self.actions(restart, 'da')['lightdash_review_proposal']()
            self.assertEqual(response['reason'], 'reconcile_host_receipt')
            self.assertNotIn('present', restart.calls)

    def test_scope_changes_during_form_and_expired_or_wrong_account(self):
        for key, value in [('expires_at', 1), ('reviewer_ref', 'other'), ('converter_sha256', 'e'*64)]:
            host = Host(self.snapshot(self.prepare()))
            def present(challenge, proposal):
                host.snapshot[key] = value
                return base.Host.present_migration_review(host, challenge, proposal)
            host.present_migration_review = present
            response = self.actions(host)['lightdash_review_proposal']()
            self.assertEqual(response['reason'], 'review_changed_or_expired')
            self.assertEqual(host.calls.count('present'), 1)
            self.assertFalse(host.ledger)
            self.assertNotIn('consume', host.calls)
        host = Host(dict(self.snapshot(self.prepare()), reviewer_ref='someone-else'))
        self.assertEqual(self.actions(host)['lightdash_review_proposal']()['status'], 'review_pending')
        self.assertNotIn('present', host.calls)

    def test_missing_capabilities_expiry_and_interruptions_return_one_safe_step(self):
        host = Host(self.snapshot(self.prepare()))
        self.assertEqual(self.actions(None), {})
        actions = self.actions(host)
        with self.assertRaises(TypeError):
            actions['lightdash_review_proposal']('accept')
        for state in ('sign_in_required', 'assignment_required', 'private_form_unavailable',
                      'review_in_progress', 'review_changed_or_expired'):
            host.snapshot = {'state': state}
            result = actions['lightdash_review_status']()
            self.check_safe(result)
            self.assertEqual(result['status'], state)
        host.snapshot = dict(self.snapshot(self.prepare()), expires_at=0)
        self.assertEqual(actions['lightdash_review_proposal']()['reason'], 'review_changed_or_expired')
        host.snapshot = self.snapshot(self.prepare())
        host.resume_migration_review = None
        self.assertEqual(actions['lightdash_review_status']()['status'], 'review_verification_required')
        self.assertNotIn('present', host.calls)

    def test_drift_model_and_behavior_holds_never_open_a_form(self):
        modified = self.prepare()
        doc = modified['live']['documents'][0]
        doc.pop('absence_sha256')
        doc.update(document_id='doc', revision='new', structure_sha256='a'*64,
                   items=[dict(target_id='t1', content_sha256='a'*64, placement_sha256='b'*64)])
        previous = deepcopy(doc)
        previous['items'][0].update(origin='generated', content_sha256='c'*64)
        modified['publication']['documents'].append(previous)
        for current, reason in [(modified, 'preserve_analyst_changes'), (self.prepare(denied=True), 'resolve_model_gaps'),
                                (self.prepare(unsupported=True), 'resolve_content_gaps')]:
            snapshot = self.snapshot(current)
            self.assertEqual(snapshot['proposal']['status'], reason)
            host = Host(snapshot)
            result = self.actions(host, 'da')['lightdash_review_proposal']()
            self.check_safe(result)
            self.assertEqual(result['reason'], reason)
            self.assertEqual(host.calls, [])

    def test_preserve_mixed_destination_and_refuse_non_lightdash_paths(self):
        current = self.prepare(destination='multiple')
        unchanged = deepcopy(current)
        proposal = route.lightdash_proposal(current)
        self.assertEqual(current, unchanged)
        self.assertEqual(proposal['files']['content']['assets'][0]['destination'], 'app')
        self.assertEqual(proposal['route'], 'multiple')
        for delta in (dict(method='importer'), dict(mode='refactor'), dict(mode='net-new'),
                      dict(source_platform='sigma'), dict(source_platform='looker')):
            bad = deepcopy(current)
            bad['inputs'][0].update(delta)
            with self.assertRaises(ValueError):
                route.lightdash_proposal(bad)

    def test_review_tools_only_mount_on_the_original_lightdash_session(self):
        host = Host(self.snapshot(self.prepare()))
        ctx = host.snapshot['evidence']['inputs'][0]
        for scripts in (journey.OAA, journey.DMA):
            setup = journey.load(scripts, 'accelerator_setup')
            for delta in (dict(source_platform='looker'), dict(source_platform='sigma'), dict(method='importer'),
                          dict(mode='net-new'), dict(mode='refactor'), dict(coordinator='other')):
                self.assertEqual(setup.migration_review_actions(dict(ctx, **delta), host), {})
            self.assertEqual(setup.migration_review_actions(ctx, None), {})
            wrong = setup.migration_review_actions(dict(ctx, engagement_id='another'), host)
            self.assertEqual(wrong['lightdash_review_proposal']()['status'], 'review_pending')
            self.assertFalse(host.calls)

    def test_summary_only_checks_cannot_open_or_resume_a_private_form(self):
        for coordinator in ('oaa', 'dma'):
            current = self.prepare(coordinator, summary=True)
            host = Host(self.snapshot(current))
            for side in ('oa', 'da'):
                for action in self.actions(host, side).values():
                    result = action()
                    self.check_safe(result)
                    self.assertEqual(result['reason'], 'comparison_evidence_required')
            self.assertFalse(host.calls)

    def test_resume_rechecks_older_dma_success_against_role_and_sql_results(self):
        for case in ('denied', 'missing_attribute', 'restricted', 'sql', 'replayed_revision'):
            with self.subTest(case=case):
                current = self.prepare(sql=True)
                report = current['report']
                self.assertFalse(report['blockers'])
                target = current['inputs'][3]
                checks = target['access'][0]['checks']
                if case == 'sql':
                    query = next(r for r in target['definitions'] if r['kind'] == 'sql_chart')
                    query['row_comparison']['target_rows'] += 1
                elif case == 'replayed_revision':
                    target['revision_sha256'] = digest('new-model')
                else:
                    checks[case]['passed'] = False
                # Reproduce a legacy successful report pinned to these contradictory inputs.
                wave = journey.Journey.oa.wave(*current['inputs'])
                current['wave_sha256'] = report['wave_sha256'] = digest(wave)
                report['target_sha256'] = digest(target)
                current['report_sha256'] = digest(report)
                for start in (journey.Journey.oa, journey.Journey.da):
                    result = start.resume(report, digest(report), digest(wave), *current['inputs'])
                    self.assertEqual(result['status'], 'resolve_model_gaps')
                    self.assertGreater(result['blockers'], 0)
                host = Host(self.snapshot(current))
                for side in ('oa', 'da'):
                    answer = self.actions(host, side)['lightdash_resume_review']()
                    self.check_safe(answer)
                    self.assertEqual(answer['reason'], 'resolve_model_gaps')
                self.assertFalse(host.calls)

    def test_invalid_filter_defaults_hold_from_both_starts_before_a_form(self):
        for control in (dict(required=True, values=[]), dict(singleValue=True, values=[1, 2])):
            for coordinator, side in (('dma', 'da'), ('oaa', 'oa')):
                host = Host(self.snapshot(self.prepare(coordinator, control=control)))
                self.assertEqual(host.proposal['status'], 'resolve_content_gaps')
                response = self.actions(host, side)['lightdash_review_proposal']()
                self.check_safe(response)
                self.assertEqual(response['reason'], 'resolve_content_gaps')
                self.assertFalse(host.calls)

    def test_joined_filter_and_sort_share_the_base_explore_access_scope(self):
        current = self.prepare(joined='shops_region', sql=True)
        proposal = route.lightdash_proposal(current)
        self.assertEqual(proposal['status'], 'ready_to_review', current['report']['blockers'])
        asset, = proposal['files']['content']['assets']
        for tile in asset['tiles'][:2]:
            self.assertEqual(tile['access_id'], 'omni.orders/access')
            self.assertEqual(tile['query']['sorts'][0]['field']['source_id'], 'orders/dimension/shops/region')
            self.assertEqual(asset['filters'][0]['targets'][tile['tile_id']]['source_id'],
                             'orders/dimension/shops/region')
        conflict = self.prepare(joined='orders_id')
        self.assertIn('unresolved_field:orders:orders_id', conflict['report']['blockers'])
        self.assertEqual(route.lightdash_proposal(conflict)['status'], 'resolve_model_gaps')

    def test_governed_sql_chart_uses_only_verified_query_identifier(self):
        proposal = route.lightdash_proposal(self.prepare(sql=True))
        self.assertEqual(proposal['status'], 'ready_to_review', proposal['files']['content']['items'])
        tile = proposal['files']['content']['assets'][0]['tiles'][2]
        self.assertEqual(tile['query'], {'target_id': 'omni.sql_chart/sq1'})
        self.assertNotIn('private_sales', json.dumps(proposal))
        self.assertEqual(route.lightdash_proposal(self.prepare(sql=True, denied=True))['status'], 'resolve_model_gaps')

    def test_explicit_exclusion_is_reviewed_and_pinned_to_the_exact_proposal(self):
        current = self.prepare(alert=True)
        proposal = route.lightdash_proposal(current)
        key, = proposal['files']['content']['blockers']
        current['exclusions'] = {key: dict(owner='owner', reason='Move separately')}
        snapshot = self.snapshot(current)
        self.assertEqual(snapshot['proposal']['status'], 'ready_to_review')
        self.assertNotEqual(digest(proposal), snapshot['proposal_sha256'])
        item, = [row for row in snapshot['proposal']['files']['content']['items'] if row['status'] == 'excluded']
        self.assertEqual(item['feature'], 'alert')
        self.assertEqual(item['owner'], 'owner')
        host = Host(snapshot)
        current['exclusions'][key]['reason'] = 'Changed'
        self.assertEqual(self.actions(host)['lightdash_review_proposal']()['status'], 'review_pending')
        self.assertFalse(host.calls)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dma-checkout', type=Path, required=True)
    journey.DMA = parser.parse_args().dma_checkout.resolve(strict=True) / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]], verbosity=2)
