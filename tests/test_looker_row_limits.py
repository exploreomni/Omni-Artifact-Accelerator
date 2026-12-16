"""Offline, synthetic tests for helper counts and deterministic Looker tile selection."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/looker_row_limits.py'
SPEC = importlib.util.spec_from_file_location('row_limits', SCRIPT)
L = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(L)

QUERY = dict(table='orders', fields=['o.id', 'o.name', 'o.amount'], filters={'o.active': {'is': True}},
             sorts=[dict(column_name='o.amount', sort_descending=True, nulls='last')], limit=500)
ROWS = [{'o.id': 7, 'o.name': 'Same', 'o.amount': 45},
        {'o.id': 11, 'o.name': 'Same', 'o.amount': 45},
        {'o.id': 20, 'o.name': None, 'o.amount': None}]


def sample(query, total=3, grain=None, mode=None):
    ctx = dict(grain=grain if grain is not None else ['o.id'], scope_sha256='a' * 64, watermark='snapshot-1')
    count = dict(**ctx, query_sha256=L.digest({k: v for k, v in query.items() if k != 'limit'}),
                 id='count', uncapped=True, optional_filters_cleared=True, security_retained=True, total=total)
    limit = query.get('limit')
    run = dict(**ctx, query_sha256=L.digest(query), id='first', effective_limit=limit,
               returned=min(total, limit) if limit else total, complete=True)
    evidence = dict(**ctx, query_sha256=L.digest(query), count=count, runs=[run])
    if mode:
        evidence['mode'] = mode
        run['rows'] = deepcopy(ROWS[:run['returned']])
        evidence['runs'].append(dict(deepcopy(run), id='second'))
    if mode == 'preview':
        evidence['preview'] = dict(limit=limit, approval='decision-1', tie_policy='exact_n')
        count['distinct_grain'] = total
    return evidence


class HelperTests(unittest.TestCase):
    def test_known_small_cap_and_unmeasured_population(self):
        self.assertIs(L.plan_helper(QUERY)['capped'], True)
        q = dict(QUERY, limit=100000)
        self.assertIsNone(L.plan_helper(q)['capped'])
        for query in (QUERY, q):
            self.assertEqual(L.plan_helper(query)['status'], 'blocked')

    def test_size_then_require_fresh_run_preserving_security_and_query(self):
        q = deepcopy(QUERY)
        evidence = sample(q, 5268)
        before = deepcopy(evidence)
        proposal = L.plan_helper(q, evidence)
        self.assertEqual(q, QUERY)
        self.assertEqual(evidence, before)
        self.assertEqual(proposal['query'], dict(q, limit=100000))
        self.assertEqual(proposal['status'], 'proposed')
        self.assertIs(proposal['capped'], True)
        revised = proposal['query']
        self.assertEqual(L.plan_helper(revised, evidence)['status'], 'blocked')
        verified = L.plan_helper(revised, sample(revised, 5268))
        self.assertEqual(verified['status'], 'verified')
        self.assertIs(verified['capped'], False)
        revised['filters'].clear()
        self.assertTrue(q['filters'])

    def test_large_population_round_up_and_avoid_shrinking(self):
        q = dict(QUERY, limit=100000)
        proposal = L.plan_helper(q, sample(q, 100001))
        self.assertEqual(proposal['query']['limit'], 110002)
        self.assertTrue(proposal['capped'])
        larger = dict(QUERY, limit=250000)
        result = L.plan_helper(larger, sample(larger, 100001))
        self.assertEqual(result['query'], larger)
        self.assertEqual(result['status'], 'verified')

    def test_modeled_helper_fields_use_unambiguous_ids_or_aliases(self):
        q = dict(base_view='events', topic='activity', fields={'events.tenant_id':'tenant', 'events.total':'value'},
                 limit=100000)
        for grain in (['tenant'], ['events.tenant_id']):
            self.assertEqual(L.plan_helper(q, sample(q, grain=grain))['status'], 'verified')
        self.assertEqual(L.plan_helper(q, sample(q, grain=['tenant', 'events.total']))['status'], 'blocked')
        for fields in ({'x':'tenant', 'y':'tenant'}, {'tenant':'other', 'y':'tenant'}):
            invalid = dict(q, fields=fields)
            self.assertEqual(L.plan_helper(invalid, sample(invalid, grain=['tenant']))['status'], 'blocked')

    def test_effective_engine_cap_and_incomplete_results_hold_release(self):
        q = dict(QUERY, limit=200000)
        for update in (dict(effective_limit=100000), dict(returned=500), dict(complete=False),
                       dict(truncated=True), dict(returned=True), dict(id='count')):
            e = sample(q, 120000)
            e['runs'][0].update(update)
            self.assertEqual(L.plan_helper(q, e)['status'], 'blocked', update)
        e = sample(q, 120000)
        del e['runs'][0]['effective_limit']
        self.assertEqual(L.plan_helper(q, e)['status'], 'blocked')
        result = L.plan_helper(QUERY, dict(sample(QUERY, 120000), engine_max=100000))
        self.assertEqual(result['status'], 'blocked')
        self.assertTrue(result['capped'])

    def test_implicit_limit_does_not_imply_uncapped(self):
        q = dict(QUERY)
        del q['limit']
        self.assertEqual(L.plan_helper(q, sample(q))['status'], 'verified')
        e = sample(q)
        e['runs'][0]['effective_limit'] = 500
        self.assertEqual(L.plan_helper(q, e)['query']['limit'], 100000)

    def test_reject_wrong_grain_scope_or_count(self):
        q = dict(QUERY, limit=100000)
        for change in (dict(query_sha256=L.digest(q)), dict(grain=['o.name']), dict(watermark='other'),
                       dict(scope_sha256='f'*64), dict(uncapped=False), dict(effective_limit=500), dict(limit=500),
                       dict(distinct_grain=2),
                       dict(complete=False), dict(optional_filters_cleared=False), dict(security_retained=False),
                       dict(total=-1), dict(total=True), dict(total='3')):
            e = sample(q)
            e['count'].update(change)
            self.assertEqual(L.plan_helper(q, e)['status'], 'blocked', change)
        for grain in ([], ['unknown'], ['o.id', 'o.id']):
            self.assertEqual(L.plan_helper(q, sample(q, grain=grain))['status'], 'blocked')

    def test_paging_or_changed_static_filters_do_not_substitute_for_proof(self):
        for q in (dict(QUERY, offset=500), dict(QUERY, pageToken='later'), dict(QUERY, limit=True)):
            self.assertEqual(L.plan_helper(q, sample(q))['status'], 'blocked')
        q = dict(QUERY, limit=100000)
        self.assertEqual(L.plan_helper(dict(q, filters={}), sample(q))['status'], 'blocked')

    def test_malformed_inputs_do_not_raise(self):
        for value in (False, 'text', {'fields': [{}]}, None, [1]):
            for planner in (L.plan_helper, L.plan_tile):
                self.assertEqual(planner(value, value)['status'], 'blocked')


class TileTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(QUERY, limit=2)
        self.sorted = dict(self.q, sorts=QUERY['sorts'] + [dict(column_name='o.id', sort_descending=False)])

    def test_preview_keeps_limit_sort_null_handling_and_adds_only_missing_keys(self):
        e = sample(self.q, mode='preview')
        original = deepcopy((self.q, e))
        result = L.plan_tile(self.q, e)
        self.assertEqual(result['status'], 'proposed')
        self.assertEqual(result['query'], self.sorted)
        self.assertEqual((self.q, e), original)
        self.assertEqual(L.plan_tile(self.sorted, e)['status'], 'blocked')
        e = sample(self.sorted, mode='preview')
        result = L.plan_tile(self.sorted, e)
        self.assertEqual((result['status'], result['query'], result['capped']), ('verified', self.sorted, True))
        combined = sample(self.sorted, grain=['o.id', 'o.name'], mode='preview')
        self.assertEqual(L.plan_tile(self.sorted, combined)['query']['sorts'],
                         self.sorted['sorts'] + [dict(column_name='o.name', sort_descending=False)])

    def test_reject_unapproved_caps_rank_semantics_and_unstable_grain(self):
        for update in (dict(approval=''), dict(limit=1), dict(tie_policy='with_ties')):
            e = sample(self.sorted, mode='preview')
            e['preview'].update(update)
            self.assertEqual(L.plan_tile(self.sorted, e)['status'], 'blocked')
        for q in (dict(self.q, sorts=[]), dict(self.q, with_ties=True)):
            self.assertEqual(L.plan_tile(q, sample(q, mode='preview'))['status'], 'blocked')
        e = sample(self.sorted, mode='preview')
        e['count']['distinct_grain'] = 2
        self.assertEqual(L.plan_tile(self.sorted, e)['status'], 'blocked')

    def test_repeated_runs_must_be_independent_and_match_keys_values_and_order(self):
        q = self.sorted
        for change in (dict(id='first'), dict(scope_sha256='c'*64), dict(watermark='changed'),
                       dict(query_sha256='d'*64), dict(grain=['o.name']), dict(complete=False),
                       dict(security_retained=False), dict(optional_filters_cleared=False),
                       dict(rows=ROWS[1:]), dict(rows=ROWS[:2][::-1]), dict(rows=[ROWS[0], ROWS[0]]),
                       dict(rows=[ROWS[0], {**ROWS[1], 'o.amount': 11}])):
            e = sample(q, mode='preview')
            e['runs'][1].update(change)
            self.assertEqual(L.plan_tile(q, e)['status'], 'blocked', change)
        e = sample(q, mode='preview')
        e['runs'].pop()
        self.assertEqual(L.plan_tile(q, e)['status'], 'blocked')

    def test_contradictory_preview_scope_never_expands_approved_limit(self):
        e = sample(self.q, mode='preview')
        e['mode'] = 'all'
        result = L.plan_tile(self.q, e)
        self.assertEqual((result['status'], result['query']), ('blocked', self.q))

    def test_full_tile_increases_short_limit_then_checks_all_values_including_nulls(self):
        e = sample(self.q, mode='all')
        result = L.plan_tile(self.q, e)
        self.assertEqual(result['status'], 'proposed')
        self.assertEqual(result['query'], dict(self.q, limit=3))
        q = result['query']
        e = sample(q, mode='all')
        e['runs'][1]['rows'].reverse()
        self.assertEqual(L.plan_tile(q, e)['status'], 'verified')
        e['runs'][1]['rows'][0]['o.name'] = ''
        self.assertEqual(L.plan_tile(q, e)['status'], 'blocked')
        e = sample(q, mode='all')
        e['runs'][0]['rows'][0]['o.amount'] = False
        e['runs'][1]['rows'][0]['o.amount'] = 0
        self.assertEqual(L.plan_tile(q, e)['status'], 'blocked')


if __name__ == '__main__':
    unittest.main()
