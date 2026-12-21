"""Read-only Looker workbook audit using synthetic listings and real private project files."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/looker_workbook_audit.py'
SPEC = importlib.util.spec_from_file_location('audit', SCRIPT)
A = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(A)
P = A.P
ORIGIN = 'https://test.example'


def capture(source):
    return {'schema_version': 'looker-visual-capture.v1',
            'source': {'identity': {'source_instance': source['origin'], 'dashboard_id': source['dashboard_id']}}}


def observe(asset, doc):
    """Pin one flat synthetic tile to the independently assembled context."""
    state, layer = doc['state'], doc['layer']
    query = state['queryPresentations']['data']['1']['query']
    pins = dict(source=asset['source'], source_revision=asset['source_revision'],
                capture_sha256=asset['capture_sha256'], target=doc['target'], document_sha256=A.digest(state),
                workbook_model_id=layer['id'], workbook_revision=layer['revision'],
                workbook_sha256=A.digest(layer['authored']), baseline_sha256=layer['baseline_sha256'],
                access_sha256=doc['access_sha256'])
    ctx = dict(grain=['orders.id'], scope_sha256=A.digest(pins), watermark='snapshot-1')
    count = dict(**ctx, id='independent-count', query_sha256=A.digest({k: v for k, v in query.items() if k != 'limit'}),
                 total=1, uncapped=True, security_retained=True, optional_filters_cleared=True)
    runs = [dict(**ctx, id=run, query_sha256=A.digest(query), complete=True, effective_limit=500, returned=1,
                 rows=[{'orders.id': 1, 'orders.total': 4}]) for run in ('first', 'second')]
    return dict(tiles={'1': dict(**ctx, query_sha256=A.digest(query), mode='all', count=count, runs=runs)})


def fixture(n=1, audience='querier', promote=False):
    """Return project, roster spec, pages indexed by cursor, and published documents by ID."""
    project = dict(id='pilot', mode='migration', migration_treatment='preserve', surfaces=['dashboard'],
                   surface_routing={'source_platform': 'looker'})
    view = {'dimensions': {'id': {'sql': 'ID', 'label': 'ID'}, 'amount': {'sql': 'AMOUNT'}}}
    measure = {'sql': '${orders.amount}', 'aggregate_type': 'sum', 'label': 'Volume'}
    if not promote:
        view['measures'] = {'total': measure}
    shared = {'orders.view': view, 'orders.topic': {'base_view': 'orders'}}
    baseline = dict(instance_url=ORIGIN, model_id='model', revision='main-1', branch_id=None, authored={}, schema={},
                    resolved={name: json.dumps(obj) for name, obj in shared.items()})
    spec = dict(schema_version=A.VERSION, project_id=project['id'], baseline=baseline, assets=[], audience=audience)
    pages, documents = {}, {}
    for i in range(1, n + 1):
        key = 'doc-' + str(i)
        source = dict(platform='looker', origin='https://source.example', dashboard_id=str(i))
        target = dict(origin=ORIGIN, document_id=key, owner_id='owner', folder_id='folder')
        asset = dict(source=source, target=target, source_revision='look-r1',
                     capture_sha256=P.digest(P.json_bytes(capture(source))))
        spec['assets'].append(asset)
        meta = dict(target, revision='published-1')
        info = dict(hasNextPage=False) if i == n else dict(hasNextPage=True, nextCursor='p' + str(i + 1))
        pages[None if i == 1 else 'p' + str(i)] = dict(records=[dict(meta, source=source)], pageInfo=info)
        query = dict(topic='orders', fields=['orders.id', 'orders.total'], limit=500, sorts=[])
        tile = dict(type='query', query=query, visConfig={'chartType': 'table'})
        state = dict(identifier=key, modelId='model', workbookModelId='wb-' + str(i),
                     queryPresentations={'data': {'1': tile}}, controls={'id': {'field': 'orders.id'}})
        layer = dict(model_id='model', id=state['workbookModelId'], revision='layer-1',
                     baseline_sha256=A.digest(baseline), complete=True, authored={})
        doc = dict(phase='published', target=meta, source=source, state=state, layer=layer, drafts=[],
                   access_sha256='a' * 64, dependencies_complete=True, helper_paths=[])
        if promote:
            layer['authored'] = {'orders.view': {'measures': {'total': deepcopy(measure)}}}
            doc['contexts'] = {'orders.total': dict(view_path='orders.view', topic_path=None, join_scope='shared',
                                 data_type='number', grain='order', join_sha256='a'*64, access_sha256=doc['access_sha256'],
                                 dependencies_sha256='c'*64, joins_verified=True, cardinality_verified=True,
                                 access_verified=True, existing={})}
        doc['observations'] = observe(asset, doc)
        documents[key] = doc
    return project, spec, pages, documents


def run(project, spec, pages, documents, records=None):
    return A.audit(project, spec, lambda t, f, cursor: pages[cursor], lambda t, f, key: documents[key], records or {})


def happy_path(promote=False):
    inputs = fixture(promote=promote)
    return run(*inputs), inputs[1]['baseline']


def pinned(root, n=1, *, promote=False, assessment=None):
    """Prepare the same inventory as an isolated CLI engagement."""
    P.init(root, 'Portfolio', 'migration', 'dashboard', 'none', migration_treatment='preserve',
           source_platform='looker', assessment=assessment)
    _, project = P.load_project(root)
    _, spec, pages, documents = fixture(n, promote=promote)
    spec['project_id'] = project['id']

    def put(name, obj):
        path = 'evidence/' + name + '.json'
        P.write_json(root / path, obj)
        return dict(path=path, sha256=P.digest(P.json_bytes(obj)))

    spec['baseline'] = put('baseline', spec['baseline'])
    spec['pages'] = [dict(cursor=cursor, folder_id='folder', pin=put(cursor or 'first', page))
                     for cursor, page in pages.items()]
    spec['documents'] = [dict(document_id=key, folder_id='folder', pin=put(key, doc))
                         for key, doc in documents.items()]
    for asset in spec['assets']:
        source = asset['source']
        asset['capture'] = put('source-' + source['dashboard_id'], capture(source))
    put('captures', spec)
    return spec


class AuditTests(unittest.TestCase):
    def test_observed_access_warnings_are_classified_without_exposing_warning_text(self):
        project, spec, pages, docs = fixture(audience='viewer')
        doc = docs['doc-1']
        observed = dict(scope_sha256=doc['observations']['tiles']['1']['scope_sha256'], complete=True,
                        warnings=['TOPIC_CHANGES', {'code': 'FORBIDDEN_OPERATOR'},
                                  {'code': 'PARSE_ERROR', 'message': 'Cannot parse CAST(private_sql AS int)'},
                                  {'code': 'FUTURE_WARNING', 'message': 'private_warning'}])
        doc['access_inspection'] = observed
        report = run(project, spec, pages, docs)
        asset = report['documents'][0]
        self.assertEqual(asset['workbook_verdict'], 'pass')  # Inferred edits only.
        self.assertEqual(asset['access_inspection']['status'], 'warnings')
        self.assertEqual(asset['access_inspection']['counts'], dict.fromkeys(A.WARNING_TYPES, 1))
        self.assertEqual(asset['access_inspection']['warnings_sha256'], A.digest(observed['warnings']))
        self.assertNotIn('private_', json.dumps(A._summary(report, False)))

    def test_missing_partial_or_stale_inspection_does_not_infer_clean_access(self):
        project, spec, pages, docs = fixture()
        doc = docs['doc-1']
        doc['layer']['authored'] = {'orders.view': {'dimensions': {'id': {'label': 'Order ID'}}}}
        scope = run(project, spec, pages, docs)['documents'][0]['scope_sha256']
        clean = dict(scope_sha256=scope, complete=True, warnings=[])
        for observation in (None, {}, dict(clean, complete=False), dict(clean, scope_sha256='0'*64),
                            dict(clean, warnings=None), dict(clean, warnings=''), clean):
            with self.subTest(inspection=observation):
                doc['access_inspection'] = observation
                asset = run(project, spec, pages, docs)['documents'][0]
                self.assertEqual(asset['verdicts'], {'viewer': 'block', 'querier': 'pass'})
                inspection = asset['access_inspection']
                self.assertEqual(inspection['status'], 'clean' if observation == clean else 'unavailable')
                self.assertEqual(inspection['warnings_sha256'], A.digest([]) if observation == clean else None)

    def test_saved_scope_and_querier_exception_are_revision_specific(self):
        project, spec, pages, documents = fixture(promote=True)
        audit, _ = happy_path(promote=True)
        doc = audit['documents'][0]
        key = doc['edits'][0]['id']
        decision = dict(scope_sha256=doc['scope_sha256'], edit_id=key, document_id='doc-1',
                        action='retain_local', approver='owner', reason='Exploratory only',
                        reference='case-1', expires='2099-01-01T00:00:00Z')
        spec['exceptions'] = {key: decision}
        def destination(verify):
            result = A.audit(project, spec, lambda t, f, c: pages[c], lambda t, f, d: documents[d], {},
                             verify_exception=verify)
            return result['documents'][0]['edits'][0]['destination']
        self.assertEqual(destination(None), 'model_review')
        self.assertEqual(destination(lambda d: True), 'workbook_exception')
        spec['audience'] = 'viewer'
        self.assertEqual(destination(lambda d: True), 'model_review')
        spec['audience'] = 'querier'
        decision['expires'] = '2020-01-01T00:00:00Z'
        self.assertEqual(destination(lambda d: True), 'model_review')
        project['migration_route'] = dict(source_platform='looker', source_ids=['1'], source_kind='dashboard',
                                          revision='look-r1', target=dict(tenant=ORIGIN, model='model'),
                                          destination='dashboard')
        self.assertEqual(destination(None), 'model_review')
        project['migration_route']['source_ids'] = ['unrelated']
        with self.assertRaises(ValueError):
            destination(None)

    def test_native_only_assets_with_no_changes_have_no_false_workbook_block(self):
        inputs = fixture(2, 'viewer')
        original = deepcopy(inputs)
        project, spec, pages, docs = inputs
        page = Mock(side_effect=lambda t, f, c: pages[c])
        read = Mock(side_effect=lambda t, f, k: docs[k])
        report = A.audit(project, spec, page, read, {})
        self.assertEqual(inputs, original)
        self.assertEqual([call.args for call in page.call_args_list], [(ORIGIN, 'folder', c) for c in (None, 'p2')]*2)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(report['status'], 'complete')
        self.assertFalse(report['authorization_granted'])
        self.assertTrue(report['pilot_only'])
        self.assertEqual(report['audit_sha256'], A.digest({k: v for k, v in report.items() if k != 'audit_sha256'}))
        self.assertEqual(len(report['documents']), report['expected_documents'])
        for doc in report['documents']:
            self.assertEqual(doc['workbook_verdict'], 'pass')
            self.assertEqual(doc['topics'], ['orders'])
            self.assertEqual(doc['pending_proofs'], [])
            self.assertEqual(doc['edits'], [])
            self.assertEqual(doc['ownership_review']['protected'], {'1': 'unverified'})

    def test_only_verified_looker_dashboard_migration_is_in_scope(self):
        project, spec, pages, docs = fixture()
        for delta in (dict(mode='net-new'), dict(mode='enhancement'), dict(surfaces=['app']),
                      dict(surfaces=['workbook']), dict(surface_routing={'source_platform': 'Sigma'}),
                      dict(migration_route={'source_platform': 'tableau'})):
            reader = Mock(side_effect=AssertionError('unrelated inventory read'))
            report = A.audit(dict(project, **delta), spec, reader, reader, {})
            self.assertEqual(report['status'], 'out_of_scope')
            self.assertFalse(report['authorization_granted'])
            reader.assert_not_called()
        spec['assets'][0]['source']['platform'] = 'tableau'
        with self.assertRaises(ValueError):
            run(project, spec, pages, docs)

    def test_audience_for_same_label_change_and_unknown_group_prompt(self):
        project, spec, pages, docs = fixture(5, None)
        spec['audiences'] = {'team': 'Querier'}
        for i, role in enumerate((None, 'Viewer', ['Querier', 'Restricted Querier'], None, None), 1):
            asset = spec['assets'][i-1]
            asset['audience_group'] = 'team' if i <= 3 else 'other'
            if role:
                asset['audience'] = role
            docs['doc-' + str(i)]['layer']['authored'] = {'orders.view': {'dimensions': {'id': {'label': 'Order'}}}}
        report = run(project, spec, pages, docs)
        self.assertEqual([d['workbook_verdict'] for d in report['documents']], ['pass','block','block','hold','hold'])
        self.assertEqual(report['questions'], [dict(group='other', documents=['doc-4', 'doc-5'], question=A.QUESTION)])
        for doc in report['documents']:
            self.assertEqual(doc['verdicts'], {'querier': 'pass', 'viewer': 'block'})
            edit, = doc['edits']
            self.assertEqual((edit['destination'], edit['controls'], edit['tiles']), ('tile_format', ['id'], ['1']))

    def test_querier_or_unknown_capture_cannot_weaken_a_viewer_requirement(self):
        for level in ('saved', 'default', 'group'):
            with self.subTest(level=level):
                project, spec, pages, docs = fixture(3)
                if level == 'saved':
                    project['audience'] = ['Querier', 'Restricted Querier']
                elif level == 'default':
                    spec.update(audience='Viewer', audiences={'default': 'Querier'})
                else:
                    spec['audiences'] = {'default': 'Viewer'}
                    for asset in spec['assets']:
                        asset['audience'] = 'Querier'
                spec['assets'][1]['audience'] = None
                docs['doc-1']['layer']['authored'] = {'orders.view': {'dimensions': {'id': {'label': 'Order'}}}}
                report = run(project, spec, pages, docs)
                self.assertTrue(all(d['audience'] == 'viewer' and d['audience_conflict']
                                    for d in report['documents']))
                self.assertEqual([d['workbook_verdict'] for d in report['documents']], ['block', 'hold', 'hold'])
                self.assertEqual(report['questions'], [dict(group='default', documents=list(docs),
                                                            question=A.CONFLICT_QUESTION)])

    def test_security_overrides_relationships_and_unknowns_block_even_queriers(self):
        project, spec, pages, docs = fixture()
        doc = docs['doc-1']
        doc['layer']['authored'] = {
            'orders.view': {'dimensions': {'id': {'sql': 'DIFFERENT', 'label': 'Cosmetic'},
                                          'secure': {'label': 'Safe', 'required_access_grants': ['grant']}}},
            'orders.topic': {'joins': {'context': {}}},
            'model': {'unknown_setting': True}}
        doc['drafts'] = [{'draft_id': 'draft', 'branch_id': None}, {'draft_id': 'other', 'branch_id': 'branch'}]
        result = run(project, spec, pages, docs)['documents'][0]
        self.assertEqual(result['counts']['must_promote'], 3)
        self.assertEqual(result['counts']['unresolved'], 1)
        self.assertEqual(result['workbook_verdict'], 'block')
        self.assertEqual(result['drafts'], doc['drafts'])
        by_reason = {e['reason']: e for e in result['edits']}
        self.assertEqual(by_reason['shared_override']['destination'], 'isolated_copy')
        self.assertEqual(by_reason['access_policy']['tier'], 'must_promote')
        self.assertEqual(by_reason['relationship']['tier'], 'must_promote')

    def test_shared_name_collision_or_hidden_dependency_is_never_local(self):
        for field, delta in [('total', {'sql': '${TABLE}.code'}),
                             ('code', {'filter_only': True, 'sql': '${orders.id}'})]:
            project, spec, pages, docs = fixture()
            docs['doc-1']['layer']['authored'] = {'orders.view': {'dimensions': {field: delta}}}
            report = run(project, spec, pages, docs)
            self.assertTrue(report['gaps'] or report['documents'][0]['workbook_verdict'] == 'block', field)

    def test_inherited_definition_unchanged_and_querier_local_filter_only(self):
        project, spec, pages, docs = fixture()
        docs['doc-1']['layer']['authored'] = {'orders.view': {
            'dimensions': {'id': {'sql': 'ID'}}, 'filters': {'pick': {'type': 'string'}}}}
        result = run(project, spec, pages, docs)['documents'][0]
        edit, = result['edits']
        self.assertEqual((edit['reason'], edit['destination']), ('filter_only', 'workbook'))
        self.assertEqual(result['workbook_verdict'], 'pass')

    def test_cross_document_reuse_is_logic_based_and_promoted_measure_is_warn(self):
        project, spec, pages, docs = fixture(3)
        for key, doc in docs.items():
            sql = '${TABLE}.code' if key != 'doc-3' else '${TABLE}.other'
            doc['layer']['authored'] = {'orders.view': {'dimensions': {'code': {'sql': sql, 'label': key}}}}
        report = run(project, spec, pages, docs)
        self.assertEqual([d['workbook_verdict'] for d in report['documents']], ['warn', 'warn', 'pass'])
        self.assertEqual(report['documents'][0]['edits'][0]['reason'], 'reused_definition')
        promotion = happy_path(promote=True)[0]['documents'][0]
        self.assertEqual(promotion['counts']['should_promote'], 1)
        self.assertEqual(promotion['pending_proofs'], [])
        self.assertEqual(promotion['edits'][0]['context']['view_path'], 'orders.view')

    def test_gaps_are_visible_and_reads_only_include_roster_assets(self):
        project, spec, pages, docs = fixture(2)
        extra = deepcopy(pages['p2']['records'][0])
        extra['document_id'] = 'outside'
        pages['p2']['records'] = [extra]
        read = Mock(side_effect=lambda t, f, k: docs[k])
        report = A.audit(project, spec, lambda t, f, c: pages[c], read, {})
        read.assert_called_once_with(ORIGIN, 'folder', 'doc-1')
        self.assertEqual(report['status'], 'incomplete')
        self.assertEqual({g['reason'] for g in report['gaps']}, {'missing_document', 'verify_lineage'})

    def test_broken_missing_or_contradictory_pages_are_incomplete(self):
        project, spec, pages, docs = fixture(2)
        for info in (dict(hasNextPage=True, nextCursor='p2'), dict(hasNextPage=True, nextCursor='lost'),
                     dict(hasNextPage=False, nextCursor='leftover'), dict(hasNextPage=True)):
            bad = dict(pages['p2'], pageInfo=info)
            report = run(project, spec, {None: pages[None], 'p2': bad}, docs)
            self.assertEqual(report['status'], 'incomplete', info)
            self.assertEqual(report['documents'], [])
        bad = dict(pages['p2'], pageInfo=dict(hasNextPage=False, nextCursor='unexpected'))
        page = Mock(side_effect=[pages[None], pages['p2'], pages[None], bad])
        report = A.audit(project, spec, page, lambda t, f, k: docs[k], {})
        self.assertEqual(report['status'], 'incomplete')

    def test_freshness_recheck_and_read_failures_are_per_asset(self):
        project, spec, pages, docs = fixture(2)
        stale = deepcopy(pages['p2'])
        stale['records'][0]['revision'] = 'newer'
        page = Mock(side_effect=[pages[None], pages['p2'], pages[None], stale])
        report = A.audit(project, spec, page, lambda t, f, k: docs[k], {})
        self.assertEqual(report['gaps'], [dict(document_id='doc-2', reason='listing_changed')])
        self.assertEqual([d['target']['document_id'] for d in report['documents']], ['doc-1'])
        read = Mock(side_effect=[PermissionError('sensitive details'), docs['doc-2']])
        report = A.audit(project, spec, lambda t, f, c: pages[c], read, {})
        self.assertEqual(report['status'], 'incomplete')
        self.assertNotIn('sensitive details', json.dumps(report))
        self.assertEqual([d['target']['document_id'] for d in report['documents']], ['doc-2'])

    def test_conflicting_source_capture_and_binding_identities_hold_inventory(self):
        for section, changes in (('target', {'owner_id': 'wrong', 'revision': 'old'}),
                                 ('layer', {'complete': False, 'baseline_sha256': 'e'*64, 'id': 'old'}),
                                 ('state', {'modelId': 'wrong', 'workbookModelId': 'wrong'}),
                                 (None, {'phase': 'draft', 'dependencies_complete': False,
                                         'source_revision': 'old', 'capture_sha256': 'c'*64})):
            for key, value in changes.items():
                with self.subTest(field=key):
                    project, spec, pages, docs = fixture()
                    doc = docs['doc-1']
                    (doc[section] if section else doc)[key] = value
                    report = run(project, spec, pages, docs)
                    self.assertEqual(report['status'], 'incomplete')
                    self.assertEqual(report['documents'], [])

    def test_wrong_scope_and_workbook_or_security_drift_invalidate_observations(self):
        for section, change in (('layer', {'revision': 'new'}), (None, {'access_sha256': 'b'*64}),
                                ('state', {'controls': {}}), ('layer', {'authored': {'orders.view': {}}})):
            project, spec, pages, docs = fixture()
            doc = docs['doc-1']
            (doc[section] if section else doc).update(change)
            out = run(project, spec, pages, docs)['documents'][0]
            self.assertIn('tiles:1', out['pending_proofs'])
            self.assertEqual(out['tiles']['1']['status'], 'blocked')

    def test_shared_helper_detected_even_when_not_declared(self):
        for path, view, mapped in (('prior.query.view', 'prior', False),
                                  ('SCHEMA/prior.query.view', 'schema__prior', False),
                                  ('SCHEMA/prior.query.view', 'custom_alias', True)):
            with self.subTest(view=view):
                project, spec, pages, docs = fixture()
                doc = docs['doc-1']
                if mapped:
                    doc['view_names'] = {path: view}
                spec['baseline']['resolved'][path] = json.dumps({'query': {'limit': 500, 'fields': {'orders.id': 'id'}}})
                doc['layer']['baseline_sha256'] = A.digest(spec['baseline'])
                doc['state']['queryPresentations']['data']['1']['query']['fields'] = [view + '.id']
                result = run(project, spec, pages, docs)['documents'][0]
                self.assertEqual(result['capped_helpers'], [path])
                self.assertIn('helpers:' + path, result['pending_proofs'])

    def test_local_helper_capped_even_if_no_declared_dependency(self):
        project, spec, pages, docs = fixture()
        docs['doc-1']['layer']['authored'] = {'local.query.view': {'query': {'limit': 500, 'fields': ['orders.id']}}}
        result = run(project, spec, pages, docs)['documents'][0]
        self.assertEqual(result['capped_helpers'], ['local.query.view'])
        self.assertEqual(result['workbook_verdict'], 'block')

    def test_native_topic_and_controls_with_unselected_helper_dependencies(self):
        for dependency in ('filters', 'sorts', 'controls'):
            with self.subTest(dependency=dependency):
                project, spec, pages, docs = fixture()
                doc = docs['doc-1']
                tile = doc['state']['queryPresentations']['data']['1']
                query = tile['query']
                tile['topicName'] = query.pop('topic')
                query.update(table='orders', join_paths_from_topic_name='orders')
                doc['state']['controls'] = {'data': {'choose': {'field': 'orders.id'}}}
                if dependency == 'filters':
                    query['filters'] = {'prior.id': dict(kind='EQUALS', type='number', values=[1])}
                elif dependency == 'sorts':
                    query['sorts'] = [dict(column_name='prior.id', sort_descending=False)]
                else:
                    doc['state']['controls']['data']['period'] = {'field': 'prior.id'}
                path = 'prior.query.view'
                spec['baseline']['resolved'][path] = json.dumps({'query': {'limit': 500, 'fields': ['orders.id']}})
                doc['layer']['baseline_sha256'] = A.digest(spec['baseline'])
                doc['layer']['authored'] = {'orders.view': {'dimensions': {'id': {'label': 'Order'}}}}
                doc['observations'] = observe(spec['assets'][0], doc)
                result = run(project, spec, pages, docs)['documents'][0]
                self.assertEqual(result['topics'], ['orders'])
                self.assertEqual(result['edits'][0]['controls'], ['choose'])
                self.assertEqual(result['capped_helpers'], [path])
                self.assertEqual(result['pending_proofs'], ['helpers:' + path])

    def test_full_independent_helper_proof_is_bound_to_workbook_and_population(self):
        project, spec, pages, docs = fixture()
        doc = docs['doc-1']
        path = 'prior.query.view'
        query = {'limit': 100000, 'fields': {'orders.id': 'id'}}
        spec['baseline']['resolved'][path] = json.dumps({'query': query})
        doc['layer']['baseline_sha256'] = A.digest(spec['baseline'])
        doc['helper_paths'] = [path]
        observed = doc['observations'] = observe(spec['assets'][0], doc)
        helper = deepcopy(observed['tiles']['1'])
        helper.pop('mode')
        helper['query_sha256'] = A.digest(query)
        helper['count']['query_sha256'] = A.digest({'fields': query['fields']})
        helper['runs'] = [dict(helper['runs'][0], query_sha256=A.digest(query), effective_limit=100000)]
        helper['runs'][0].pop('rows')
        observed['helpers'] = {path: helper}
        result = run(project, spec, pages, docs)['documents'][0]
        self.assertEqual(result['helpers'][path]['status'], 'verified')
        self.assertFalse(result['pending_proofs'])
        helper['count']['scope_sha256'] = 'd'*64
        result = run(project, spec, pages, docs)['documents'][0]
        self.assertEqual(result['pending_proofs'], ['helpers:' + path])

    def test_register_mismatch_or_unreconciled_asset_is_never_hidden(self):
        project, spec, pages, docs = fixture()
        asset = spec['assets'][0]
        other = dict(deepcopy(asset), target=dict(asset['target'], document_id='lost'))
        rows = {'outside': other, A.R.identity(asset): dict(asset, capture_sha256='d'*64)}
        result = run(project, spec, pages, docs, rows)
        self.assertEqual(result['status'], 'incomplete')
        self.assertEqual({g['reason'] for g in result['gaps']}, {'unreconciled_register', 'unverified_document'})


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'audit project'
        self.spec = pinned(self.root, 2)

    def cli(self, *args):
        command = [sys.executable, '-I', '-S', '-B', str(SCRIPT), '--project', str(self.root),
                   '--captures', 'evidence/captures.json', *args]
        return subprocess.run(command, capture_output=True, text=True, timeout=30)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_same_workbook_id_after_publish_requires_new_revision_scope_and_stable_readback(self):
        def pin(name, value):
            path = 'evidence/' + name + '.json'
            P.write_json(self.root / path, value)
            return {'path': path, 'sha256': P.digest(P.json_bytes(value))}

        key = self.spec['documents'][0]
        doc = A.R.pinned_doc(self.root, key['pin'])
        target = doc['target']
        before = dict(doc, target=dict(target, revision='earlier'))
        current = dict(doc, layer=dict(doc['layer'], document_id=target['document_id'],
                                       document_revision=target['revision']))
        scope = doc['observations']['tiles']['1']['scope_sha256']
        current['access_inspection'] = dict(scope_sha256=scope, complete=True, warnings=[])
        old = pin('old', before)
        live = pin('new', doc)
        host = Mock()
        for i, (change, expected) in enumerate((
                ({}, 'workbook_rechecked'),
                ({'layer': dict(current['layer'], document_revision='earlier')}, 'stale_workbook_capture'),
                ({'layer': dict(current['layer'], id='another-model')}, 'published_binding_changed'),
                ({'layer': None}, 'workbook_recapture_required'),
                ({'layer': dict(current['layer'], revision='layer-2')}, 'verify_workbook_access'),
                ({'access_inspection': dict(current['access_inspection'], warnings=['TOPIC_CHANGES'])},
                 'review_workbook_warnings'),
                ({}, 'published_binding_changed'))):
            with self.subTest(reason=expected):
                key['pin'] = pin('observed-' + str(i), dict(current, **change))
                host.capture_workbook.return_value = pin('capture-' + str(i), self.spec)
                host.observe_published.side_effect = [live, old if i == 6 else live]
                result = A.recheck_publication(self.root, host, before, doc)
                self.assertEqual(result['reason'], expected, result)
                self.assertEqual(result['status'], 'verified' if i == 0 else 'held')
                self.assertFalse(result['authorization_granted'])
        asset = self.spec['assets'][0]
        old_record = dict(source=asset['source'], target=asset['target'], capture_sha256='0'*64)
        A.R._save(self.root, {A.R.identity(asset): old_record})
        self.assertEqual(A.audit_captures(self.root, self.spec)['status'], 'incomplete')
        host.observe_published.side_effect = [live, live]
        refreshed = A.recheck_publication(self.root, host, before, doc, source=asset['source'],
                                          capture_sha256=asset['capture_sha256'])
        self.assertEqual(refreshed['status'], 'verified')
        self.assertEqual(A.R.registry(self.root)[A.R.identity(asset)], old_record)
        host.reset_mock()
        self.assertEqual(A.recheck_publication(self.root, host, doc, doc)['status'], 'held')
        host.observe_published.assert_not_called()
        host.observe_published.side_effect = [old]
        self.assertEqual(A.recheck_publication(self.root, host, before, doc)['status'], 'held')
        host.capture_workbook.assert_not_called()

    def test_cli_reads_actual_project_and_only_writes_named_new_report(self):
        before = self.snapshot()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary['status'], 'complete')
        self.assertFalse(summary['authorization_granted'])
        self.assertEqual([d['id'] for d in summary['documents']], ['doc-1', 'doc-2'])
        self.assertNotIn('orders.id', result.stdout)
        self.assertEqual(before, self.snapshot())
        output = 'evidence/audit-report.json'
        result = self.cli('--output', output)
        self.assertEqual(result.returncode, 0, result.stderr)
        after = self.snapshot()
        report = json.loads(after.pop(output))
        self.assertEqual(report, A.audit_captures(self.root, self.spec))
        self.assertEqual(before, after)
        self.assertNotEqual(self.cli('--output', 'evidence/doc-1.json').returncode, 0)
        self.assertEqual((self.root / 'evidence/doc-1.json').read_bytes(), before['evidence/doc-1.json'])

    def test_source_baseline_and_roster_collision_rejected(self):
        for row in (self.spec['baseline'], self.spec['assets'][0]['capture']):
            original = row['sha256']
            row['sha256'] = '0'*64
            with self.assertRaises(ValueError):
                A.audit_captures(self.root, self.spec)
            row['sha256'] = original
        for kind in ('pages', 'documents', 'assets'):
            spec = deepcopy(self.spec)
            spec[kind].append(deepcopy(spec[kind][0]))
            with self.assertRaises(ValueError):
                A.audit_captures(self.root, spec)

    def test_cli_changed_source_capture_aborts_without_output_or_leaking_data(self):
        path = self.root / self.spec['assets'][0]['capture']['path']
        P.write_json(path, {'sensitive': 'private fixture contents'}, replace=True)
        before = self.snapshot()
        result = self.cli('--output', 'evidence/rejected.json')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('private fixture contents', result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_changed_published_document_or_page_is_a_coverage_gap(self):
        for kind, reason in [('pages', 'incomplete_listing'), ('documents', 'unverified_document')]:
            spec = deepcopy(self.spec)
            spec[kind][-1]['pin']['sha256'] = '0'*64
            report = A.audit_captures(self.root, spec)
            self.assertEqual(report['status'], 'incomplete')
            self.assertIn(reason, {r['reason'] for r in report['gaps']})
            self.assertFalse(report['authorization_granted'])

    def test_report_paths_reject_rooted_windows_forms_and_traversal_before_writing(self):
        before = self.snapshot()
        for path in ('/report.json', 'C:report.json', 'C:/report.json', '//server/share/report.json',
                     r'\\server\share\report.json', r'\report.json', 'evidence/C:/report.json',
                     'evidence/file:stream', 'evidence/../report.json', '../report.json', 'evidence//report.json',
                     'evidence/./report.json', r'evidence\report.json', '.stage-gates-report.json'):
            with self.subTest(path=path), self.assertRaises(A._PilotError):
                A._write_report(self.root, path, {})
        self.assertEqual(before, self.snapshot())

    def test_write_limit_includes_encoded_escapes_and_final_newline(self):
        exact = 'evidence/exact.json'
        value = {'label': 'é'}
        value['label'] += 'x' * (8 * 1024 * 1024 - len(P.json_bytes(value)))
        A._write_report(self.root, exact, value)
        self.assertEqual((self.root / exact).stat().st_size, 8 * 1024 * 1024)
        value['label'] += 'x'
        with self.assertRaisesRegex(A._PilotError, '--output.*8 MiB'):
            A._write_report(self.root, 'evidence/large.json', value)
        self.assertFalse((self.root / 'evidence/large.json').exists())

    def test_raw_baseline_and_returned_review_limits_are_checked_before_handoff(self):
        pin = self.spec['baseline']
        path = self.root / pin['path']
        raw = path.read_bytes().ljust(8 * 1024 * 1024, b' ')
        for suffix in (b'', b' '):
            P.private_write(path, raw + suffix, replace=True)
            pin['sha256'] = P.digest(raw + suffix)
            P.write_json(self.root / 'evidence/captures.json', self.spec, replace=True)
            result = self.cli('--output', 'evidence/audit' + str(len(suffix)) + '.json')
            if not suffix:
                self.assertEqual(result.returncode, 0, result.stderr)
            else:
                self.assertEqual(result.returncode, 2)
                self.assertIn('baseline exceeds the 8 MiB', result.stderr)
                self.assertFalse((self.root / 'evidence/audit1.json').exists())
        P.private_write(self.root / 'evidence/large.json', raw + b' ')
        P.private_write(path, raw, replace=True)
        pin['sha256'] = P.digest(raw)
        P.write_json(self.root / 'evidence/captures.json', self.spec, replace=True)
        result = self.cli('--review', 'evidence/large.json', '--output', 'evidence/recap.json')
        self.assertEqual(result.returncode, 2)
        self.assertIn('--review exceeds the 8 MiB', result.stderr)
        self.assertFalse((self.root / 'evidence/recap.json').exists())


if __name__ == '__main__':
    unittest.main()
