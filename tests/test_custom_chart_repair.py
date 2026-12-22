"""Offline synthetic coverage for repair planning and the qualified-host boundary."""
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError


write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

path = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/custom_chart_repair.py'
spec = importlib.util.spec_from_file_location('oaa_chart_repair_test', path)
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)
project_spec = importlib.util.spec_from_file_location('repair_project_fixture', Path(__file__).with_name('private_project.py'))
projects = importlib.util.module_from_spec(project_spec)
project_spec.loader.exec_module(projects)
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


class LookerRepairTests(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.flow = repair.RepairWorkflow(self.host, looker=True)
        self.copy = dict(COPY,document_id='zz-rehearsal')
        self.doc = self.host.docs['report']
        self.tiles = self.doc['state']['queryPresentations']['data']
        self.args = TARGET, [REQUEST], self.copy, SAMPLES

    def test_cli_requires_opt_in_and_a_matching_migration(self):
        root = projects.private_project(self)
        project = {'schema_version':1,'kind':'omni_analyst_project','id':'repair','name':'test',
                   'sources':[],'artifacts':[],'decisions':[],'open_questions':[]}
        config = self.tiles['5']['visConfig']['visConfig']['config']
        config['module'] = config['module'].replace('new Date(', 'Date.parse(')
        requests = repair.looker_repair_requests('5',self.tiles['5'],'orders.day')
        write_utf8(root/'requests.json', json.dumps(requests))
        for mode, surface, platform, source, flag, status in (
            ('net-new','dashboard','looker','looker',True,None),
            ('migration','app','looker','looker',True,None),
            ('migration','dashboard','tableau','looker',True,None),
            ('migration','dashboard','looker','tableau',True,None),
            ('migration','dashboard','looker','looker',False,'skipped'),
            ('migration','dashboard','looker','looker',True,'proposed')):
            with self.subTest(mode=mode,surface=surface,platform=platform,source=source,flag=flag):
                project.update(mode=mode,surfaces=[surface],surface_routing={'source_platform':platform})
                write_utf8(root/'project.json', json.dumps(project))
                write_utf8(root/'published.json', json.dumps(dict(self.doc,source={'platform':source})))
                output = 'proposal-'+str(flag)+'.json'
                cmd = [sys.executable,'-I','-S','-B',str(path),'--project',str(root),
                       '--requests','requests.json','--published','published.json','--output',output]
                run = subprocess.run(cmd+(['--looker'] if flag else []),capture_output=True)
                self.assertEqual(run.returncode,2 if status is None else 0,run.stderr)
                if status is not None:
                    proposal = json.loads((root/output).read_bytes())
                    self.assertEqual(proposal['rows'][0]['status'],status)
                    self.assertEqual(proposal['writes'],0)
                else:
                    self.assertFalse((root/output).exists())

    def test_cli_explains_only_known_acl_refusals(self):
        root = projects.private_project(self)
        inherited = root.parent / 'inherited'
        inherited.mkdir()
        cmd = [str(path),'--project',str(inherited),'--requests','requests.json',
               '--published','published.json','--output','proposal.json']
        code = 'current_user_only_windows_acl_required'
        if sys.platform == 'win32':
            # Exercise the actual guard on a child inheriting its parent's DACL.
            run = subprocess.run([sys.executable,'-I','-S','-B',*cmd],capture_output=True,text=True)
            self.assertEqual(run.returncode,2)
            self.assertIn(code,run.stderr)
            self.assertNotIn(str(inherited),run.stderr)
            self.assertFalse((inherited/'proposal.json').exists())
        for reason in (code, 'private_windows_dacl_required', code + ': private detail'):
            with self.subTest(reason=reason), patch.object(sys,'argv',cmd), \
                    patch.object(sys,'stderr',new_callable=io.StringIO) as errors, \
                    patch.object(repair,'_module') as project, self.assertRaises(SystemExit) as stop:
                project.return_value.load_project.side_effect = ValueError(reason)
                repair.main()
            self.assertEqual(stop.exception.code,2)
            message = errors.getvalue()
            self.assertNotIn(str(inherited),message)
            self.assertNotIn('private detail',message)
            if reason.endswith('_required'):
                self.assertIn(code,message)
                self.assertIn('private local project folder',message)
            else:
                self.assertNotIn(code,message)

    def test_date_rules_are_explicit_single_match_and_preserve_number_semantics(self):
        config = self.tiles['5']['visConfig']['visConfig']['config']
        original = config['module']
        for expr, rule in (
            ('Date.parse(r["orders.day"])','module-calendar-parse'),
            ('ctx.column("orders.day")[0]','module-calendar-column'),
            ('new Date(ctx.column("orders.day")[0])','module-calendar-column-date'),
            ('Date.parse(ctx.column("orders.day")[0])','module-calendar-column-parse')):
            with self.subTest(expr=expr):
                config['module'] = original.replace('const d = new Date(r["orders.day"]);','const d = '+expr+';')
                requests = repair.looker_repair_requests('5',self.tiles['5'],'orders.day')
                self.assertEqual([req['rule'] for req in requests],[rule])
                self.assertFalse(repair.dry_run(self.doc,requests)['payload'])
                self.doc['tile_owners'] = {'5':'reviewer'}
                result = repair.dry_run(self.doc,requests,looker=True)
                row = result['rows'][0]
                self.assertEqual((row['status'],row['tile_owner']),('proposed','reviewer'))
                self.assertIn(expr,row['owner_note'])
                self.assertIn('oaaCalendarDate(',row['diff']['new'])
                self.assertEqual('?.getTime() ?? NaN' in row['diff']['new'],expr.startswith('Date.parse'))
                fixed = self.flow._with_patch(self.doc['state'],result['payload'])
                inner = fixed['queryPresentations']['data']['5']['visConfig']['visConfig']['config']
                self.assertEqual(inner['prompt'],config['prompt'])
                self.assertEqual(inner['manifest'],config['manifest'])
                again = repair.dry_run(capture(TARGET,fixed),requests,looker=True)
                self.assertEqual(again['rows'][0]['status'],'already_patched')
                self.assertFalse(again['payload'])
                config['module'] += '\n// later edit'
                stale = repair.dry_run(self.doc,requests,looker=True)
                self.assertEqual(stale['rows'][0]['reason'],'tile_changed_since_inventory')
                config['module'] += '\nconst other = '+expr+';\n'
                self.assertEqual(repair.looker_repair_requests('5',self.tiles['5'],'orders.day'),[])

    def test_typed_inventory_supplies_reviewable_repair_requests_for_both_renderers(self):
        self.doc['field_types'] = {key:{'orders.day':'date'} for key in ('2','5')}
        module = self.tiles['5']['visConfig']['visConfig']['config']
        module['module'] = module['module'].replace('new Date(', 'Date.parse(')
        project = {'mode':'migration','surfaces':['dashboard'],'surface_routing':{'source_platform':'looker'}}
        def page(*args):
            return {'records':[dict(TARGET,revision='r1')],'pageInfo':{'hasNextPage':False}}
        report = repair.INV.audit(TARGET['origin'],['team'],page,lambda *args:self.doc,{},{},'now',
                                  project=project,looker_repairs=repair.looker_repair_requests)
        requests = [row['repair_request'] for row in report['tiles']]
        self.assertEqual({r['rule'] for r in requests},{'vega-calendar-calculate','module-calendar-parse'})
        self.assertFalse(self.host.calls)
        result = self.flow.run_reviewed(TARGET,requests,self.copy,{**SAMPLES,'5':SAMPLES['2']})
        self.assertEqual(result['status'],'verified')
        self.assertEqual(self.host.calls,['create','stage','publish','delete'])

    def test_one_day_offset_is_removed_only_on_a_bound_normalized_date_axis(self):
        expression = 'timeFormat(datetime(year(datum.value), month(datum.value), date(datum.value) + 1), "%b %d")'
        spec = self.tiles['2']['visConfig']['visConfig']['config']['spec']
        spec.pop('transform')
        axis = {'field':'orders.day','type':'temporal','axis':{'labelExpr':expression}}
        spec['encoding'] = {'x':axis}
        requests = repair.looker_repair_requests('2',self.tiles['2'],'orders.day')
        self.assertEqual([r['rule'] for r in requests],['vega-calendar-axis-offset'])
        self.assertFalse(repair.dry_run(self.doc,requests)['payload'])
        result = repair.dry_run(self.doc,requests,looker=True)
        self.assertIn('Normalize the calendar axis',result['rows'][0]['owner_note'])
        fixed = self.flow._with_patch(self.doc['state'],result['payload'])
        current = fixed['queryPresentations']['data']['2']['visConfig']['visConfig']['config']['spec']
        channel = current['encoding']['x']
        self.assertEqual(channel['axis']['labelExpr'],'timeFormat(datum.value, "%b %d")')
        self.assertEqual(channel['type'],'temporal')
        self.assertEqual(channel['field'],current['transform'][0]['as'])
        self.assertEqual(current['transform'][0]['calculate'],repair.INV.rules().vega_local_date('datum["orders.day"]'))
        again = repair.dry_run(capture(TARGET,fixed),requests,looker=True)
        self.assertEqual(again['rows'][0]['status'],'already_patched')
        self.assertEqual(axis['axis']['labelExpr'],expression)
        spec['encoding']['y'] = deepcopy(axis)
        self.assertFalse(repair.looker_repair_requests('2',self.tiles['2'],'orders.day'))
        del spec['encoding']['y']
        axis['field'] = 'other.day'
        self.assertFalse(repair.looker_repair_requests('2',self.tiles['2'],'orders.day'))
        axis['field'] = 'orders.day'
        axis['axis']['labelExpr'] = expression.replace('+ 1','+ 2')
        self.assertFalse(repair.looker_repair_requests('2',self.tiles['2'],'orders.day'))
        spec.update(deepcopy(current))
        spec['encoding']['x']['axis']['labelExpr'] = expression
        result = repair.dry_run(self.doc,[dict(REQUEST,rule='vega-calendar-axis-offset')],looker=True)
        self.assertEqual(result['payload']['queryPresentations']['data'],{'2':fixed['queryPresentations']['data']['2']})

    def test_draft_without_metadata_stops_before_copy_and_requires_approval_even_when_identical(self):
        self.host.store_draft(TARGET,state())
        meta = self.host.drafts['report']['working'][0]
        for field in ('url','createdBy','lastEditedBy'):
            del meta[field]
        result = self.flow.run_reviewed(*self.args)
        self.assertEqual(result['status'],'blocked_by_draft')
        self.assertIn('receipt',result)
        item = result['draft']['drafts'][0]
        self.assertEqual(item['ui_url'],TARGET['origin']+'/dashboards/working')
        self.assertIsNone(item['created_by'])
        inspection = self.flow.inspect_draft(TARGET,'working')
        self.assertEqual(inspection['comparison']['status'],'no_changes')
        self.host.authorize = lambda op: None
        with self.assertRaisesRegex(ValueError,'approval_required'):
            self.flow.archive_reviewed_draft(inspection['archive_snapshot'])
        self.assertEqual(self.host.calls,[])
        self.assertEqual(self.host.read_draft(TARGET,'working')['state'],state())
        self.assertIsNone(repair.draft_status([meta],document_id='report',origin=TARGET['origin'])['drafts'][0]['ui_url'])
        self.assertEqual(repair.draft_status([dict(meta,hasDashboard=False)],document_id='report',
            origin=TARGET['origin'],looker=True)['drafts'][0]['ui_url'],TARGET['origin']+'/w/working')

    def test_late_409_records_conflicting_draft_and_cleans_only_our_copy(self):
        def conflict(*args):
            self.host.store_draft(TARGET,state())
            raise HTTPError('https://example.invalid',409,'conflict',{},io.BytesIO())
        self.host.stage_new_main_draft = conflict
        result = self.flow.run_reviewed(*self.args)
        self.assertEqual(result['status'],'blocked_by_draft')
        self.assertEqual(result['draft']['http_status'],409)
        self.assertEqual(result['draft']['drafts'][0]['draft_id'],'working')
        self.assertIn('working',self.host.drafts['report'])
        self.assertEqual(self.host.calls,['create','delete'])
        self.assertTrue(self.host.absent(self.copy))

    def test_interrupted_rehearsal_can_only_recover_exact_owned_copy_for_cleanup(self):
        original = self.host.read_published
        def lost(target):
            if target==self.copy:
                raise OSError('lost first readback')
            return original(target)
        self.host.read_published = lost
        result = self.flow.run_reviewed(*self.args)
        self.assertEqual((result['status'],result['cleanup']),('copy_reconciliation_required','pending'))
        intent = self.host.load_private(result['receipt'])['data']['copy_intent']
        self.host.read_published = original
        self.host.private = False
        with self.assertRaisesRegex(ValueError,'ownership_unverified'):
            self.flow.reconcile_copy(intent)
        self.host.private = True
        content = self.host.docs[self.copy['document_id']]['state']
        content['name'] = 'adopted'
        with self.assertRaisesRegex(ValueError,'copy_changed'):
            self.flow.reconcile_copy(intent)
        self.assertEqual(self.host.calls,['create'])
        content['name'] = 'Report'
        evidence = self.flow.reconcile_copy(intent)
        self.flow.cleanup_copy(evidence)
        self.assertEqual(self.host.calls,['create','delete'])
        self.assertTrue(self.host.absent(self.copy))
        self.assertEqual(self.host.read_published(TARGET),self.doc)

    def test_approval_and_observation_precede_live_patch_and_cleanup_is_separate(self):
        result = self.flow.run_reviewed(TARGET,[REQUEST],COPY,SAMPLES)
        self.assertEqual(result['reason'],'temporary_copy_identifier_required')
        self.assertEqual(self.host.calls,[])
        approved = []
        def capture_operation(op):
            approved.append(op)
        self.host.post_approval = capture_operation
        result = self.flow.run_reviewed(*self.args)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(self.host.calls,['create','stage','publish','delete'])
        self.assertEqual([op['action'] for op in approved],
                         ['create_rehearsal_copy','publish_chart_repair','delete_rehearsal_copy'])
        self.assertTrue(approved[0]['omit_folder'])
        self.assertIn('toDate',approved[0]['owner_notes'][0]['owner_note'])
        self.assertEqual(self.host.load_private(result['write_evidence'])['data']['baseline'],self.doc)

    def test_conflicting_source_and_timestamp_stop_before_creating_a_copy(self):
        self.doc['source'] = {'platform':'tableau'}
        report = self.flow.run_reviewed(*self.args)
        self.assertEqual(report['reason'],'conflicting_migration_source')
        self.doc['source'] = {'platform':'looker'}
        self.host.field_type = lambda *args: 'timestamp'
        report = self.flow.run_reviewed(*self.args)
        self.assertEqual(report['reason'],'independent_calendar_field_binding_required')
        self.assertFalse(self.host.calls)

    def test_model_scope_changed_during_approval_holds_live_write(self):
        def change_scope(op):
            if op['action']=='publish_chart_repair':
                self.host.effective_context = lambda target: {'model':'other'}
        self.host.post_approval = change_scope
        report = self.flow.run_reviewed(*self.args)
        self.assertEqual(report['reason'],'model_topic_or_effective_data_scope_changed')
        self.assertEqual(self.host.calls,['create','delete'])
        self.assertEqual(self.host.read_published(TARGET),self.doc)


class ScopedOperator(Host):
    """Synthetic HTTP shapes. Deliberately no network or real grants."""
    mode = 'simulation'
    origin = TARGET['origin']
    project_root = 'synthetic'
    destination = dict(COPY, document_id='zz-unique')

    def __init__(self):
        super().__init__()
        self.docs['report']['state']['modelId'] = 'demo'
        self.requests, self.archived = [], []
        self.deny = self.archive_fail = self.owner_override = self.stale = None
        self.cleanup_failed = self.conflict = False
        self.layer = 'a'*64

    def exclusive_edit(self,target):
        return nullcontext('exclusive')

    def confirm_absent(self,target):
        return self.absent(target)

    def confirm_draft_owner(self,op,approval):
        return op['action']=='archive_draft' and approval['approver']=='test user'

    def identify_snapshot(self,target,draft,workbook,pin):
        revision = self.docs[target['document_id']]['target']['revision']
        return dict(target=target, draft_id=draft, revision=revision, state_sha256=pin,
                    draft_owner_id=self.owner_override or 'test user', workbook_access_sha256='b'*64,
                    workbook_layer_sha256=self.layer if draft else 'a'*64)

    def authorize(self,op):
        return None if self.deny == op['action'] else super().authorize(op)

    def send_omni(self,request):
        self.requests.append(deepcopy(request))
        target, verb = request['target'], request['method']
        key, body, route = target['document_id'], request['body'], request['path']
        assert target in (TARGET, self.destination)
        def result(output, status=200):
            return dict(request_sha256=repair.digest(request), status=status, body=output)
        if verb != 'GET':
            assert request['lease']=='exclusive'
            op = self.intents[request['operation_sha256']]
            assert op['target']==target
        if route=='/api/v2/documents' and verb=='POST':
            assert 'folderId' not in body and body['identifier']==key and 'workbookModelId' not in body
            self.create_private_copy(target,{k:v for k,v in body.items() if k!='identifier'},TARGET,op)
            return result(dict(identifier=key,name=body['name']),201)
        if route=='/api/v1/documents/'+key and verb=='DELETE':
            if self.cleanup_failed:
                return result({},403)
            self.delete_created_copy(target,op['creation'])
            return result({'success':True})
        if route=='/api/v1/documents/'+key+'/drafts' and verb=='GET':
            return result([dict(r,draftOutOfDate=bool(self.stale)) for r in self.list_drafts(target)])
        if route=='/api/v1/documents/report/draft' and verb=='DELETE':
            assert body == {}
            self.archived = [dict(r,status='archived') for r in self.list_drafts(target)]
            self.archive_main_draft(target,'working')
            return result(dict(message='Draft deleted successfully'))
        if route=='/api/v1/documents/report/drafts?include=archived' and verb=='GET':
            return result([] if self.archive_fail else self.archived)
        if route=='/api/v2/documents/report/draft/working' and verb=='GET':
            return result(dict(self.read_draft(target,'working')['state'],draftOf={'identifier':'report'},
                               workbookModelId='draft-model'))
        if route=='/api/v2/documents/'+key and verb=='GET':
            if key not in self.docs:
                return result({},404)
            return result(dict(self.read_published(target)['state'],workbookModelId='model-'+key))
        if route=='/api/v2/documents/report/draft' and verb=='PATCH':
            if self.conflict:
                self.store_draft(TARGET,state())
                return result({},409)
            draft = self.stage_new_main_draft(target,body,op['baseline_sha256'])
            return result(dict(identifier=key,draftIdentifier=draft))
        if route=='/api/v2/documents/report/draft/publish' and verb=='POST':
            assert body is None
            previous = self.docs[key]['target']['revision']
            self.publish_exact_main(target,'working',op,repair.digest(self.read_draft(target,'working')))
            self.docs[key]['target']['revision'] = 'next-' + previous
            return result(dict(identifier=key))
        raise AssertionError((verb,route))


class ScopedTransportTests(unittest.TestCase):
    project = dict(mode='migration',surfaces=['dashboard'],surface_routing={'source_platform':'looker'})

    def setup_route(self):
        op = ScopedOperator()
        flow = repair.looker_repair_session(self.project,op,TARGET,op.destination)
        flow.host.workbook_check = lambda *args: {'status':'verified'}
        return op, flow

    def run_route(self,op,flow):
        return flow.run_reviewed(TARGET,[REQUEST],op.destination,SAMPLES)

    def test_private_cleanup_verified_before_exact_live_patch_and_workbook_readback(self):
        op, flow = self.setup_route()
        before = op.read_published(TARGET)
        call = []
        def verify(root,operator,original,current):
            call.append(current['state']['workbookModelId'])
            self.assertNotEqual(current['target']['revision'],original['target']['revision'])
            return {'status':'verified'}
        flow.host.workbook_check = verify
        result = self.run_route(op,flow)
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(call,['model-report'])
        self.assertEqual(result['transport_mode'],'simulation')
        op.mode = 'qualified_host'
        with self.assertRaisesRegex(ValueError,'wrong_transport_mode'):
            repair.looker_repair_session(self.project,op,TARGET,op.destination).rollback(result['write_evidence'])
        op.mode = 'simulation'
        self.assertEqual(op.calls,['create','delete','stage','publish'])
        self.assertEqual(repair.changes(before['state'],op.read_published(TARGET)['state'])['tiles'],['2'])
        self.assertEqual([req['method'] for req in op.requests if req['method']!='GET'],['POST','DELETE','PATCH','POST'])
        self.assertEqual(flow.rollback(result['write_evidence'])['status'],'verified_readback')
        self.assertEqual(op.read_published(TARGET)['state'],before['state'])

    def test_exact_inventory_fingerprint_survives_v2_read_shape_normalization(self):
        op, flow = self.setup_route()
        tile = op.docs['report']['state']['queryPresentations']['data']['2']
        tile['model_extension_id'] = 'model-report'
        vis = tile['visConfig']['visConfig']
        vis.update(vis.pop('config'))
        requests = repair.looker_repair_requests('2',tile,'orders.day')
        snapshot = flow.host.read_published(TARGET)
        row = repair.dry_run(snapshot,requests,looker=True)['rows'][0]
        self.assertEqual((row['status'],row['before_sha256']),('proposed',repair.digest(tile)))
        tile['model_extension_id'] = 'changed'
        newer = repair.dry_run(flow.host.read_published(TARGET),requests,looker=True)
        self.assertEqual(newer['rows'][0]['reason'],'tile_changed_since_inventory')
        self.assertFalse(op.calls)

    def test_denied_unverified_and_stale_copies_never_dispatch_live(self):
        for case in ('private','render','cleanup','drift','refused','cleanup_denied','copy_drift'):
            with self.subTest(case):
                op, flow = self.setup_route()
                if case=='private':
                    op.private = False
                if case=='render':
                    op.bad_render.add(op.destination['document_id'])
                if case=='cleanup':
                    op.cleanup_failed = True
                if case=='drift':
                    op.post_approval = lambda action: op.docs['report']['state'].update(name='outside') if (
                        action['action']=='publish_chart_repair') else None
                if case=='refused':
                    op.deny = 'publish_chart_repair'
                if case=='cleanup_denied':
                    op.deny = 'delete_rehearsal_copy'
                if case=='copy_drift':
                    op.post_approval = lambda action: op.docs['zz-unique']['state'].update(name='outside') if (
                        action['action']=='delete_rehearsal_copy') else None
                report = self.run_route(op,flow)
                self.assertNotEqual(report['status'],'verified')
                self.assertFalse(any(r['method']=='PATCH' for r in op.requests))
                if case in ('cleanup','cleanup_denied','copy_drift'):
                    self.assertEqual(report['cleanup'],'pending')
                    self.assertIn('zz-unique',op.docs)
                    self.assertLessEqual(sum(r['method']=='DELETE' for r in op.requests),1)

    def test_workbook_held_conflict_and_non_looker_isolation(self):
        op, flow = self.setup_route()
        op.after_staging = lambda state: state['queryPresentations']['data']['8'].update(model_extension_id='foreign')
        self.assertEqual(self.run_route(op,flow)['reason'],'staged_readback_differs_outside_repair')
        self.assertNotIn('publish',op.calls)
        op,flow = self.setup_route()
        flow.host.workbook_check = lambda *_: {'status':'held'}
        self.assertEqual(self.run_route(op,flow)['status'],'workbook_review_held')
        op,flow = self.setup_route()
        op.conflict = True
        report = self.run_route(op,flow)
        self.assertEqual(report['status'],'blocked_by_draft')
        self.assertEqual(report['draft']['drafts'][0]['draft_id'],'working')
        self.assertTrue(op.list_drafts(TARGET))
        for project in (dict(self.project,mode='new'),dict(self.project,surfaces=['app']),
                        dict(self.project,surface_routing={'source_platform':'tableau'})):
            with self.assertRaisesRegex(ValueError,'looker_dashboard'):
                repair.looker_repair_session(project,op,TARGET,op.destination)

    def test_exact_owner_archive_preserves_private_backup_and_blocks_unreviewable_drafts(self):
        for case in ('approved','changed','owner','stale','denied','branch','workbook','late'):
            with self.subTest(case):
                op,flow = self.setup_route()
                published = op.read_published(TARGET)
                body = deepcopy(published['state'])
                if case=='changed':
                    body['controls']['data']['new'] = {}
                op.store_draft(TARGET,body)
                if case=='branch':
                    op.drafts['report']['working'][0]['branch'] = dict(id='dev')
                    with self.assertRaisesRegex(ValueError,'named_current_main'):
                        flow.inspect_draft(TARGET,'working')
                    self.assertFalse(op.calls)
                    continue
                if case=='owner':
                    op.owner_override = 'another'
                if case=='denied':
                    op.deny = 'archive_draft'
                if case=='workbook':
                    op.layer = 'c'*64
                if case=='stale':
                    op.stale = True
                if case=='late':
                    op.post_approval = lambda _: op.store_draft(TARGET,dict(body,name='late change'))
                snapshot = flow.inspect_draft(TARGET,'working')['archive_snapshot']
                self.assertEqual(op.load_private(snapshot)['data']['draft']['raw']['workbookModelId'],'draft-model')
                if case=='approved':
                    self.assertTrue(flow.archive_reviewed_draft(snapshot))
                    self.assertEqual(op.calls,['archive'])
                    self.assertEqual(op.read_published(TARGET),published)
                else:
                    with self.assertRaises(ValueError):
                        flow.archive_reviewed_draft(snapshot)
                    self.assertFalse(op.calls)


if __name__ == '__main__':
    unittest.main()
