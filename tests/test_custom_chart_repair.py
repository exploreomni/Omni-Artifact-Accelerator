"""Offline synthetic coverage for repair planning and the qualified-host boundary."""
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


path = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/custom_chart_repair.py'
spec = importlib.util.spec_from_file_location('oaa_chart_repair_test', path)
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)
TARGET = {'origin': 'https://example.invalid', 'folder_id': 'team', 'document_id': 'report', 'owner_id': 'author'}
COPY = dict(TARGET, folder_id='private', document_id='rehearsal')
REQUEST = {'tile_key': '2', 'rule': 'vega-calendar-calculate', 'field_type': 'DATE', 'field': 'orders.day'}
MODULE = dict(REQUEST, tile_key='5', rule='module-calendar-read')
SAMPLES = {'2': {'date': '2030-07-15', 'value': 27, 'reference': 'independent-query:1', 'zone': 'America/Chicago'}}


def tile(renderer, config):
    return {'query': {'fields': ['orders.day'], 'topic': 'orders'}, 'visConfig': {
        'display': {'visible': True}, 'visConfig': {'visType': renderer, 'config': config}}}


def state():
    return {'queryPresentations': {'order': ['2', '5', '8'], 'data': {
        '2': tile('vegalite', {'spec': {'mark': 'bar', 'transform': [
            {'as': 'calendarDay', 'calculate': 'toDate(datum["orders.day"])'}]}}),
        '5': tile('omni-custom-vis', {'module': 'function chart(r) {\n  const d = new Date(r["orders.day"]);\n  return d;\n}\n',
                                    'prompt': 'preserve me', 'manifest': {'x': 1}}),
        '8': tile('bar', {'color': 'navy'})}}, 'controls': {'data': {}}, 'containers': [], 'name': 'Report'}


def capture(target, body, revision='r1', phase='published'):
    return {'phase': phase, 'target': dict(target, revision=revision), 'state': deepcopy(body)}


def draft_meta(parent, draft='working', branch=None):
    return {'identifier': draft, 'publishedIdentifier': parent, 'status': 'active', 'branch': branch,
            'createdBy': 'lead', 'lastEditedBy': 'editor', 'url': 'https://example.invalid/dashboards/working'}


