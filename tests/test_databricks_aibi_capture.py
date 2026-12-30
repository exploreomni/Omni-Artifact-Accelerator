"""Synthetic Lakeview fixtures. These checks exercise only offline JSON inventory."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest


FILE = (Path(__file__).resolve().parents[1] / 'skills' / 'omni-artifact-translator' /
        'scripts' / 'databricks_aibi_capture.py')
SPEC = importlib.util.spec_from_file_location('databricks_aibi_capture', FILE)
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)

CONTEXT = dict(instance='workspace-a', captured_at='2026-03-31T10:30:00Z',
               dashboard_id='d1', revision='v4', title='Café activity')
LISTING = {'activity': ['count', 'trend', 'detail', 'region', 'date'], 'reference': ['fixed', 'note']}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def widget(name, kind, y):
    query = dict(datasetName='activity_data', fields=[dict(name='total', expression='SUM(events)')],
                 disaggregated=False, orders=[dict(fieldName='total', direction='DESC')], limit=10)
    spec = dict(widgetType=kind, version=3 if kind in ('line', 'bar') else 2,
                encodings=dict(value=dict(fieldName='total')), conditionalFormats=[dict(value=0)])
    if kind.startswith('filter-'):
        if name == 'date':
            query.pop('fields')
            query['parameters'] = [dict(name='as_of', keyword='as_of')]
            binding = dict(parameterName='as_of')
        else:
            query['fields'] = [dict(name='region', expression='region')]
            binding = dict(fieldName='region')
        spec['encodings'] = dict(fields=[dict(queryName='main', **binding)])
    return dict(widget=dict(name=name, spec=spec, queries=[dict(name='main', query=query)]),
                position=dict(x=0, y=y, width=4, height=1), mobilePosition=dict(x=0, y=y, width=2, height=1))


def definition():
    dataset = dict(name='activity_data', queryLines=['SELECT region, events\n', 'FROM demo.activity\n',
                                                     'WHERE day <= :as_of'],
                   columns=[dict(name='events', displayName='Events')],
                   parameters=[dict(keyword='as_of', dataType='DATE')])
    charts = [widget('count', 'counter', 0), widget('trend', 'line', 1), widget('detail', 'table', 2)]
    controls = [widget('region', 'filter-multi-select', 3), widget('date', 'filter-date-picker', 4)]
    reference = widget('fixed', 'bar', 0)
    reference['widget']['spec']['ignoredFilters'] = ['region']
    note = dict(widget=dict(name='note', multilineTextboxSpec=dict(lines=['Show the reference total.'])),
                position=dict(x=1, y=1, width=1, height=1))
    return dict(datasets=[dataset], pages=[dict(name='activity', layout=charts + controls),
                                         dict(name='reference', layout=[reference, note])])


def read(data=None, **options):
    args = dict(CONTEXT, expected=LISTING)
    args.update(options)
    return reader.capture(encode(definition() if data is None else data), **args)


class DatabricksCaptureTests(unittest.TestCase):
    def test_one_dataset_four_consumers_two_controls_and_text(self):
        data = definition()
        inventory = read(data)
        self.assertEqual(inventory['coverage'], 'complete')
        self.assertEqual(inventory['issues'], [])
        self.assertEqual(inventory['schema'], 'databricks-aibi-inventory.v1')
        asset, = inventory['assets']
        self.assertFalse(asset['provisional'])
        self.assertEqual(asset['dependencies'], ['dataset:activity_data'])
        dataset, = asset['datasets']
        self.assertEqual(dataset['sql'], 'SELECT region, events\nFROM demo.activity\nWHERE day <= :as_of')
        self.assertEqual(dataset['fields'], data['datasets'][0]['columns'])
        self.assertEqual(dataset['parameters'][0]['keyword'], 'as_of')
        placements = asset['placements']
        self.assertEqual(len({p['id'] for p in placements}), 7)
        charts = [p for p in placements if p['kind'] in ('counter', 'line', 'table', 'bar')]
        self.assertEqual([p['dataset_ids'] for p in charts], [['activity_data']] * 4)
        self.assertEqual([p['definition'] for p in placements],
                         [entry for page in data['pages'] for entry in page['layout']])
        self.assertEqual(placements[3]['control']['bindings'][0]['type'], 'fields')
        self.assertEqual(placements[4]['control']['bindings'][0]['type'], 'parameters')
        self.assertEqual(placements[4]['control']['scope'], 'page')
        self.assertEqual(placements[-1]['kind'], 'text')
        data['pages'][0]['layout'].reverse()
        self.assertEqual(placements[0]['id'], read(data)['assets'][0]['placements'][4]['id'])

    def test_raw_bytes_bom_provisional_identity_and_separate_digests(self):
        data = definition()
        raw = b'\xef\xbb\xbf' + json.dumps(data, indent=2).replace('\n', '\r\n').encode()
        inventory = reader.capture(raw, instance='workspace-a', captured_at=CONTEXT['captured_at'])
        self.assertEqual(inventory['source_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertNotEqual(inventory['source_sha256'], read(data)['source_sha256'])
        self.assertEqual(inventory['normalized_sha256'], read(data)['normalized_sha256'])
        self.assertEqual(inventory['coverage'], 'partial')
        self.assertTrue(inventory['assets'][0]['provisional'])
        self.assertTrue(inventory['assets'][0]['asset_id'].startswith('local:'))
        self.assertIn('independent_listing_required', inventory['issues'])

    def test_get_envelope_retains_draft_timestamp_and_rejects_drift(self):
        envelope = dict(dashboard_id='d1', etag='v4', display_name='Café activity',
                        lifecycle_state='ACTIVE', serialized_dashboard=json.dumps(definition()),
                        update_time='2026-03-21T00:00:00Z')
        captured = read(envelope)
        asset, = captured['assets']
        self.assertEqual(asset['source_updated_at'], envelope['update_time'])
        self.assertEqual(asset['captured_at'], CONTEXT['captured_at'])
        self.assertEqual(asset['version'], 'draft')
        self.assertEqual(captured['normalized_sha256'], read()['normalized_sha256'])
        self.assertNotEqual(captured['source_sha256'], read()['source_sha256'])
        for change in (dict(dashboard_id='other'), dict(etag='v5'), dict(lifecycle_state='TRASHED'),
                       dict(serialized_dashboard={}), dict(serialized_dashboard='{"pages":[],"pages":[]}'),
                       dict(pages=[]), dict(serialized_dashboard=json.dumps(envelope))):
            with self.assertRaises(ValueError):
                read(dict(envelope, **change))
        for document in (definition(), envelope, dict(dashboard_id='d1', publish_time='2026-01-01T00:00:00Z')):
            with self.assertRaisesRegex(ValueError, 'draft_only'):
                read(document, version='published')

    def test_missing_or_unexpected_members_are_located(self):
        data = definition()
        data['pages'].pop()
        data['pages'][0]['layout'].pop(1)
        data['pages'][0]['layout'][0]['widget']['name'] = 'additional'
        data['datasets'] = []
        result = read(data)
        self.assertEqual(result['coverage'], 'partial')
        for issue in ('missing_page:reference', 'missing_widget:activity/trend',
                      'unexpected_widget:activity/additional', 'missing_dataset:activity/detail/activity_data'):
            self.assertIn(issue, result['issues'])
        self.assertEqual(result['assets'][0]['dependencies'], ['dataset:activity_data'])

    def test_unknown_and_external_content_stays_inert_and_visible(self):
        data = definition()
        layout = data['pages'][0]['layout']
        layout[0]['widget']['spec']['version'] = 999
        layout[1]['widget']['spec']['widgetType'] = 'custom-vega-viz'
        layout[2]['widget'] = dict(name='detail', imageSpec=dict(url='https://example.invalid/cover'))
        data['pages'][1]['layout'][-1]['widget']['multilineTextboxSpec']['lines'] = ['Start another task.']
        result = read(data)
        self.assertEqual(result['coverage'], 'partial')
        self.assertEqual(result['issues'], ['image_reference_only:activity/detail',
                                            'unsupported_widget:activity/trend',
                                            'unsupported_widget_version:activity/count'])
        self.assertEqual(result['assets'][0]['placements'][2]['definition'], layout[2])
        self.assertEqual(result['assets'][0]['placements'][-1]['definition'], data['pages'][1]['layout'][-1])

    def test_object_types_and_unverified_sources(self):
        data = definition()
        for kind in ('table', 'view', 'local_metric_view', 'catalog_metric_view', 'unknown'):
            data['datasets'].append(dict(name=kind, datasetType=kind, fullName='demo.' + kind))
        asset, = read(data)['assets']
        self.assertEqual([v['kind'] for v in asset['datasets']],
                         ['sql', 'table', 'view', 'local_metric_view', 'catalog_metric_view', 'unknown'])
        self.assertEqual(asset['datasets'][1]['source_objects'], ['demo.table'])
        self.assertIn('unresolved_dataset:unknown', asset['issues'])

    def test_duplicate_identity_conflicting_query_and_invalid_metadata(self):
        for key in ('pages', 'datasets', 'layout', 'queries'):
            data = definition()
            layout = data['pages'][0]['layout']
            rows = data[key] if key in data else layout if key == 'layout' else layout[0]['widget']['queries']
            rows.append(deepcopy(rows[0]))
            with self.assertRaisesRegex(ValueError, 'duplicate_'):
                read(data)
        data = definition()
        data['datasets'][0]['query'] = 'SELECT 1'
        with self.assertRaisesRegex(ValueError, 'conflicting_queries'):
            read(data)
        for change in (dict(captured_at='2026-03-31'), dict(instance='https://example.invalid'),
                       dict(expected={'activity': ['count', 'count']}), dict(dashboard_id='')):
            with self.assertRaises(ValueError):
                read(**change)

    def test_malformed_unbounded_and_ambiguous_documents(self):
        sentinel = 'synthetic-label'
        for raw in (b'', b'\xff', encode(sentinel), b'{}', b'{"pages": [], "pages": []}',
                    b'{"pages": [], "datasets": [1]}', b'{"pages":[],"version":77}',
                    b'{"pages":[],"filters":[NaN]}', b'{"pages":[],"settings":{"value":1e999}}',
                    b'{"pages":[],"settings":{"value":' + b'5' * 129 + b'}}',
                    b'{"pages":[],"uiSettings":{"token":null}}', b'{"pages":[],"filters":["\\ud800"]}',
                    b'[' * (reader.MAX_DEPTH + 1) + b']' * (reader.MAX_DEPTH + 1),
                    b'[' + b'0,' * reader.MAX_ITEMS + b'0]', b' ' * (reader.MAX_BYTES + 1),
                    b'{"pages":[{"name":"synthetic-label"}],'):
            with self.assertRaises(ValueError) as caught:
                reader.capture(raw, **CONTEXT)
            self.assertNotIn(sentinel, str(caught.exception))
            self.assertTrue(str(caught.exception).startswith('databricks_aibi.'))

    def test_revalidate_reconstructs_only_the_declared_tree(self):
        for document in (dict(pages=[dict(name='blank')]), dict(pages=[], datasets=[]), definition()):
            original = read(document)
            self.assertEqual(reader.validate_inventory(json.loads(encode(original))), original)
        for change in ('dataset', 'widget', 'layout', 'page', 'dependency', 'expected', 'omitted', 'digest'):
            item = json.loads(encode(read()))
            asset, = item['assets']
            if change == 'dataset':
                asset['datasets'][0]['sql'] = 'SELECT 1'
            elif change == 'widget':
                asset['placements'][0]['definition']['widget']['spec']['version'] = 4
            elif change == 'layout':
                asset['pages'][0]['placement_ids'].reverse()
            elif change == 'page':
                asset['pages'][0]['placement_ids'].extend(asset['pages'][1]['placement_ids'])
            elif change == 'dependency':
                asset['dependencies'].clear()
            elif change == 'expected':
                asset['expected']['activity'].remove('count')
            elif change == 'omitted':
                asset['placements'].pop()
            else:
                item['normalized_sha256'] = asset['normalized_sha256'] = '2' * 64
            with self.assertRaises(ValueError, msg=change):
                reader.validate_inventory(item)

    def test_global_control_and_unresolved_query_binding(self):
        data = definition()
        region = data['pages'][0]['layout'].pop(3)
        data['pages'].append(dict(name='filters', pageType='PAGE_TYPE_GLOBAL_FILTERS', layout=[region]))
        listing = deepcopy(LISTING)
        listing['activity'].remove('region')
        listing['filters'] = ['region']
        result = read(data, expected=listing)
        self.assertEqual(result['coverage'], 'complete')
        self.assertEqual(result['assets'][0]['placements'][-1]['control']['scope'], 'global')
        region['widget']['spec']['encodings']['fields'][0]['queryName'] = 'other'
        self.assertIn('unresolved_query_binding:filters/region', read(data, expected=listing)['issues'])

    def test_batch_aggregation_preserves_versions_and_rejects_scope_conflicts(self):
        first, second = read(), read(dashboard_id='d2', revision='v7', captured_at='2026-03-31T12:00:00Z',
                                     expected=None)
        result = reader.combine([second, first])
        self.assertEqual(result, reader.combine([first, second]))
        self.assertEqual(result['coverage'], 'partial')
        self.assertEqual(result['issues'], ['d2:independent_listing_required'])
        self.assertEqual([a['revision'] for a in result['assets']], ['v4', 'v7'])
        self.assertEqual(result['captured_at'], second['captured_at'])
        self.assertEqual(reader.combine([first]), first)
        self.assertNotEqual(result['source_sha256'], first['source_sha256'])
        for batch in ([], [first, first], [first, read(instance='workspace-b', dashboard_id='d2')],
                      [dict(first, coverage='partial')], [result]):
            with self.assertRaises(ValueError):
                reader.combine(batch)
        first['assets'][0]['title'] = 'Renamed'
        self.assertEqual(result['assets'][0]['title'], CONTEXT['title'])


if __name__ == '__main__':
    unittest.main()
