"""Isolated Lightdash captures. Fixtures contain no real projects or connections."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import secrets
import unittest


ROOT = Path(__file__).resolve().parents[1] / 'skills'


def load(skill, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / skill / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


capture = load('omni-artifact-translator', 'lightdash_capture').capture
register = load('omni-artifact-accelerator', 'migration_register')


def snapshot():
    return dict(schema='lightdash-snapshot.v1', instance='example', project_id='p1',
                revision='r1', scope='sales', captured_at='2026-01-01T00:00:00Z', coverage='complete',
                spaces=[dict(uuid='s1', slug='general', access={'groups': []})],
                dashboards=[dict(uuid='d1', name='Café', slug='sales', spaceSlug='general',
                                 tabs=[dict(uuid='tab1', slug='bar', order=1)],
                                 tiles=[dict(uuid='t1', type='saved_chart', tabUuid='tab1',
                                             properties={'savedChartUuid': 'c1'}),
                                        dict(uuid='t2', type='saved_chart', tabSlug='bar',
                                             properties={'chartSlug': 'orders'})],
                                 filters={'dimensions': [{'target': {'tableName': 'dates', 'fieldId': 'dates_week'},
                                                          'tileTargets': {'t1': False}}]})],
                charts=[dict(uuid='c1', name='Café', slug='orders', spaceSlug='general',
                             metricQuery=dict(exploreName='orders', dimensions=['orders_date'],
                                              metrics=['orders_count'], limit=10),
                             chartConfig={'type': 'table'})])


def dashboard(inventory):
    return next(a for a in inventory['assets'] if a['asset_type'] == 'dashboard')


def as_pages():
    obj = snapshot()
    obj['access'] = 'read_only_listing'
    obj['identities'] = {'spaces': {'general': 's1'}, 'charts': {'orders': 'c1'}, 'dashboards': {'sales': 'd1'}}
    spaces = obj.pop('spaces')
    del spaces[0]['uuid']
    obj['pages'] = []
    for key in ('dashboards', 'charts'):
        rows = obj.pop(key)
        del rows[0]['uuid']
        result = {key: rows, 'spaces': spaces, 'total': 1, 'offset': 0, 'missingIds': []}
        obj['pages'].append({'status': 'ok', 'results': result})
    return obj


class LightdashCaptureTests(unittest.TestCase):
    def test_inventory_keeps_stable_ids_placements_and_exact_evidence(self):
        raw = snapshot()
        copy = deepcopy(raw)
        result = capture(raw)
        register.validate_inventory(result)
        self.assertEqual(raw, copy)
        body = json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        self.assertEqual(result['source_sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual((result['schema'], result['platform'], result['coverage'], result['issues']),
                         ('lightdash-inventory.v1', 'lightdash', 'complete', []))
        self.assertEqual(len(result['assets']), 2)
        self.assertEqual(result['access'], 'approved_export')
        doc = dashboard(result)
        self.assertEqual(doc['dependencies'], ['chart:c1', 'table:dates', 'table:orders'])
        self.assertEqual([(p['tile_id'], p['tab_id'], p['chart_id']) for p in doc['placements']],
                         [('t1', 'tab1', 'c1'), ('t2', 'tab1', 'c1')])
        raw['dashboards'][0]['filters'].clear()
        self.assertEqual(doc['definition'], copy['dashboards'][0])

    def test_same_title_is_not_identity_and_renaming_keeps_workbook_keys(self):
        raw = snapshot()
        first = capture(raw)
        raw['dashboards'][0].update(name='Changed', slug='changed')
        after = capture(raw)
        self.assertEqual(first['instance'], after['instance'])
        self.assertEqual(dashboard(first)['asset_id'], dashboard(after)['asset_id'])
        self.assertNotEqual(dashboard(first)['content_sha256'], dashboard(after)['content_sha256'])
        for key in ('project_id', 'instance'):
            self.assertNotEqual(first['instance'], capture(dict(raw, **{key: 'other'}))['instance'])

    def test_code_pages_bind_scoped_slug_only_tiles_tabs_and_resources(self):
        raw = as_pages()
        doc = raw['pages'][0]['results']['dashboards'][0]
        doc['tabs'] = [dict(slug='bar')]
        doc['tiles'] = [dict(tileSlug='tile', tabSlug='bar', type='saved_chart', properties={'chartSlug': 'orders'})]
        result = capture(raw)
        self.assertEqual(result['coverage'], 'complete')
        self.assertEqual(result['access'], 'read_only_listing')
        self.assertEqual(dashboard(result)['space_id'], 's1')
        first = dashboard(result)['placements'][0]
        self.assertEqual(first['chart_id'], 'c1')
        self.assertTrue(first['tile_id'] and first['tab_id'])
        raw['identities']['dashboards']['sales'] = 'd2'
        second = dashboard(capture(raw))['placements'][0]
        self.assertNotEqual(first['tile_id'], second['tile_id'])
        self.assertNotEqual(first['tab_id'], second['tab_id'])

    def test_code_without_trusted_identity_never_invents_asset_ids(self):
        raw = as_pages()
        del raw['identities']
        out = capture(raw)
        self.assertEqual((out['assets'], out['coverage']), ([], 'partial'))

    def test_pagination_requires_every_offset_and_no_gaps_or_overlap(self):
        raw = as_pages()
        page = raw['pages'][1]
        page['results']['total'] = 2
        self.assertEqual(capture(raw)['coverage'], 'partial')
        extra = deepcopy(page)
        extra['results']['charts'][0].update(uuid='c2', slug='other')
        raw['pages'].insert(0, extra)
        for offset in (0, 2):
            extra['results']['offset'] = offset
            self.assertEqual(capture(raw)['coverage'], 'partial')
        extra['results']['offset'] = 1
        self.assertEqual(capture(raw)['coverage'], 'complete')
        extra['results']['total'] = False
        self.assertEqual(capture(raw)['coverage'], 'partial')
        extra['revision'] = 'another-version'
        with self.assertRaisesRegex(ValueError, 'page_scope_mismatch'):
            capture(raw)

    def test_unreadable_spaces_and_errors_are_explicit_without_echoing_errors(self):
        raw = as_pages()
        for key in ('missingIds', 'missingSlugs', 'skipped', 'inaccessibleSpaces'):
            attempt = deepcopy(raw)
            attempt['pages'][0]['results'][key] = ['redacted-value']
            self.assertEqual(capture(attempt)['coverage'], 'partial')
        raw['pages'].append(dict(status='error', error={'message': 'private-details'}))
        result = capture(raw)
        self.assertEqual(result['coverage'], 'partial')
        self.assertNotIn('private-details', repr(result))
        self.assertEqual(capture(dict(snapshot(), coverage='partial'))['coverage'], 'partial')
        self.assertEqual(capture(dict(snapshot(), dashboards=[], charts=[]))['coverage'], 'partial')

    def test_collision_wrong_project_and_missing_dependencies(self):
        raw = snapshot()
        raw['charts'].append(dict(raw['charts'][0], uuid='c2'))
        result = capture(raw)
        self.assertEqual(result['coverage'], 'partial')
        self.assertIn('unresolved_chart', dashboard(result)['issues'])
        raw['charts'][1].update(uuid='c1', name='Conflict')
        self.assertFalse(any(a['asset_type'] == 'chart' for a in capture(raw)['assets']))
        raw['charts'][1].update(projectUuid='other')
        with self.assertRaisesRegex(ValueError, 'project_mismatch'):
            capture(raw)

    def test_unresolved_tabs_tiles_and_dependencies_are_held(self):
        for edit in (dict(uuid='t2'), dict(uuid=None), dict(type='data_app'),
                     dict(tabUuid='missing'), dict(properties={'chartSlug': 'missing'}),
                     dict(properties={'chartSlug': 'orders', 'savedChartUuid': 'other'})):
            raw = snapshot()
            raw['dashboards'][0]['tiles'][0].update(edit)
            self.assertEqual(capture(raw)['coverage'], 'partial')
        raw = snapshot()
        raw['dashboards'][0]['tabs'].append(dict(uuid='tab2', slug='bar'))
        self.assertIn('ambiguous_tab_slug', dashboard(capture(raw))['issues'])
        raw = snapshot()
        for tile in raw['dashboards'][0]['tiles']:
            tile.update(tileSlug='same')
        self.assertIn('ambiguous_tile_slug', dashboard(capture(raw))['issues'])

    def test_sql_is_inert_and_uses_a_distinct_dependency_kind(self):
        raw = snapshot()
        sql = 'SELECT *\nFROM orders WHERE id = 1'
        raw['sqlCharts'] = [dict(uuid='q1', name='Query', spaceUuid='s1', slug='query', sql=sql)]
        raw['dashboards'][0]['tiles'].append(dict(uuid='t3', type='sql_chart', properties={'savedSqlUuid': 'q1'}))
        result = capture(raw)
        self.assertEqual(result['coverage'], 'complete')
        self.assertIn('chart:q1', dashboard(result)['dependencies'])
        self.assertEqual(next(a for a in result['assets'] if a['asset_id'] == 'q1')['definition']['sql'], sql)
        raw['sqlCharts'][0]['uuid'] = 'c1'
        self.assertIn('ambiguous_chart_identity', capture(raw)['issues'])

    def test_incomplete_definitions_are_not_certified(self):
        for key in ('metricQuery', 'chartConfig'):
            raw = snapshot()
            del raw['charts'][0][key]
            result = capture(raw)
            self.assertIn('incomplete_chart:c1', dashboard(result)['issues'])
        raw = snapshot()
        raw['charts'][0]['chartConfig'] = {'type': 'data_app_viz'}
        self.assertEqual(capture(raw)['coverage'], 'partial')
        self.assertEqual(capture(dict(snapshot(), spaces=[]))['coverage'], 'partial')

    def test_refuse_malformed_or_sensitive_records_with_fixed_errors(self):
        marker = secrets.token_hex(12)
        for edit in (dict(schema='other'), dict(access='publish'), dict(charts=[marker]),
                     dict(identities={'charts': {'orders': 9}}), dict(revision=None),
                     dict(clientSecret=marker), dict(coverage='unknown'),
                     dict(metadata={'LIGHTDASH_API_KEY': marker})):
            with self.assertRaises(ValueError) as err:
                capture(dict(snapshot(), **edit))
            self.assertNotIn(marker, str(err.exception))


if __name__ == '__main__':
    unittest.main()