class Host:
    def __init__(self):
        self.docs = {'report': capture(TARGET, state())}
        self.saved, self.intents, self.copies, self.drafts = {}, {}, {}, {}
        self.calls = []
        self.private = True
        self.bad_render = set()
        self.post_approval = self.after_staging = None

    def exclusive_edit(self, target):
        return nullcontext()

    def read_published(self, target):
        return deepcopy(self.docs[target['document_id']])

    def list_drafts(self, target):
        return [deepcopy(x[0]) for x in self.drafts.get(target['document_id'], {}).values()]

    def read_draft(self, target, draft):
        return deepcopy(self.drafts[target['document_id']][draft][1])

    def store_draft(self, target, body, key='working'):
        draft = dict(capture(target, body, phase='draft'), draft_id=key)
        self.drafts.setdefault(target['document_id'], {})[key] = (draft_meta(target['document_id'], key), draft)

    def archive_main_draft(self, target, draft):
        self.calls.append('archive')
        del self.drafts[target['document_id']][draft]

    def save_private(self, value):
        key = repair.digest(value)
        self.saved[key] = deepcopy(value)
        return key

    def load_private(self, ref):
        return deepcopy(self.saved[ref])

    def absent(self, target):
        return target['document_id'] not in self.docs

    def verify_private_destination(self, target):
        return self.private and target['folder_id'] == 'private'

    def create_private_copy(self, target, body, source, operation):
        self.calls.append('create')
        self.docs[target['document_id']] = capture(target, body)
        self.copies[target['document_id']] = repair.digest(operation)

    def verify_private_copy(self, target, op_id):
        return self.copies.get(target['document_id']) == op_id and self.private

    def effective_context(self, target):
        return {'model': 'demo', 'topic_scope_sha256': 'T', 'access_scope_sha256': 'S'}

    def field_type(self, target, revision, key, field):
        return 'date'

    def authorize(self, operation):
        if self.post_approval:
            self.post_approval(operation)
        return {'authorized': True, 'approver': 'test user', 'reference': 'host approval',
                'binding_sha256': repair.digest(operation)}

    def reserve_once(self, key, operation, approval):
        if key in self.intents:
            return False
        self.intents[key] = operation
        return True

    def read_known_row(self, target, key, reference):
        return {'date': '2030-07-15', 'value': 27}

    def observe_saved_query_and_render(self, target, key, reference, zone):
        actual = self.read_published(target)
        query = actual['state']['queryPresentations']['data'][key]['query']
        sample = {'date': '2030-07-15', 'value': 27}
        return {'target': actual['target'], 'tile_key': key, 'saved_query_sha256': repair.digest(query),
                'zone': 'America/Chicago', 'evidence': 'native observation', 'row_reference': 'independent-query:1',
                'query_row': sample, 'tooltip': sample, 'rendered_mark': {} if target['document_id'] in self.bad_render else sample}

    def stage_new_main_draft(self, target, payload, expected):
        self.calls.append('stage')
        doc = self.docs[target['document_id']]
        assert repair.digest(doc['state']) == expected
        value = repair.RepairWorkflow._with_patch(doc['state'], payload)
        if self.after_staging:
            self.after_staging(value)
        self.store_draft(target, value)
        return 'working'

    def publish_exact_main(self, target, draft_id, operation, pin):
        self.calls.append('publish')
        draft = self.read_draft(target, draft_id)
        assert repair.digest(draft) == pin
        self.docs[target['document_id']] = capture(target, draft['state'], revision='next-' + draft['target']['revision'])
        del self.drafts[target['document_id']][draft_id]

    def delete_created_copy(self, target, creation):
        self.calls.append('delete')
        assert self.verify_private_copy(target, creation)
        del self.docs[target['document_id']]


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.flow = repair.RepairWorkflow(self.host)
        self.original = self.host.read_published(TARGET)

    def rehearse(self):
        return self.flow.rehearse(TARGET, [REQUEST], COPY, SAMPLES)

    def test_exact_patch_preserves_both_renderer_envelopes(self):
        plan = repair.dry_run(self.original, [REQUEST, MODULE])
        self.assertEqual(self.original, self.host.read_published(TARGET))
        self.assertEqual(plan['writes'], 0)
        self.assertEqual([r['status'] for r in plan['rows']], ['proposed'] * 2)
        self.assertTrue(all('--- published' in r['owner_note'] for r in plan['rows']))
        fixed = self.flow._with_patch(self.original['state'], plan['payload'])
        self.assertEqual(repair.changes(self.original['state'], fixed), {'status': 'changed', 'tiles': ['2', '5'], 'sections': []})
        for key in ['2', '5']:
            self.assertEqual(fixed['queryPresentations']['data'][key]['query'],
                             self.original['state']['queryPresentations']['data'][key]['query'])
        config = fixed['queryPresentations']['data']['5']['visConfig']['visConfig']['config']
        self.assertEqual(config['manifest'], {'x': 1})
        self.assertEqual(config['prompt'], 'preserve me')
        self.assertIn(repair.INV.rules().JS_HELPERS.strip(), config['module'])
        rerun = repair.dry_run(capture(TARGET, fixed), [REQUEST, MODULE])
        self.assertEqual(rerun['payload'], {})
        self.assertEqual([r['status'] for r in rerun['rows']], ['already_patched'] * 2)

    def test_v2_flattened_readback_and_server_managed_fields(self):
        body = self.original['state']
        current = body['queryPresentations']['data']['2']
        inner = current['visConfig']['visConfig']
        current['visConfig']['visConfig'] = {'visType': inner['visType'], **inner['config']}
        current['model_extension_id'] = 'existing'
        self.host.docs['report'] = deepcopy(self.original)
        plan = repair.dry_run(self.original, [REQUEST])
        write = plan['payload']['queryPresentations']['data']['2']
        self.assertNotIn('model_extension_id', write)
        self.assertIn('config', write['visConfig']['visConfig'])
        native = self.flow._with_patch(body, plan['payload'])
        readback = native['queryPresentations']['data']['2']
        normalized = readback['visConfig']['visConfig']
        readback['visConfig']['visConfig'] = {'visType': normalized['visType'], **normalized['config']}
        readback['model_extension_id'] = 'existing'
        self.assertTrue(repair._matches_patch(body, plan['payload'], native))
        readback['model_extension_id'] = 'different'
        self.assertFalse(repair._matches_patch(body, plan['payload'], native))
        del readback['model_extension_id']
        readback['visConfig']['display']['visible'] = 1
        self.assertFalse(repair._matches_patch(body, plan['payload'], native))
        self.assertIn('2', repair.changes(body, native)['tiles'])

    def test_unmatched_ambiguous_and_timestamps_skip(self):
        t = self.original['state']['queryPresentations']['data']['2']['visConfig']['visConfig']['config']['spec']
        t['transform'] *= 2
        plan = repair.dry_run(self.original, [REQUEST, dict(MODULE, field_type='TIMESTAMP'),
                                                dict(REQUEST, tile_key='missing')])
        self.assertEqual(plan['payload'], {})
        self.assertTrue(all(r['status'] == 'skipped' for r in plan['rows']))
        t['transform'].clear()
        self.assertEqual(repair.dry_run(self.original, [REQUEST])['rows'][0]['status'], 'skipped')

    def test_draft_conflict_is_scoped_in_three_document_batch(self):
        self.host.store_draft(TARGET, state())
        targets = [dict(TARGET, document_id='one'), TARGET, dict(TARGET, document_id='three')]
        completed, blocked = [], []
        for target in targets:
            try:
                repair.require_no_main_draft(self.host, target)
                completed.append(target['document_id'])
            except repair.DraftConflict as e:
                blocked.append(e.report)
        self.assertEqual(completed, ['one', 'three'])
        meta = blocked[0]['drafts'][0]
        self.assertEqual((meta['draft_id'], meta['created_by'], meta['last_edited_by']), ('working', 'lead', 'editor'))
        self.assertTrue(meta['ui_url'].endswith('/working'))
        report = repair.draft_status([draft_meta('report', branch={'id': 'feature'})], document_id='report')
        self.assertEqual(report['status'], 'clear')
        self.assertTrue(repair.DraftConflict.from_409(self.host, targets[0]).report['identity_unresolved'])

    def test_rebuild_only_accepts_its_host_verified_named_draft(self):
        self.host.store_draft(TARGET, state())
        observed = self.host.read_draft(TARGET, 'working')
        pin = {'draft_id': 'working', 'operation_sha256': 'scoped-operation', 'snapshot_sha256': repair.digest(observed)}
        self.host.verify_authorized_main_draft = lambda t, p: p == pin
        accepted = repair.require_no_main_draft(self.host, TARGET, authorized_draft=pin)
        self.assertEqual(accepted['status'], 'authorized_named_draft')
        with self.assertRaises(repair.DraftConflict):
            repair.require_no_main_draft(self.host, TARGET, authorized_draft=dict(pin, operation_sha256='another'))
        with self.assertRaises(repair.DraftConflict):
            repair.require_no_main_draft(self.host, TARGET, authorized_draft=dict(pin, snapshot_sha256='stale'))

    def test_archive_backs_up_full_changed_or_unchanged_draft(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                host, body = Host(), state()
                if changed:
                    body['controls']['data']['new'] = {}
                    body['queryPresentations']['data']['8']['query']['topic'] = 'new topic'
                host.store_draft(TARGET, body)
                workflow = repair.RepairWorkflow(host)
                inspection = workflow.inspect_draft(TARGET, 'working')
                result = inspection['comparison']
                self.assertEqual(result['status'], 'changed' if changed else 'no_changes')
                if changed:
                    self.assertEqual((result['tiles'], result['sections']), (['8'], ['controls']))
                receipt = workflow.archive_reviewed_draft(inspection['archive_snapshot'])
                self.assertEqual(host.load_private(receipt)['data']['approval']['approver'], 'test user')
                self.assertEqual(host.load_private(inspection['archive_snapshot'])['data']['draft']['state'], body)

    def test_archive_preserves_changed_draft(self):
        self.host.store_draft(TARGET, state())
        ref = self.flow.inspect_draft(TARGET, 'working')['archive_snapshot']
        self.host.post_approval = lambda op: self.host.store_draft(TARGET, dict(state(), name='new edit'))
        with self.assertRaisesRegex(ValueError, 'draft_changed'):
            self.flow.archive_reviewed_draft(ref)
        self.assertEqual(self.host.calls, [])

    def test_authorized_rehearsal_publication_rollback_and_cleanup(self):
        result = self.rehearse()
        self.assertEqual(result['status'], 'rehearsed')
        published = self.flow.publish_rehearsed(result['rehearsal'])
        self.assertEqual(published['status'], 'verified')
        self.assertEqual(self.host.calls, ['create', 'stage', 'publish'])
        self.host.docs['report']['state']['name'] = 'Retain unrelated edit'
        self.assertEqual(self.flow.rollback(published['write_evidence'])['status'], 'verified_readback')
        self.assertEqual(self.host.docs['report']['state'], dict(state(), name='Retain unrelated edit'))
        self.flow.cleanup_copy(result['copy_evidence'])
        self.assertTrue(self.host.absent(COPY))
        self.assertFalse(self.host.absent(TARGET))

    def test_private_destination_and_render_are_checked_before_live(self):
        self.host.private = False
        with self.assertRaisesRegex(ValueError, 'private_destination'):
            self.rehearse()
        self.assertEqual(self.host.calls, [])
        self.host.private = True
        self.host.bad_render = {'rehearsal'}
        result = self.rehearse()
        self.assertEqual(result['status'], 'copy_observation_held')
        self.assertNotIn('rehearsal', result)
        self.assertEqual(self.host.calls, ['create'])
        self.flow.cleanup_copy(result['copy_evidence'])

    def test_live_changed_after_rehearsal_or_approval(self):
        result = self.rehearse()
        self.host.post_approval = lambda op: self.host.docs['report']['state'].update(name='new')
        with self.assertRaisesRegex(ValueError, 'target_changed_after_approval'):
            self.flow.publish_rehearsed(result['rehearsal'])
        with self.assertRaisesRegex(ValueError, 'source_changed_since_rehearsal'):
            self.flow.publish_rehearsed(result['rehearsal'])
        self.assertEqual(self.host.calls, ['create'])

    def test_unrelated_staged_edit_holds_before_publication(self):
        result = self.rehearse()
        self.host.after_staging = lambda state: state.update(description='unexpected')
        with self.assertRaisesRegex(ValueError, 'staged_readback'):
            self.flow.publish_rehearsed(result['rehearsal'])
        self.assertEqual(self.host.calls, ['create', 'stage'])
        self.assertEqual(self.host.docs['report'], self.original)

    def test_combined_repair_surfaces_cleanup_on_native_observation_failure(self):
        self.host.bad_render.add('rehearsal')
        result = self.flow.run_reviewed(TARGET, [REQUEST], COPY, SAMPLES)
        self.assertEqual(result['status'], 'copy_observation_held')
        self.assertEqual(self.host.calls, ['create', 'delete'])
        self.assertIn('receipt', result)
        self.assertTrue(self.host.absent(COPY))

    def test_cleanup_error_remains_visible_in_retained_outcome(self):
        self.host.delete_created_copy = lambda target, creation: None
        result = self.flow.run_reviewed(TARGET, [REQUEST], COPY, SAMPLES)
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['cleanup'], 'pending')
        self.assertEqual(self.host.load_private(result['receipt'])['data']['copy_evidence'], result['copy_evidence'])

    def test_intervening_edits_stop_rollback_and_cleanup(self):
        result = self.rehearse()
        self.host.bad_render.add('report')
        delivery = self.flow.publish_rehearsed(result['rehearsal'])
        self.assertEqual(delivery['status'], 'live_observation_held')
        self.host.docs['report']['state']['queryPresentations']['data']['2']['edited'] = True
        with self.assertRaisesRegex(ValueError, 'intervening_tile_edit'):
            self.flow.rollback(delivery['write_evidence'])
        self.host.docs['rehearsal']['state']['name'] = 'adopted'
        with self.assertRaisesRegex(ValueError, 'copy_changed'):
            self.flow.cleanup_copy(result['copy_evidence'])

    def test_wrong_approval_and_ambiguous_write(self):
        authorize = self.host.authorize
        self.host.authorize = lambda operation: {'authorized': True, 'approver': 'someone'}
        with self.assertRaisesRegex(ValueError, 'exact_operation_approval'):
            self.rehearse()
        self.host.authorize = authorize
        result = self.rehearse()
        def uncertain(*args):
            raise TimeoutError()
        self.host.stage_new_main_draft = uncertain
        with self.assertRaises(TimeoutError):
            self.flow.publish_rehearsed(result['rehearsal'])
        with self.assertRaisesRegex(ValueError, 'reconciliation_required'):
            self.flow.publish_rehearsed(result['rehearsal'])


if __name__ == '__main__':
    unittest.main()
