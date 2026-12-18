"""Offline Lightdash proposals use the real capture and synthetic pinned DMA receipts."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest


HERE = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-translator/scripts'


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


content = load('lightdash_content')
capture = load('lightdash_capture').capture
digest = content._digest


def target(name):
    return dict(tableName='sales', fieldId='sales_' + name)


def mapping(kind, suffix, **more):
    return dict(kind=kind, source_id='sales/' + suffix, status='reuse', target_id='omni.' + suffix.split('/')[-1],
                assets=['dashboard:d1', 'chart:c1', 'chart:q1'], evidence_sha256='1'*64, **more)


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.query = dict(exploreName='sales', dimensions=['sales_date'], metrics=['sales_count'],
                          sorts=[dict(fieldId='sales_count', descending=True)], limit=5, timezone='UTC')
        self.chart = dict(uuid='c1', name='Volume', slug='daily', spaceUuid='s', chartConfig=dict(type='table'),
                          metricQuery=self.query)
        self.doc = dict(uuid='d1', name='Volumes', spaceUuid='s', tabs=[dict(uuid='a', name='Detail')],
                        tiles=[dict(uuid='t'+str(i), type='saved_chart', tabUuid='a', x=10*i, y=0, w=10, h=3,
                                    properties=dict(savedChartUuid='c1')) for i in range(3)])
        self.raw = dict(schema='lightdash-snapshot.v1', project_id='p', instance='example', scope='selected',
                        revision='r1', coverage='complete', captured_at='2026-01-01T00:00:00Z',
                        spaces=[dict(uuid='s')], dashboards=[self.doc], charts=[self.chart])
        self.bindings = [mapping('dimension', 'dimension/sales/date'), mapping('dimension', 'dimension/sales/day'),
                         mapping('metric', 'metric/sales/count'), mapping('access', 'access')]

    def inputs(self, *selected):
        inv = capture(self.raw)
        wave = dict(schema='lightdash-wave.v1', mode='migration', method='accelerator', destination='app',
                    source_platform='lightdash', coordinator='oaa', inventory_sha256=digest(inv),
                    source_sha256=inv['source_sha256'], instance=inv['instance'], project_id='p', source_revision='r1',
                    target_sha256='b'*64, semantic_sha256='c'*64, target_write_authority=False, migration_accepted=False,
                    selected=[dict(asset_type=k, asset_id=v, priority=i+1) for i, (k, v) in
                              enumerate(selected or [('dashboard', 'd1')])])
        report = dict(schema='lightdash-model-plan.v1', mappings=self.bindings, model_revision='rev',
                      proposals=[], blockers=[], wave_sha256=digest(wave), target_write_authority=False,
                      execution_performed=False, migration_accepted=False,
                      **{k: v for k, v in wave.items() if k.endswith('_sha256')})
        return inv, wave, report

    def test_selected_roots_only_with_repeated_chart_and_distinct_placement_lineage(self):
        data = self.inputs()
        before = deepcopy(data)
        out = content.translate(*data)
        self.assertEqual(data, before)
        self.assertFalse(out['blockers'] or out['target_write_authority'] or out['execution_performed'])
        self.assertEqual([a['asset_id'] for a in out['assets']], ['d1'])
        tiles = out['assets'][0]['tiles']
        self.assertEqual([t['tile_id'] for t in tiles], ['t0', 't1', 't2'])
        self.assertEqual([t['chart_id'] for t in tiles], ['c1']*3)
        self.assertEqual([t['layout']['x'] for t in tiles], [0, 10, 20])
        self.assertEqual(out['assets'][0]['tabs'][0]['tab_id'], 'a')
        self.assertEqual(len({i['id'] for i in out['items']}), len(out['items']))
        self.assertEqual(out, content.translate(*self.inputs()))

    def test_dashboard_defaults_overrides_exclusions_resets_and_local_filters(self):
        self.doc['filters'] = dict(dimensions=[dict(id='date', target=target('date'), operator='equals',
                                                   values=['2026-08-14'], tileTargets={'t1':target('day'), 't2':False})])
        self.query['filters'] = dict(dimensions={'and':[dict(target=target('date'), operator='notNull')]})
        result = content.translate(*self.inputs())
        self.assertFalse(result['blockers'])
        doc = result['assets'][0]
        initial = content.filter_state(doc)
        self.assertEqual(initial['t0']['date']['target_id'], 'omni.date')
        self.assertEqual(initial['t1']['date']['target_id'], 'omni.day')
        self.assertEqual(initial['t2'], {})
        self.assertEqual(content.filter_state(doc, {'date':[]})['t1']['date']['values'], [])
        self.assertEqual(content.filter_state(doc, {'date':['2026-01-01']}, reset=True), initial)
        self.assertEqual(initial['t0']['date']['values'], ['2026-08-14'])
        self.assertEqual(doc['tiles'][2]['query']['filters']['dimensions']['and'][0]['predicate']['operator'], 'notNull')

    def test_invalid_control_defaults_block_before_replay_and_reset(self):
        for values, error in (([], 'control_value_required'), (['a', 'b'], 'single_value_required')):
            with self.subTest(values=values):
                control = dict(id='date', target=target('date'), operator='equals', required=True,
                               singleValue=True, values=values)
                self.doc['filters'] = {'dimensions': [control]}
                report = content.translate(*self.inputs())
                items = [i for i in report['items'] if i['path'] == 'filters/dimensions/0']
                self.assertEqual([(i['feature'], i['status']) for i in items], [(error, 'blocked')])
                self.assertIn(items[0]['id'], report['blockers'])
                doc = report['assets'][0]
                with self.assertRaisesRegex(ValueError, error):
                    content.filter_state(doc)
                with self.assertRaisesRegex(ValueError, error):
                    content.filter_state(doc, {'date':['ok']}, reset=True)
                control['values'] = ['ok']
                doc = content.translate(*self.inputs())['assets'][0]
                with self.assertRaisesRegex(ValueError, error):
                    content.filter_state(doc, {'date':values})

    def test_nullary_and_disabled_controls_allow_empty_required_defaults(self):
        rules = [dict(id=op, target=target('date'), operator=op, required=True, singleValue=True,
                      disabled=(op == 'equals')) for op in ('equals', 'isNull', 'notNull')]
        self.doc['filters'] = {'dimensions':rules}
        report = content.translate(*self.inputs())
        self.assertFalse(report['blockers'])
        for reset in (False, True):
            state = content.filter_state(report['assets'][0], {'equals':['a','b']}, reset=reset)
            for tile in state.values():
                self.assertEqual(set(tile), {'isNull', 'notNull'})
                self.assertEqual(tile['notNull']['values'], [])

    def test_filter_state_isolates_defaults_updates_and_reset_per_placement(self):
        self.doc['filters'] = dict(dimensions=[dict(id='d', target=target('date'), operator='inThePast',
                                                   settings={'unitOfTime':'days'}, values=[7])])
        doc = content.translate(*self.inputs())['assets'][0]
        saved = deepcopy(doc)
        for edits, reset, expected in (({}, False, 7), ({'d':[14]}, False, 14), ({'d':[30]}, True, 7)):
            before = deepcopy(edits)
            state = content.filter_state(doc, edits, reset=reset)
            state['t0']['d']['values'][0] = 42
            state['t0']['d']['settings']['unitOfTime'] = 'weeks'
            self.assertEqual(state['t1']['d']['values'], [expected])
            self.assertEqual(state['t1']['d']['settings'], {'unitOfTime':'days'})
            self.assertEqual(edits, before)
            self.assertEqual(doc, saved)

    def test_filter_and_sort_tables_match_explore_or_verified_joined_table(self):
        self.bindings.append(mapping('dimension', 'dimension/shop_locations/region'))
        joined = dict(tableName='shop_locations', fieldId='shop_locations_region')
        control = dict(id='region', target=joined, operator='equals', values=['south'],
                       tileTargets={'t1':dict(tableName='sales', fieldId='shop_locations.region')})
        self.doc['filters'] = {'dimensions':[control]}
        self.query['filters'] = {'dimensions':{'and':[dict(target=deepcopy(joined), operator='notNull')]}}
        self.query['sorts'][0]['tableName'] = 'sales'
        report = content.translate(*self.inputs())
        self.assertFalse(report['blockers'])
        states = content.filter_state(report['assets'][0])
        self.assertTrue(all(t['region']['target_id'] == 'omni.region' for t in states.values()))
        for ref in (joined, control['tileTargets']['t1'], self.query['filters']['dimensions']['and'][0]['target'],
                    self.query['sorts'][0]):
            with self.subTest(ref=ref):
                previous = ref['tableName']
                ref['tableName'] = 'shop'
                report = content.translate(*self.inputs())
                self.assertTrue(any(i['feature'] == 'field' and i['id'] in report['blockers']
                                    for i in report['items']))
                ref['tableName'] = previous

    def test_unknown_override_and_lock_block(self):
        self.doc['filters'] = dict(metrics=[dict(id='n', operator='equals', target=target('count'),
                                               lockedTabUuids=['a'], tileTargets={'unknown': False})])
        result = content.translate(*self.inputs())
        self.assertEqual({i['feature'] for i in result['items'] if i['status'] == 'blocked'},
                         {'control_scope', 'control_lock'})

    def test_table_pivot_totals_sort_format_limit_calculation_and_drill(self):
        self.query.update(metricOverrides={'sales_count':dict(formatOptions=dict(type='number', round=2))},
                          tableCalculations=[dict(name='sum', template=dict(type='running_total', fieldId='sales_count'))],
                          additionalMetrics=[dict(generationType='periodOverPeriod', baseMetricId='sales_count',
                                                  timeDimensionId='sales_date', granularity='MONTH', periodOffset=2)])
        self.chart.update(pivotConfig=dict(columns=['sales_date']), drillFields=['sales_day'])
        self.chart['chartConfig']['config'] = dict(showRowCalculation=True, showSubtotals=True,
                                                   columns={'sales_date':{'name':'Date'}})
        result = content.translate(*self.inputs(('chart', 'c1')))
        self.assertFalse(result['blockers'])
        tile = result['assets'][0]['tiles'][0]
        query = tile['query']
        self.assertEqual(query['limit'], 5)
        self.assertEqual(query['pivots'][0]['target_id'], 'omni.date')
        self.assertTrue(query['sorts'][0]['descending'])
        self.assertEqual(query['formats'][0]['options']['round'], 2)
        self.assertEqual(query['calculations'][0]['operation'], 'running_total')
        self.assertNotIn('order', query['calculations'][0])
        self.assertEqual(query['calculations'][1]['offset'], 2)
        self.assertEqual(tile['visual']['columns'][0]['name'], 'Date')
        self.assertTrue(tile['visual']['showSubtotals'] and tile['visual']['showRowCalculation'])
        self.assertEqual(tile['drill_fields'][0]['target_id'], 'omni.day')

    def test_cartesian_and_kpi_bind_target_fields(self):
        self.chart['chartConfig'] = dict(type='cartesian', config=dict(
            layout=dict(xField='sales_date', yField=['sales_count']),
            eChartsConfig=dict(series=[dict(type='bar', color='#123456')])))
        chart = content.translate(*self.inputs(('chart', 'c1')))['assets'][0]['tiles'][0]['visual']
        self.assertEqual((chart['chart_type'], chart['y'][0]['target_id']), ('bar', 'omni.count'))
        self.chart['chartConfig'] = dict(type='big_number', config=dict(selectedField='sales_count'))
        kpi = content.translate(*self.inputs(('chart', 'c1')))['assets'][0]['tiles'][0]['visual']
        self.assertEqual((kpi['chart_type'], kpi['selectedField']['target_id']), ('kpi', 'omni.count'))

    def test_sql_chart_needs_pinned_reuse_and_never_emits_sql(self):
        sql = dict(uuid='q1', spaceUuid='s', name='SQL', sql='SELECT private_sql FROM raw', chartKind='bar', limit=4)
        self.raw['sqlCharts'] = [sql]
        args = self.inputs(('chart', 'q1'))
        missing = content.translate(*args)
        self.assertTrue(missing['blockers'])
        self.assertNotIn('private_sql', json.dumps(missing))
        native = dict(explore='sales', sql_sha256=digest(sql['sql']), content_sha256=digest(sql))
        self.bindings.append(dict(kind='sql_chart', source_id='sql_chart/q1', target_id='view.qa',
                                  status='reuse', assets=['chart:q1'], evidence_sha256='a'*64,
                                  definition=dict(native=native)))
        result = content.translate(*args)
        self.assertFalse(result['blockers'])
        self.assertEqual(result['assets'][0]['tiles'][0]['query'], {'target_id':'view.qa', 'limit':4})
        self.assertNotIn('private_sql', json.dumps(result))
        native['sql_sha256'] = 'b'*64
        self.assertTrue(content.translate(*args)['blockers'])

    def test_unsupported_behaviors_require_specific_reversible_exclusions(self):
        self.doc.update(alerts=['owner'], writeback=True, scheduledDeliveries=['x'], embeds=['private'])
        data = self.inputs()
        result = content.translate(*data)
        holds = [i for i in result['items'] if i['status'] == 'blocked']
        self.assertEqual({i['feature'] for i in holds}, {'alert', 'delivery', 'writeback', 'embed'})
        decisions = {i['id']:dict(owner='Analyst', reason='Retain separately') for i in holds}
        reviewed = content.translate(*data, exclusions=decisions)
        self.assertFalse(reviewed['blockers'])
        self.assertEqual(len([i for i in reviewed['items'] if i['status'] == 'excluded']), 4)
        self.assertEqual(content.translate(*data), result)
        with self.assertRaisesRegex(ValueError, 'invalid_exclusion'):
            content.translate(*data, exclusions={holds[0]['id']:dict(reason='Skip')})
        self.doc['name'] = 'Revised'
        with self.assertRaisesRegex(ValueError, 'stale_exclusion'):
            content.translate(*self.inputs(), exclusions=decisions)

    def test_unmapped_field_and_access_holds_cannot_be_excluded(self):
        self.query['metrics'] = ['sales_other']
        self.assertTrue(content.translate(*self.inputs())['blockers'])
        self.bindings[-1]['assets'] = ['chart:c1']
        result = content.translate(*self.inputs())
        item = next(i for i in result['items'] if i['feature'] == 'access')
        with self.assertRaisesRegex(ValueError, 'invalid_exclusion'):
            content.translate(*self.inputs(), exclusions={item['id']:dict(owner='Analyst', reason='Skip')})

    def test_text_and_links_preserve_content_without_executing_source(self):
        tile = dict(uuid='text', type='markdown', properties=dict(content='See [Guide](https://example.org/guide)'))
        self.doc['tiles'].append(tile)
        result = content.translate(*self.inputs())
        self.assertEqual(result['assets'][0]['tiles'][-1]['links'][0]['url'], 'https://example.org/guide')
        tile['properties']['content'] = '<script>never_export()</script>'
        bad = content.translate(*self.inputs())
        self.assertNotIn('never_export', json.dumps(bad))
        self.assertTrue(bad['blockers'])

    def test_custom_visual_and_raw_calculation_are_not_executed_or_silently_downgraded(self):
        self.chart['chartConfig'] = dict(type='custom', config=dict(js='secret_fn()'))
        self.query['tableCalculations'] = [dict(name='custom', sql='SELECT hidden_formula')]
        result = content.translate(*self.inputs())
        self.assertEqual({i['feature'] for i in result['items'] if i['status'] == 'blocked'}, {'calculation','visual'})
        self.assertNotIn('secret_fn', json.dumps(result))
        self.assertNotIn('hidden_formula', json.dumps(result))

    def test_stale_wrong_source_and_unconfirmed_input_rejected(self):
        for change in (dict(method='importer'), dict(mode='net-new'), dict(mode='refactor'), dict(source_platform='sigma'),
                       dict(selected=[dict(asset_type='dashboard', asset_id='d1', priority=1, decision='Defer')])):
            inv, wave, report = self.inputs()
            wave.update(change)
            report.update(wave_sha256=digest(wave))
            with self.assertRaises(ValueError):
                content.translate(inv, wave, report)
        inv, wave, report = self.inputs()
        inv['assets'][0]['definition']['name'] = 'edited'
        with self.assertRaisesRegex(ValueError, 'stale_content_inputs'):
            content.translate(inv, wave, report)


if __name__ == '__main__':
    unittest.main()
