"""Only checked synthetic Looker captures, compiled SQL and host observations."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fixture = load('test_wave_parity_bridge')
B = fixture.bridge
W, A, F = B.W, B.A, B.A.F


class Dependencies(unittest.TestCase):
    setUp = fixture.BridgeTests.setUp

    def reload(self):
        self.f.file(self.path.name, self.manifest)
        return B.LookerWave(self.path, self.main)

    def test_inventory_preserves_normal_parity_and_binds_exact_cases(self):
        before = self.adapter.compare_main([self.case], 7, mode='simulation')
        calls = deepcopy(self.f.host.calls)
        inventory = B.migration_portfolio([(self.adapter, 'current'), (self.adapter, 'prior')],
                                          full_sweep=True, sample_size=0, budget_seconds=20)
        scope = inventory.pop('looker_regression')
        self.assertEqual(W.checked_looker_scope(scope, inventory), scope)
        self.assertEqual(inventory['cases'], [self.case, self.adapter.baseline(self.f.key, 'prior')])
        self.assertEqual(inventory['dashboard_ids'], [self.case['dashboard_id']])
        self.assertEqual(inventory['wave_ids'], ['current', 'prior'])
        self.assertEqual((scope['full_sweep'], scope['sample_size'], scope['budget_seconds']), (True, 0, 20))
        current = self.adapter.regression_bindings('current')
        row = current[self.case['case_id']]
        self.assertEqual(scope['bindings'][self.case['case_id']], row)
        self.assertEqual(row, dict(tile_id='tile-trend', case_sha256=W.digest(self.case), complete=True,
                                   fields=['catalog.count','catalog.location','catalog.ready'],
                                   topics=['catalog'], views=['catalog']))
        self.assertEqual(self.f.host.calls, calls)
        self.assertEqual(self.adapter.compare_main([self.case], 7, mode='simulation'), before)
        with self.assertRaisesRegex(ValueError, 'case_inventory'):
            B.regression_scope(inventory, current)
        inventory['cases'][0]['state_sha256'] = 'd'*64
        with self.assertRaisesRegex(ValueError, 'case_binding'):
            B.regression_scope(inventory, scope['bindings'])

    def test_optional_promotion_and_broader_topic_regression_require_bound_scope(self):
        groups = [(self.adapter, 'current')]
        ordinary = B.migration_portfolio(groups)
        key = self.case['case_id']
        item = dict(source_limit=100, target_limit=1000, comparison_limit=1001,
                    approval_sha256=W.digest('approval'))
        expanded = B.migration_portfolio(groups, promotions={key:item},
                                         topic_regression=dict(topics=['catalog'], prior={}))
        scope = expanded.pop('looker_regression')
        self.assertEqual(scope.pop('promotions'), {key:item})
        self.assertEqual(scope.pop('topic_regression')['topics'], ['catalog'])
        self.assertEqual(scope, ordinary.pop('looker_regression'))
        self.assertEqual(expanded, ordinary)
        with self.assertRaisesRegex(ValueError, 'promotion_limits'):
            B.migration_portfolio(groups, promotions={key:dict(item, comparison_limit=100)})
        with self.assertRaisesRegex(ValueError, 'topic_scope'):
            B.migration_portfolio(groups, topic_regression=dict(topics=['catalog'], prior={'other':{}}))

    def test_mixed_destinations_duplicate_groups_and_unpinned_changes_hold(self):
        with self.assertRaisesRegex(ValueError, 'portfolio_case'):
            B.migration_portfolio([(self.adapter, 'current')]*2)
        other = self.reload()
        other.main['model_id'] = 'different'
        with self.assertRaisesRegex(ValueError, 'mixed_destinations'):
            B.migration_portfolio([(self.adapter, 'current'), (other, 'later')])
        item = self.manifest['cases'][self.f.key]
        item['mapping']['fields']['stock.site'] = 'wrong.place'
        changed = self.reload()
        with self.assertRaisesRegex(ValueError, 'spec_changed'):
            self.adapter.regression_bindings('current')
        with self.assertRaisesRegex(ValueError, 'observation_scope'):
            changed.regression_bindings('current')
        self.f.file(self.manifest['topic_defaults']['path'], {})
        with self.assertRaisesRegex(ValueError, 'evidence_pin_changed'):
            changed.regression_bindings('current')

    def test_real_mapping_with_distinct_filter_target_and_uncertain_field(self):
        item = self.manifest['cases'][self.f.key]
        item['mapping']['filter_map']['stock.site']['target_filter']['field'] = 'security.location'
        for index, (name, complete) in enumerate((('sales.day[date]', True), ('unmapped', False))):
            item['mapping']['fields']['stock.available'] = name
            out = self.f.root / ('mapped'+str(index))
            A.run_bound(self.f.root, self.manifest, self.f.key, self.f.host, out)
            item['observation'] = self.f.pin(out/'observation.json')
            row, = self.reload().regression_bindings('current').values()
            self.assertIs(row['complete'], complete)
            self.assertIn('security.location', row['fields'])
            self.assertIn('catalog.location', row['fields'])
            if complete:
                self.assertIn('sales.day', row['fields'])
                self.assertEqual(row['views'], ['catalog','sales','security'])

    def test_only_structural_slots_including_typed_operands_add_fields(self):
        deps = B._Dependencies(self.main['model_id'])
        calc = A.M.pivot_calculation_objects({'pivots':['stock.region'], 'dynamic_fields':[
            {'table_calculation':'offset', 'expression':'pivot_offset(' + chr(36) + '{stock.val}, -1)'}]},
            {'stock.val':'measure.qty'})
        deps.query(dict(table='events', join_paths_from_topic_name='activity', fields=['events.id','offset'],
                        sorts=[dict(column_name='ranking.score', sort_descending=True)], pivots=['dates.week[week]'],
                        filters={'helper.ready':dict(type='string', kind='EQUALS', values=['label.unused'])},
                        calculations=calc))
        deps.controls({'name':'original'}, dict(fields={'original':'control.active'}, filter_map={}))
        self.assertTrue(deps.complete)
        self.assertEqual(deps.fields, {'events.id','ranking.score','dates.week','helper.ready','measure.qty','control.active'})
        deps.query(dict(fields=['events.id'], calculations=[dict(calc_name='unknown', sql_expression='opaque')]))
        self.assertFalse(deps.complete)

    def test_pinned_workbook_helpers_control_and_access_scope(self):
        audit = load('test_looker_workbook_audit')
        _, spec, pages, docs = audit.fixture()
        doc, asset = docs['doc-1'], spec['assets'][0]
        asset['audience'] = 'querier'
        asset['source'].update(origin=self.adapter.capture['request']['source_instance'],
                               dashboard_id=self.case['dashboard_id'])
        asset['capture_sha256'] = self.manifest['capture']['sha256']
        doc['target']['origin'] = asset['target']['origin'] = self.main['instance_url']
        doc['access_sha256'] = F.sha(self.adapter.preflight['access_scopes'])
        state = doc['state']
        state['controls']['dimension'] = {'field':'segments.region'}
        state['modelId'] = doc['layer']['model_id'] = self.main['model_id']
        doc['layer']['authored'] = {'orders.view':{'dimensions':{'id':{'label':'Control label'}}}}
        state['queryPresentations']['data']['1']['query'] = self.f.host.calls[-1][-1]['query']
        doc['helper_paths'] = ['history.query.view']
        shared = {'history.query.view':{'query':dict(topic='ledger', base_view='facts',
                                                     fields={'facts.amount':'volume'}, limit=100000)}}
        meta = pages[None]['records'][0]
        meta['origin'] = self.main['instance_url']
        inventory = audit.A._document(asset, meta, doc, shared, doc['layer']['baseline_sha256'],
                                      self.main['model_id'], None)
        link = self.manifest['regression_workbook'] = dict(tiles={'tile-trend':'1'})
        def register():
            link['document'] = self.f.file('inventory.json', inventory)
            row, = self.reload().regression_bindings('current').values()
            return row
        self.assertFalse(register()['complete'])
        link['controls'] = self.f.file('controls.json', {})
        with self.assertRaisesRegex(ValueError, 'workbook_controls'):
            register()
        link['controls'] = self.f.file('controls.json', state['controls'])
        row = register()
        self.assertIn('facts.amount', row['fields'])
        self.assertIn('orders.id', row['fields'])
        self.assertIn('segments.region', row['fields'])
        self.assertIn('ledger', row['topics'])
        self.assertTrue(row['complete'])
        first, = inventory['edits']
        first['depends_on'] = ['calendar.period']
        inventory['edits'].append(dict(first, id='x', field='calendar.period', controls=[], tiles=[],
                                       depends_on=['calendar.year']))
        self.assertIn('calendar.year', register()['fields'])
        inventory['helpers']['history.query.view']['query']['fields'] = ['unknown.field']
        self.assertFalse(register()['complete'])
        inventory['helpers'] = {}
        link['tiles']['tile-trend'] = 'absent'
        self.assertFalse(register()['complete'])
        link['tiles']['tile-trend'] = '1'
        inventory['tiles']['1']['query_sha256'] = 'a'*64
        self.assertFalse(register()['complete'])
        inventory['access_sha256'] = 'b'*64
        with self.assertRaisesRegex(ValueError, 'workbook_scope'):
            register()

    def test_merged_components_are_one_atomic_dependency_set(self):
        examples, f = fixture.fixtures, self.f
        def transport(method, url, *args):
            response = f.transport(method, url, *args)
            if url.endswith('/merge_queries/merge-1'):
                payload = F.decode(response[2])
                first, = payload['source_queries']
                payload['source_queries'].append(dict(first, query_id='q-table'))
                return examples.reply(payload)
            return response
        def capture(request, name):
            result = examples.C.capture(request, f.root/name, token=examples.ACCESS, transport=transport,
                                        now=examples.NOW, allow_source_read=True, allow_source_compile=True)
            self.assertEqual(result['status'], 'complete', result['capture']['gaps'])
            return f.pin(Path(result['output'])), result['capture']
        spec = self.manifest
        spec['capture'], captured = capture(f.cap['request'], 'merged')
        f.intake['source_capture_sha256'] = spec['capture']['sha256']
        preflight = examples.PF.assess(f.intake, {})
        spec['preflight'] = f.file('merged-access.json', preflight)
        host = examples.Reads(preflight)
        item = spec['cases'].pop(f.key)
        spec['scope'] = ['tile-merged']
        components = A.plan(captured, spec['scope'])['cases']
        self.assertEqual(len(components), 2)
        for i, row in enumerate(components):
            key = row['binding_id']
            mapped = spec['cases'][key] = deepcopy(item)
            mapped['compilation'], _ = capture(row['compile_request'], 'sql'+str(i))
            mapped['mapping']['fields']['stock.available'] = 'side' + str(i) + '.value'
            out = f.root/('merged'+str(i))
            A.run_bound(f.root, spec, key, host, out)
            mapped['observation'] = f.pin(out/'observation.json')
        bindings = self.reload().regression_bindings('current')
        self.assertEqual(len(bindings), 2)
        for row in bindings.values():
            self.assertEqual(row['tile_id'], 'tile-merged')
            self.assertIn('side0.value', row['fields'])
            self.assertIn('side1.value', row['fields'])
            self.assertFalse(row['complete'])  # no combined saved query yet
        query = dict(topic='summary', fields=['union.region','union.total'])
        readback = f.file('readback.json', dict(phase='published', candidate_sha256='c'*64,
            target=dict(origin=self.main['instance_url'], document_id='doc', folder_id='owned', revision='r4'),
            state=dict(queryPresentations=dict(data={'joined':{'query':query}}))))
        proof = dict(schema_version='rebuilt-merge-comparison.v1', element_id='tile-merged',
                     capture_sha256=spec['capture']['sha256'], preflight_sha256=spec['preflight']['sha256'],
                     model_target=spec['target'], state_sha256=F.sha(captured['request']['state']),
                     readback=readback, query_key='joined', columns=[dict(source='region', target='region', type='string'),
                                                                  dict(source='total', target='total', type='number')],
                     components=[{k:c[k] for k in ('binding_id','merge_component','source_query_sha256')} for c in components])
        merged = A.indexed_capture(captured)[1]['merge_query','merge-1']
        auth = dict(host.auth, target_request_sha256=F.sha(query),
                    compiled_sql_sha256=F.sha(dict(merge=merged, state=captured['request']['state'])))
        for side, method in (('source','source_merged_result'),('target','run_saved_query')):
            runtime = dict(host.observe(side, auth, None), raw_row_count=1, grain=['region'], unmatched_rows=0, totals={})
            proof[side] = f.file(side+'-proof.json', dict(element_id='tile-merged', method=method,
                preflight_sha256=proof['preflight_sha256'], state_sha256=proof['state_sha256'], runtime=runtime,
                readback_sha256=readback['sha256'], query_key='joined', profile=dict(format='json'),
                rows=f.file(side+'-rows.json', [dict(region='East', total=4)])))
        spec['rebuilt_merges'] = {'tile-merged':f.file('combined.json', proof)}
        portfolio = B.migration_portfolio([(self.reload(), 'current')])
        for case in portfolio['cases']:
            row = portfolio['looker_regression']['bindings'][case['case_id']]
            self.assertTrue(row['complete'])
            self.assertEqual(row['case_sha256'], bindings[case['case_id']]['case_sha256'])
            self.assertEqual(row['topics'], ['catalog','summary'])
            self.assertTrue({'side0.value','side1.value','union.total'} <= set(row['fields']))
        f.file('readback.json', {})
        with self.assertRaisesRegex(ValueError, 'evidence_pin_changed'):
            self.reload().regression_bindings('current')
        del spec['cases'][key]
        with self.assertRaisesRegex(ValueError, 'case_scope'):
            self.reload().regression_bindings('current')
