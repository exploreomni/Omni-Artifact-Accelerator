"""Synthetic, offline AI/BI content review. No external services or target writes."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


_SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-translator/scripts/databricks_aibi_content.py'
spec = importlib.util.spec_from_file_location('databricks_aibi_content', _SCRIPT)
content = importlib.util.module_from_spec(spec)
spec.loader.exec_module(content)
flow, digest = content.flow, content.digest


def sample_inventory(asset_id='board', *, definition_only=False):
    """A synthetic DMA response for a reviewed draft. No source expression goes in a proposal."""
    query = dict(datasetName='activity', fields=[dict(name='region', expression='region_code')])

    def placement(name, kind, y):
        return dict(position=dict(x=0, y=y, width=2, height=2), widget=dict(
            name=name, queries=[dict(name='main', query=query)],
            spec=dict(version=2, widgetType=kind, encodings=dict(fields=[dict(queryName='main', fieldName='region')]))))

    note = dict(position=dict(x=2, y=0, width=2, height=2),
                widget=dict(name='note', multilineTextboxSpec=dict(lines=['Sample annotation.'])))
    draft = dict(datasets=[dict(name='activity', datasetType='table', tableName='demo.events.activity',
                                fields=[dict(name='region')])],
                 pages=[dict(name='overview', layout=[placement('report', 'table', 0),
                                                      placement('choose', 'filter-single-select', 2), note]),
                        dict(name='detail', layout=[placement('report', 'table', 0)])])
    if definition_only:
        return draft
    inventory = content.source.reader.capture(
        json.dumps(draft).encode(), instance='workspace-a', captured_at='2026-04-01T00:00:00Z',
        dashboard_id=asset_id, revision='draft-1', expected={'overview': ['report', 'choose', 'note'],
                                                         'detail': ['report']})
    return inventory


def example(destination='app'):
    inventory = sample_inventory()
    context = dict(mode='migration', method='accelerator', source_platform='databricks_aibi',
                   selection='selected', treatment='preserve', coordinator='oaa', engagement_id='sample',
                   instance='workspace-a', source_version='draft', destination=destination,
                   model_id='model', scope_sha256=digest(inventory))
    receipt = flow.confirm_one(context, inventory, 'board', 'sample-choice')
    semantic = dict(schema='databricks-aibi-semantic.v1', instance='workspace-a', inventory_sha256=digest(inventory))
    model = dict(schema='omni-model-snapshot.v1', model_id='model', revision='model-1')
    wave = flow.wave(context, inventory, semantic, model, receipt)
    path = 'dashboard/board/dataset/activity'
    asset, = inventory['assets']
    dataset, = asset['datasets']
    records, consumers = [], []
    for p in asset['placements']:
        queries = []
        if p['queries']:
            queries.append(dict(query_id='main', dataset_id='activity', query_sha256=digest(p['queries'][0]['query']),
                                fields=[dict(id='region', expression_sha256=digest('region_code'), signals=[])],
                                has_parameters=False))
            consumers.append(p['id'])
        records.append(dict(asset_id='board', placement_id=p['id'], placement_sha256=digest(p),
                            page_id=p['page_id'], widget_id=p['widget_id'], kind=p['kind'],
                            status='review_behavior' if queries else 'retain_presentation',
                            dataset_ids=p['dataset_ids'], queries=queries))
    access = dict(policy_sha256=digest('viewer'), catalog=[], joins_sha256=digest({}))
    binding = dict(dataset_sha256=digest(dataset), access_sha256=digest(access), joins_sha256=digest({}), grain='event',
                   timezone='UTC', nulls='preserve')
    base = dict(asset_id='board', dataset_id='activity', status='reuse_candidate', evidence_sha256='a'*64)
    mappings = [dict(base, kind='access', definition=access, source_id=path + '/access',
                     target_id='policy', checks_sha256='b'*64),
                dict(base, kind='dimension', definition=dict(context_sha256=digest(binding),
                     field_sha256='c'*64, data_type='string', aggregation='none',
                     expression_sha256=digest('region_code')), source_id=path + '/dimension/region',
                     target_id='events.region')]
    dependency = dict(source_id=path, asset_id='board', dataset_id='activity', kind='table', context=binding,
                      placement_ids=consumers, status='review_required', gaps=['databricks.visibility_unverified'])
    cases = ['rows', 'totals', 'allowed', 'restricted', 'denied', 'missing_attribute']
    report = dict(flow._header(wave), mappings=mappings, proposals=[], blockers=[], placements=records,
                  dependencies=[dependency], tests=[dict(source_id=path, cases=cases)])
    return wave, inventory, report


class Content(unittest.TestCase):
    def test_direct_definitions_and_distinct_proof_obligations(self):
        for destination in ('dashboard', 'app', 'multiple'):
            inputs = example(destination)
            before = deepcopy(inputs)
            with patch('socket.socket.connect', side_effect=AssertionError('network')), \
                    patch('subprocess.Popen', side_effect=AssertionError('process')):
                result = content.build(*inputs)
                self.assertEqual(result, content.build(*inputs))
            self.assertEqual(before, inputs)
            self.assertEqual(result['destination'], destination)
            self.assertEqual(result['blockers'], [])
            self.assertEqual(result['native_validation'], 'not_run')
            self.assertTrue(all(result[k] is False for k in (*flow.OFFLINE, 'production_ready')))
            self.assertEqual(json.loads(json.dumps(result)), result)
            self.assertNotIn('Sample annotation', str(result))
            self.assertNotIn('region_code', str(result))
            items = result['items']
            self.assertEqual(len(items), len({i['id'] for i in items}))
            self.assertTrue(all(flow._pin(i['evidence_sha256']) for i in items))
            self.assertEqual([i['status'] for i in items if i['feature'] == 'dataset'], ['direct'])
            self.assertEqual([i['scope'] for i in items if i['feature'] == 'control'], ['page'])
            self.assertEqual([i['status'] for i in items if i['feature'] == 'placement'], ['approximation'] * 4)
            self.assertEqual(sum(i['feature'] == 'query' for i in items), 3)
            self.assertEqual(sum(i['feature'] == 'page' for i in items), 2)

    def test_only_static_content_can_be_excluded_and_scope_changes_expire_it(self):
        inputs = example()
        result = content.build(*inputs)
        note, = [i for i in result['items'] if i['excludable']]
        decision = dict(owner='owner-a', reason='Omit this annotation.')
        exclusion = {note['id']: decision}
        edited = content.build(*inputs, exclusions=exclusion)
        item, = [i for i in edited['items'] if i['status'] == 'excluded']
        self.assertEqual((item['id'], item['owner'], item['original_status']),
                         (note['id'], 'owner-a', 'approximation'))
        for row in result['items']:
            if row != note:
                with self.assertRaisesRegex(ValueError, 'invalid_exclusion'):
                    content.build(*inputs, exclusions={row['id']: decision})
        with self.assertRaisesRegex(ValueError, 'stale_exclusion'):
            content.build(*example('dashboard'), exclusions=exclusion)
        with self.assertRaisesRegex(ValueError, 'invalid_exclusion'):
            content.build(*inputs, exclusions={note['id']: dict(decision, owner='')})

    def test_model_holds_cannot_be_waived(self):
        for edit in ('access', 'field', 'comparison', 'gap', 'proposal', 'tests', 'binding', 'query'):
            with self.subTest(edit=edit):
                wave, inv, report = example()
                if edit == 'access':
                    report['mappings'].pop(0)
                elif edit == 'field':
                    report['mappings'].pop()
                elif edit == 'comparison':
                    report['mappings'][0].pop('checks_sha256')
                elif edit == 'gap':
                    report['dependencies'][0]['gaps'].append('parameter_bindings_unverified')
                elif edit == 'proposal':
                    report['proposals'].append(dict(action='review_shared_definition'))
                elif edit == 'tests':
                    report['tests'].clear()
                elif edit == 'query':
                    report['placements'][0]['queries'][0]['fields'][0]['id'] = 'other'
                else:
                    report['mappings'][1]['definition']['expression_sha256'] = digest('other')
                result = content.build(wave, inv, report)
                self.assertTrue(result['blockers'])
                with self.assertRaisesRegex(ValueError, 'invalid_exclusion'):
                    content.build(wave, inv, report, exclusions={
                        result['blockers'][0]: dict(owner='owner-a', reason='Check separately.')})

    def test_malformed_or_unselected_evidence_stops_review(self):
        for edit in ('duplicate', 'foreign', 'removed', 'wrong_type', 'changed', 'place', 'source', 'review'):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                wave, inv, report = example()
                if edit == 'duplicate':
                    report['mappings'].append(report['mappings'][0])
                elif edit == 'foreign':
                    report['placements'].append(dict(report['placements'][0], asset_id='outside'))
                elif edit == 'removed':
                    report['placements'].pop()
                elif edit == 'wrong_type':
                    report['target_write_authority'] = 0
                elif edit == 'changed':
                    report['dependencies'][0]['placement_ids'].pop()
                elif edit == 'place':
                    report['placements'][0]['page_id'] = 'detail'
                elif edit == 'source':
                    inv['assets'][0]['placements'][0]['kind'] = 'line'
                else:
                    report['wave_sha256'] = 'f'*64
                content.build(wave, inv, report)


if __name__ == '__main__':
    unittest.main()
