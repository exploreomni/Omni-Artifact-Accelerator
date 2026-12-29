"""Synthetic renderer decisions for migration dashboard export checks."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest


_spec = importlib.util.spec_from_file_location(
    'dashboard_export_policy', Path(__file__).resolve().parents[1]
    / 'skills/omni-artifact-accelerator/scripts/dashboard_export_policy.py')
policy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy)


def chart(renderer, **config):
    return {'type': 'query', 'query': {'fields': ['sales.units', 'sales.target']},
            'visConfig': {'visConfig': {'visType': renderer, 'config': config}}}


class DashboardExportPolicy(unittest.TestCase):
    def test_native_number_comparison_and_progress_use_markdown_config(self):
        units = {'field': {'name': 'sales.units'}}
        target = {'field': {'name': 'sales.target'}}
        for metric in ('comparison', 'progress'):
            sections = [{'type': 'number', 'config': {'field': units}},
                        {'type': metric, 'config': {'field': units, 'comparison': target}}]
            tile = chart('omni-kpi', markdownConfig=sections)
            for flattened in (False, True):
                with self.subTest(metric=metric, flattened=flattened):
                    if flattened:
                        inner = tile['visConfig']['visConfig']
                        inner.update(inner.pop('config'))
                    result = policy.review(tile)
                    self.assertEqual(result['kind'], 'native_kpi')
                    self.assertEqual(result['findings'], [])

    def test_static_headers_and_annotations_remain_available(self):
        for tile in ({'type': 'inline-text', 'text': 'Weekly sales'},
                     {'visConfig': {'visType': 'markdown', 'config': {'markdown': '**Overview**'}}}):
            result = policy.review(tile)
            self.assertEqual(result['kind'], 'static_text')
            self.assertEqual(result['findings'], [])

    def test_data_markdown_requires_review_without_disclosing_contents(self):
        for tile in (chart('markdown', markdown='**125**'),
                     chart('omni-markdown', html='<div>125</div>'),
                     chart('omni-kpi', markdownConfig=[{'type': 'markdown', 'config': {'text': '125'}}]),
                     {'type': 'markdown', 'text': '{{sales.units}}'}):
            result = policy.review(tile)
            self.assertEqual(result['kind'], 'markdown_data')
            self.assertEqual(result['findings'], ['markdown_chart_requires_review'])
            self.assertIn('native chart', result['guidance'])
            self.assertIn('Vega-Lite', result['guidance'])
            self.assertIn('drill', result['guidance'])
            self.assertNotIn('sales.units', json.dumps(result))
            self.assertNotIn('125', json.dumps(result))

    def test_protected_original_is_preserved_and_changes_hold(self):
        original = chart('markdown', markdown='{{sales.units}}')
        snapshot = copy.deepcopy(original)
        result = policy.review(snapshot, original, protected=True)
        self.assertEqual(result['kind'], 'markdown_data')
        self.assertEqual(result['findings'], [])
        changed = chart('markdown', markdown='{{sales.target}}')
        self.assertIn('markdown_chart_requires_review', policy.review(changed, original)['findings'])
        replacement = chart('vegalite', spec={'mark': 'bar'})
        self.assertEqual(policy.review(replacement, original, protected=True)['findings'],
                         ['protected_tile_changed'])
        self.assertEqual(original, snapshot)

    def test_code_renderers_preserve_their_separate_checks(self):
        for renderer, kind in (('vegalite', 'vega'), ('omni-custom-vis', 'custom_module'),
                               ('basic', 'native'), ('omni-table', 'native'), ('map', 'native')):
            result = policy.review(chart(renderer))
            self.assertEqual(result['kind'], kind)
            self.assertEqual(result['findings'], [])

    def test_unknown_or_ambiguous_renderer_holds_and_redacts(self):
        for tile in (None, {}, chart('unreviewed_visual'), {'visConfig': {'visConfig': []}},
                     chart('omni-kpi', markdownConfig=[{'type': 'other'}]),
                     {'visConfig': {'chartType': 'markdown', 'visConfig': {'visType': 'basic'}}}):
            result = policy.review(tile)
            self.assertEqual(result['findings'], ['unsupported_renderer'])
            self.assertNotIn('unreviewed_visual', json.dumps(result))


class DashboardExportLayout(unittest.TestCase):
    def setUp(self):
        self.tiles = {'1': chart('basic'), '2': chart('omni-table'),
                      'note': {'type': 'markdown', 'text': 'Monthly totals'}}
        self.stack = {'instanceKey': 'stack', 'metadata': {'attachedQueryKey': '1'}, 'children': [
            {'instanceKey': 'title', 'as': 'metadata', 'id': '1', 'format': 'name'},
            {'instanceKey': 'plot', 'as': 'chart', 'id': '1'}]}

    def layout(self, *nodes):
        return policy.layout({'queryPresentations': {'data': self.tiles}, 'containers': list(nodes)})

    def test_flat_layout_counts_each_stack_once_and_excludes_unplaced_tabs(self):
        note = {'instanceKey': 'subtitle', 'type': 'inline-text', 'text': 'Monthly totals'}
        repeated = {'instanceKey': 'repeat', 'metadata': {'attachedQueryKey': '1'},
                    'children': [{'id': '1', 'as': 'chart'}]}
        self.assertEqual(self.layout(self.stack, repeated, note), {'': {'stack': '1', 'repeat': '1'}})

    def test_page_hierarchy_reference_keys_and_attached_text(self):
        first = {'instanceKey': 'a', 'type': 'page', 'children': [
            {'instanceKey': 'grid', 'children': [self.stack, {'instanceKey': 'table', 'referenceKey': '2'}]}]}
        second = {'instanceKey': 'b', 'type': 'page', 'children': [
            {'instanceKey': 'detail', 'id': '1', 'as': 'chart'},
            {'instanceKey': 'rows', 'id': '2', 'as': 'table'},
            {'instanceKey': 'info', 'metadata': {'attachedQueryKey': 'note'}}]}
        self.assertEqual(self.layout({'children': [first, second]}),
                         {'a': {'stack': '1', 'table': '2'}, 'b': {'detail': '1', 'rows': '2', 'info': 'note'}})

    def test_linked_presentation_keeps_own_identity_and_must_resolve(self):
        self.tiles['copy'] = {'type': 'linked', 'sourceQueryPresentationKey': '1'}
        row = {'instanceKey': 'linked', 'referenceKey': 'copy'}
        self.stack['children'].append({'instanceKey': 'nested', 'metadata': {'attachedQueryKey': '2'}})
        self.assertEqual(self.layout(self.stack, row), {'': {'stack': '1', 'nested': '2', 'linked': 'copy'}})
        for target in ('copy', 'missing'):
            self.tiles['copy']['sourceQueryPresentationKey'] = target
            with self.assertRaises(ValueError):
                self.layout(row)

    def test_conflicting_or_missing_placements_require_review(self):
        for node in (self.stack, {'instanceKey': 'a', 'type': 'page'}, {'referenceKey': '1'},
                     {'instanceKey': 'other', 'referenceKey': 'missing'},
                     {'instanceKey': 'other', 'referenceKey': '2', 'as': 'table', 'id': '1'},
                     {'instanceKey': 'other', 'type': 'inline-text', 'text': '{{sales.units}}'},
                     {'children': {}}, {'metadata': []}):
            with self.subTest(node=node), self.assertRaises(ValueError):
                self.layout(self.stack, node)
        self.stack['children'][-1]['id'] = '2'
        with self.assertRaises(ValueError):
            self.layout(self.stack)


if __name__ == '__main__':
    unittest.main()
