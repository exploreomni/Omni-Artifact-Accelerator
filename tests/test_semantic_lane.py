"""Exercise the ordinary project commands and the saved App/dashboard query guard."""
import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


P = module('lane_project', 'skills/omni-artifact-accelerator/scripts/analyst_project.py')
V = module('lane_access_cases', 'tests/test_semantic_verification.py')
F = module('lane_dma_cases', 'tests/test_dma_topic_policy.py')
S = P.routing_helper('semantic_lane')
D = P.routing_helper('dma_topics')


class WaveIsolation(unittest.TestCase):
    def test_only_scoped_looker_migrations_accept_the_new_envelope(self):
        project = dict(mode='migration', surfaces=['dashboard'], migration_route={'source_platform':'looker'})
        scoped = {'looker_regression': {}}
        S.check_wave_route(project, scoped)
        for change in ({'mode':'refactor'}, {'mode':'net-new'}, {'surfaces':['app']},
                       {'surface_routing':{'source_platform':'powerbi'}}, {'migration_route':{}},
                       *({'migration_route':{'source_platform':name}} for name in
                         ('sigma', 'tableau', 'domo', 'hex', 'powerbi'))):
            other = {**project, **change}
            S.check_wave_route(other, {})
            with self.assertRaisesRegex(ValueError,'looker_migration_wave_required'):
                S.check_wave_route(other, scoped)


class SemanticLane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'engagement'
        self.setup_project()

    def setup_project(self, *, surface='dashboard', branch='dev'):
        P.init(self.root, 'Operations review', 'net-new', surface, modeling_lane='omni-only')
        self.context = {'base_url':'https://example.omni.test','model_id':'model','branch_id':branch,
                        'workbook_model_id':None,'principal_id':'analyst'}
        self.topic = 'orders'
        self.models = {'model':{'id':'model','connectionId':'conn','modelKind':'SHARED'},
                       'dev':{'id':'dev','baseModelId':'model','connectionId':'conn','modelKind':'BRANCH'}}
        self.who = {'keyScope':'user','user':{'membershipId':'analyst'},
                    'rolesByModel':{'model':{'permissions':['USE_IDE','UPDATE']}}}
        self.inventory = {'kind':'omni_modeling_inventory', 'context':self.context, 'connection_id':'conn',
            'identity':self.put('evidence/model-user.json',self.who),'models':self.put('evidence/models.json',self.models),
            'model_visibility':'complete','complete':True,'physical_status':'ready','topic_names':[],'suitability':{}}
        self.baseline = {'model_id':'model','branch_id':branch,'evidence_ref':'readback-1','topic_names':[],
            'views':{'orders':{'physical_binding':'ANALYTICS.ORDERS','dimensions':['id','total'],'measures':['n']}},
            'user_attributes':[],'access_grants':[]}
        self.inventory['baseline'] = self.put('evidence/baseline.json', self.baseline)
        self.view_path = 'model-display-folder/orders.view'
        self.branch_yaml = {'version':1, 'files':{self.view_path:'schema: ANALYTICS\ntable_name: ORDERS\ndimensions:\n  id: {}\n  total: {}\nmeasures:\n  n:\n    aggregate_type: count\n    sql: ${orders.id}\n'},
                            'checksums':{self.view_path:'opaque-native-checksum'}, 'viewNames':{self.view_path:'orders'}}
        self.view_observation = {'kind':'omni_view_binding_observation', 'schema_version':1, 'context':self.context,
                                 'connection_id':'conn', 'request':{'modelId':'model','branchId':branch,'mode':'combined','includeChecksums':True},
                                 'observed_at':'2026-10-01T16:00:00Z','source_ref':'capture/branch-yaml',
                                 'yaml_response':self.put('evidence/original-branch.json', self.branch_yaml)}
        self.inventory['view_observation'] = self.put('evidence/view-observation.json', self.view_observation)
        self.definition = {'schema_version':1,'topic':{'name':'orders','base_view':'orders','label':'Orders','fields':['orders.n']},
            'policy':{'review_ref':'policy-1','access_filters':[],'required_access_grants':[]}}
        self.response = {'success':True,'topic':{'name':'orders','base_view_name':'orders',
            'views':[{'name':'orders','measures':[{'fully_qualified_name':'orders.n','aggregate_type':'count'}]}]}}
        self.query = {'fields':['orders.n'],'table':'orders','limit':2,'join_paths_from_topic_name':'orders'}

    def put(self, path, obj):
        P.write_json(self.root / path, obj, replace=(self.root / path).exists())
        return D.pin(self.root, path, P)

    def load(self, pin):
        return D.evidence(self.root, pin, P)

    def run_request(self, op, obj, *, key=None):
        key = key or op
        path = 'inputs/' + key + '.json'
        self.put(path, obj)
        output = None if op in ('route','delivery','panels') else 'contracts/' + key + '-receipt.json'
        return S.execute(self.root, P, op, path, output)

    def route(self, decision=None, *, previous=None, key='route-input', source_inventory=None):
        inventory = self.put('evidence/'+key+'-inventory.json', self.inventory)
        req = {'kind':'omni_modeling_discovery','schema_version':1,'context':self.context,
               'topic_name':self.topic,'inventory':inventory,'previous':previous}
        if source_inventory is not None:
            req['source_inventory'] = source_inventory
        if decision:
            req['choice'] = self.put('evidence/'+key+'-choice.json',{'role':'user','reference':'chat/choice','response_text':'Prepare this Topic',
                                            'context':self.context,'topic_name':self.topic,'action':decision})
        return self.run_request('route',req,key=key)

    def candidate(self, route):
        definition = self.put('contracts/definition.json',self.definition)
        return self.run_request('candidate',{'route':route,'definition':definition})

    def test_route_replay_pending_and_ownership(self):
        offer = self.route()
        self.assertEqual(self.load(offer)['route'],'offer_create_topic')
        self.assertEqual(self.route(),offer)
        with self.assertRaisesRegex(ValueError,'authoring_required'):
            self.candidate(offer)
        self.inventory['model_visibility'] = 'limited'
        pending = self.route('create_topic',previous=offer,key='unknown')
        self.assertEqual(self.load(pending)['route'],'discovery_pending')
        self.inventory['model_visibility'] = 'complete'
        accepted = self.route('create_topic',previous=pending,key='chosen')
        candidate = self.load(self.candidate(accepted))
        self.assertEqual(candidate['candidate']['status'],'candidate',candidate)
        self.assertEqual(set(candidate['candidate']['files']),{'orders.topic'})
        with self.assertRaisesRegex(ValueError,'current_route_required'):
            self.candidate(offer)
        self.assertFalse(candidate['authorizes_target_write'])

    def test_observed_view_maps_only_exact_native_id_to_physical_table(self):
        # Both names have the same basename. The other schema appears first in the response.
        other = 'other/orders.view'
        self.branch_yaml['files'][other] = self.branch_yaml['files'][self.view_path].replace('ANALYTICS','ARCHIVE')
        self.branch_yaml['checksums'][other] = 'other-native'
        self.branch_yaml['viewNames'] = {'archive__orders':other,'Analytics__Orders':self.view_path}
        self.view_observation['yaml_response'] = self.put('evidence/qualified-branch.json',self.branch_yaml)
        self.inventory['view_observation'] = self.put('evidence/qualified-observation.json',self.view_observation)
        route = self.route('create_topic')
        with self.assertRaisesRegex(ValueError,'native_view_id_unobserved'):
            self.candidate(route)
        self.baseline['views']['Analytics__Orders'] = self.baseline['views'].pop('orders')
        self.inventory['baseline'] = self.put('evidence/qualified-baseline.json', self.baseline)
        route = self.route('create_topic', previous=route, key='qualified')
        self.definition['topic'].update(base_view='Analytics__Orders', fields=['Analytics__Orders.n'])
        wrapped = self.load(self.candidate(route))
        self.assertEqual(wrapped['view_binding']['views']['Analytics__Orders']['path'], self.view_path)
        self.assertEqual(set(wrapped['candidate']['files']), {'orders.topic'})
        self.assertIn('Analytics__Orders', wrapped['candidate']['files']['orders.topic'])
        self.baseline['views']['Analytics__Orders']['physical_binding'] = 'ARCHIVE.ORDERS'
        self.inventory['baseline'] = self.put('evidence/wrong-physical.json', self.baseline)
        route = self.route('create_topic', previous=route, key='wrong-physical-route')
        with self.assertRaisesRegex(ValueError, 'physical_binding_changed'):
            self.candidate(route)

    def test_current_branch_plan_rechecks_names_even_if_yaml_bytes_are_unchanged(self):
        branch = S.specialist('semantic_branch')
        review = {k:branch.inventory(self.branch_yaml) for k in ('shared','branch')}
        self.baseline['evidence_ref'] = 'sha256:' + branch.digest(review)
        self.inventory['baseline'] = self.put('evidence/branch-baseline.json',self.baseline)
        route = self.route('create_topic')
        candidate = self.candidate(route)
        wrapper = self.load(candidate)
        snapshot = {'kind':'omni_semantic_branch_snapshot','schema_version':1,'context':self.context,'git_enabled':False,
                    'baseline_ref':self.baseline['evidence_ref'], 'candidate_sha256':wrapper['candidate']['candidate_sha256'],
                    'identity':self.who, 'models':self.models,'reviewed_baseline':review,
                    'current':{k:copy.deepcopy(self.branch_yaml) for k in ('shared','branch')}}
        req = {'candidate':candidate, 'route':route, 'snapshot':self.put('evidence/plan-snapshot.json', snapshot)}
        result = self.load(self.run_request('branch-plan', req))
        self.assertEqual([r['body']['fileName'] for r in result['requests']], ['orders.topic'])
        snapshot['current']['branch']['viewNames'][self.view_path] = 'OTHER__orders'
        req['snapshot'] = self.put('evidence/changed-names.json',snapshot)
        with self.assertRaisesRegex(ValueError,'native_view_names_changed'):
            self.run_request('branch-plan',req,key='changed-names')

    def test_scope_fields_and_observation_pins_are_rechecked(self):
        route = self.route('create_topic')
        source = {'route':route,'definition':self.put('contracts/fields.json', self.definition)}
        for i, (key, value) in enumerate((('connection_id','foreign'), ('context',dict(self.context, principal_id='another')),
                                         ('request',dict(self.view_observation['request'], branchId='unrelated')))):
            wrong = self.put('evidence/foreign.json',dict(self.view_observation, **{key:value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'scope_changed'):
                self.run_request('candidate',dict(source,view_observation=wrong),key='foreign-' + str(i))
        observed = {'success':True,'views':[{'name':'orders','fields':[{'name':'orders.id','type':'dimension'}]}]}
        capture = {'context':self.context, 'request':{'modelId':'model','branch_id':'dev'},
                   'response':self.put('evidence/views.json',observed)}
        self.view_observation['model_views'] = self.put('evidence/model-views.json',capture)
        ref = self.put('evidence/with-fields.json',self.view_observation)
        with self.assertRaisesRegex(ValueError, 'native_field_unobserved'):
            self.run_request('candidate',dict(source,view_observation=ref),key='missing-field')
        observed['views'][0]['fields'].extend([{'name':'total','type':'dimension'}, {'name':'n','type':'measure'}])
        capture['response'] = self.put('evidence/views.json',observed)
        self.view_observation['model_views'] = self.put('evidence/model-views.json',capture)
        ref = self.put('evidence/with-fields.json',self.view_observation)
        pin = self.run_request('candidate',dict(source,view_observation=ref),key='valid-fields')
        S.checked_candidate(self.root, P.load_project(self.root)[1], pin, route, P, D)
        self.put('evidence/views.json',{'success':False})
        with self.assertRaisesRegex(ValueError,'evidence_changed'):
            S.checked_candidate(self.root, P.load_project(self.root)[1], pin, route, P, D)

    def test_missing_observation_blocks_new_work_and_historical_record_remains_readable(self):
        del self.inventory['view_observation']
        route = self.route('create_topic')
        now = self.candidate(route)
        self.assertEqual(self.load(now)['candidate']['files'], {})
        src = self.load(now)['source']
        legacy = S.candidate_value(self.root, P.load_project(self.root)[1], src, P, D, replay_legacy=True)
        pin = self.put('contracts/saved-v1.json',legacy)
        self.assertEqual(S.checked_candidate(self.root, P.load_project(self.root)[1], pin, route, P, D), legacy)
        with self.assertRaisesRegex(ValueError,'legacy_candidate_requires_view_observation'):
            self.run_request('branch-plan', {'candidate':pin,'route':route},key='old-plan')

    def test_missing_physical_routes_upstream_and_ambiguity_stays_pending(self):
        self.inventory['physical_status'] = 'missing'
        self.assertEqual(self.load(self.route())['route'],'upstream_required')

    def test_selected_mcp_tool_and_cli_reuse_the_same_receipt(self):
        expected = self.route()
        host = module('semantic_test_mcp', 'skills/omni-artifact-accelerator/scripts/visual_mcp.py')
        bridge = host.Bridge(self.root, tool_profile='selected', enabled_tools=['semantic_model_prepare'])
        actual = bridge.call('semantic_model_prepare', {'operation':'route','request':'inputs/route-input.json'})
        self.assertEqual(actual, expected)
        spec = {'route':expected, 'definition':self.put('contracts/mcp-definition.json', self.definition)}
        cli = self.run_request('placement', spec)
        mcp = bridge.call('semantic_model_prepare', {'operation':'placement', 'request':'inputs/placement.json',
                                                     'output':'contracts/placement-receipt.json'})
        self.assertEqual(cli, mcp)

    def test_interview_scopes_answer_before_any_new_topic_measure(self):
        self.root = self.root.with_name('returns-app')
        self.setup_project(surface='app')
        self.baseline['views']['orders']['measure_definitions'] = {'n':{'aggregate_type':'count','sql':'${orders.id}'}}
        self.inventory['baseline'] = self.put('evidence/definition-baseline.json', self.baseline)
        route = self.route('create_topic')
        name = 'orders.inspected_total'
        self.definition['topic']['fields'].append(name)
        self.definition['measures'] = [{'view':'orders', 'name':'inspected_total', 'field':'orders.total',
                                       'aggregate_type':'sum', 'filters':{'orders.id':{'is':17}},
                                       'review_ref':'source/inspection-definition'}]
        req = {'route':route, 'definition':self.put('contracts/local.json', self.definition)}
        before = self.load(self.run_request('placement', req))
        self.assertIn('orders.n', before['interview']['summary'])
        self.assertEqual([row['object_id'] for row in before['interview']['exceptions']], [name])
        exception = before['interview']['exceptions'][0]
        self.assertIn('other Topics', exception['question'])
        self.assertIn('orders.id', exception['question'])
        self.assertIn('only to orders', exception['explanation'])
        self.assertFalse(self.load(self.run_request('candidate', req))['candidate']['files'])

        decision = {'scope':'topic_only','consumer_topics':['orders'],'basis':'topic_population',
                    'reason':'Only inspected orders qualify for this report.','review_ref':'chat/17'}
        decisions = {name:decision}
        self.definition['placement'] = {'schema_version':1,'input_sha256':before['review']['input_sha256'],
                                        'inventory_ref':self.baseline['evidence_ref'],'decisions':decisions}
        req['definition'] = self.put('contracts/local-reviewed.json', self.definition)
        with self.assertRaisesRegex(ValueError,'record_topic_exception_answer'):
            self.run_request('candidate', req, key='missing-answer')
        answer = {'kind':'omni_topic_placement_choice','role':'user','reference':'chat/17',
                  'response_text':'Only for inspected orders in this Topic.', 'topic_name':self.topic,
                  'context':self.context,'input_sha256':before['review']['input_sha256'],
                  'view_observation':before['view_observation'], 'decisions':decisions}
        req['placement_choice'] = self.put('evidence/exception-answer.json', answer)
        result = self.run_request('candidate', req, key='reviewed-candidate')
        self.assertIn('inspected_total', self.load(result)['candidate']['files']['orders.topic'])
        self.assertEqual(result, self.run_request('candidate', req, key='reviewed-candidate'))
        req['placement_choice'] = self.put('evidence/other-answer.json', dict(answer, topic_name='archive'))
        with self.assertRaisesRegex(ValueError,'topic_exception_answer_changed'):
            self.run_request('candidate', req, key='wrong-answer')
        req['placement_choice'] = self.put('evidence/other-message.json', dict(answer, reference='chat/other-discussion'))
        with self.assertRaisesRegex(ValueError,'topic_exception_answer_changed'):
            self.run_request('candidate', req, key='wrong-message')

        # The intake may settle separate exceptions in different conversation turns.
        other = 'orders.inspected_max'
        second = {**self.definition['measures'][0], 'name':'inspected_max','aggregate_type':'max'}
        self.definition['measures'].append(second)
        self.definition['topic']['fields'].append(other)
        self.definition.pop('placement')
        req['definition'] = self.put('contracts/two-proposals.json', self.definition)
        review = self.load(self.run_request('placement', req, key='two-proposals'))['review']
        other_decision = {**decision,'review_ref':'chat/19','reason':'The highest inspected amount is needed only here.'}
        self.definition['placement'] = {'schema_version':1, 'input_sha256':review['input_sha256'],
            'inventory_ref':self.baseline['evidence_ref'],'decisions':{**decisions, other:other_decision}}
        req['definition'] = self.put('contracts/two-decisions.json', self.definition)
        first_answer = {**answer,'input_sha256':review['input_sha256']}
        next_answer = {**first_answer,'reference':'chat/19','response_text':other_decision['reason'],
                       'decisions':{other:other_decision}}
        pins = [self.put('evidence/first.json', first_answer), self.put('evidence/second.json', next_answer)]
        req['placement_choice'] = pins[:1]
        with self.assertRaisesRegex(ValueError, 'missing_topic_exception_answer'):
            self.run_request('candidate', req, key='partial-answers')
        req['placement_choice'] = pins
        reviewed = self.load(self.run_request('candidate', req, key='original-answers'))
        self.assertEqual(reviewed['candidate']['status'], 'candidate')

    def test_previous_unreviewed_local_candidate_replays_but_cannot_prepare_branch(self):
        route = self.route('create_topic')
        self.definition['measures'] = [{'view':'orders', 'name':'other', 'field':'orders.total',
                                       'aggregate_type':'sum','review_ref':'source/legacy'}]
        self.definition['topic']['fields'].append('orders.other')
        req = {'route':route, 'definition':self.put('contracts/old-definition.json', self.definition)}
        source = self.put('inputs/old-candidate-input.json', req)
        project = P.load_project(self.root)[1]
        legacy = S.candidate_value(self.root, project, source, P, D, replay_v2=True)
        pin = self.put('contracts/old-candidate.json', legacy)
        self.assertEqual(legacy, S.checked_candidate(self.root, project, pin, route, P, D))
        with self.assertRaisesRegex(ValueError, 'rebuild_candidate_after_placement_review'):
            self.run_request('branch-plan', {'route':route, 'candidate':pin,
                                             'snapshot':self.put('evidence/preflight.json', {})}, key='old-write')

    def test_shared_field_gap_uses_semantic_handoff_on_ready_warehouse(self):
        route = self.route('create_topic')
        self.definition['topic']['fields'].append('orders.region')
        req = {'route':route, 'definition':self.put('contracts/region.json', self.definition)}
        review = self.run_request('placement', req)
        self.assertEqual(['orders.region'], [r['object_id'] for r in self.load(review)['review']['owner_requests']])
        placement = {'scope':'shared','kind':'field','owner':'sales-model','baseline_revision':'readback-1',
                     'target':{'instance_url':self.context['base_url'],'model_id':'model','branch_id':'dev'},
                     'definition':{'field_id':'orders.region'}, 'topics':['orders'], 'native_candidates':[],
                     'grain':'one row per order', 'access_cases':[{'case_id':'reader','persona':'analyst','expected':'allowed'}]}
        spec = {'schema_version':1,'kind':'analyst_backend_request_spec','route':'omni_semantic_reconstruction',
                'route_reference':'chat/shared-region','source_platform':'omni','request_id':'region-1',
                'requirements':[{'id':'region','question':'Which sales region owns each order?',
                                 'change_class':'dimension','frontend_asset_ids':['regional-sales','sales-app'],
                                 'metric_ids':['orders.region'],'semantic_placement':placement,
                                 'expected_cases':[{'case_id':'east','expectation':'first order belongs to East','expected':'East'}]}],
                'consumer_bindings':[]}
        gap = {'route':route, 'placement':review, 'requirements':self.put('inputs/region-owner.json', spec)}
        self.assertEqual(self.load(self.run_request('gap', gap)), spec)
        placement['baseline_revision'] = 'old'
        gap['requirements'] = self.put('inputs/old-owner.json', spec)
        with self.assertRaisesRegex(ValueError, 'owner_request_target_changed'):
            self.run_request('gap', gap, key='wrong-owner')

        # A shared metric ID alone cannot distinguish the requested sum from the existing count.
        self.definition['topic']['fields'] = ['orders.n']
        measure = {'field':'orders.total','aggregate_type':'sum','filters':{'orders.id':{'is':17}}}
        self.definition['measures'] = [{'view':'orders','name':'n','review_ref':'calc/change',**measure}]
        req['definition'] = self.put('contracts/sum-definition.json', self.definition)
        gap['placement'] = self.run_request('placement', req, key='sum-placement')
        placement.update(baseline_revision='readback-1', definition={'field_id':'orders.n'})
        spec['requirements'][0].update(metric_ids=['orders.n'], change_class='metric')
        gap['requirements'] = self.put('inputs/sum-owner-incomplete.json', spec)
        with self.assertRaisesRegex(ValueError, 'owner_request_measure_changed'):
            self.run_request('gap', gap, key='incomplete-sum')
        placement['definition']['semantics'] = measure
        gap['requirements'] = self.put('inputs/sum-owner.json', spec)
        self.assertEqual(self.load(self.run_request('gap', gap, key='complete-sum')), spec)

    def test_two_topics_select_same_native_field_and_join_without_local_copies(self):
        self.branch_yaml['files']['customers.view'] = 'schema: ANALYTICS\ntable_name: CUSTOMERS\ndimensions:\n  id: {}\n'
        self.branch_yaml['checksums']['customers.view'] = 'customer-checksum'
        self.branch_yaml['viewNames']['customers.view'] = 'customers'
        self.baseline['views']['customers'] = {'physical_binding':'ANALYTICS.CUSTOMERS','dimensions':['id'],'measures':[]}
        edge = {'from_field':'orders.id','to_field':'customers.id','relationship_type':'one_to_one','join_type':'left'}
        self.baseline['relationships'] = [edge]
        self.branch_yaml['files']['relationships'] = json.dumps([{'join_from_view':'orders',
            'join_to_view':'customers', 'relationship_type':'one_to_one','join_type':'left',
            'on_sql':'${orders.id} = ${customers.id}'}])
        self.branch_yaml['checksums']['relationships'] = 'edge-checksum'
        self.inventory['baseline'] = self.put('evidence/shared-baseline.json', self.baseline)
        self.view_observation['yaml_response'] = self.put('evidence/shared-model.json', self.branch_yaml)
        self.inventory['view_observation'] = self.put('evidence/shared-observation.json', self.view_observation)
        self.definition['joins'] = [dict(edge, review_ref='source/customer-grain')]
        self.definition['topic']['fields'].append('customers.id')
        prior = None
        for name in ('sales','returns'):
            self.topic = name
            self.definition['topic']['name'] = name
            prior = self.route('create_topic', previous=prior, key=name)
            request = {'route':prior, 'definition':self.put('contracts/' + name + '.json', self.definition)}
            review = self.load(self.run_request('placement', request, key=name+'-placement'))
            self.assertFalse(review['interview']['exceptions'])
            wrapped = self.load(self.run_request('candidate', request, key=name+'-candidate'))
            files = wrapped['candidate']['files']
            self.assertEqual(set(files), {name + '.topic'})
            doc, _ = S.specialist('semantic_modeler').yaml_subset(files[name + '.topic'])
            self.assertEqual((doc['fields'],doc['joins']), (['orders.n','customers.id'],{'customers':{}}))
            self.assertTrue({'relationships','views'}.isdisjoint(doc))

    def test_translation_requires_a_disposition_for_every_scoped_source_item(self):
        translator = module('semantic_source_test', 'skills/omni-artifact-translator/scripts/translate_artifact.py')
        export = {'schema_version':1, 'kind':'omni_analyst_inventory_input', 'platform':'looker', 'assets':[
            {'kind':'definition','source_id':'order_count','scope':'model','evidence_refs':['model-metric'],
             'facets':{'query':{'status':'observed','value':{'formula':'COUNT(id)'}}}},
            {'kind':'filter','source_id':None,'evidence_refs':['unknown-filter'],'facets':{}}]}
        inventory = translator.translate(json.dumps(export).encode(), 'normalized-inventory')
        inventory_pin = self.put('inputs/translated.json', inventory)
        route = self.route('translate_semantics', source_inventory=inventory_pin)
        self.assertEqual(self.load(route)['route'], 'translate_semantics')
        metric, unknown = (row['asset_key'] for row in inventory['assets'])
        self.definition['source_bindings'] = [{'asset_key':metric,'target':'orders.n','review_ref':'review-1',
                                              'semantics':'One count for each nonnull order ID.'}]
        definition = self.put('contracts/translation.json', self.definition)
        scope = {'inventory':inventory_pin,'reference':'owner-scope','required':[metric], 'deferred':{}}
        def prepare(key):
            source_scope = self.put('contracts/' + key + '-scope.json', scope)
            result = self.run_request('candidate', {'route':route,'definition':definition,'source_scope':source_scope}, key=key)
            return self.load(result)['candidate']
        with self.assertRaisesRegex(ValueError, 'source_dispositions'):
            prepare('incomplete')
        scope['required'].append(unknown)
        blocked = prepare('unresolved')
        self.assertEqual(blocked['files'], {})
        self.assertEqual(blocked['status'], 'blocked')
        scope.update(required=[metric], deferred={unknown:'Unidentified source filter belongs to a different report.'})
        ready = prepare('agreed-scope')
        self.assertEqual(ready['status'], 'candidate')
        self.assertEqual(set(ready['files']), {'orders.topic'})

    def test_user_with_limited_model_visibility_can_reuse_but_cannot_declare_absence(self):
        self.who['rolesByModel']['model']['permissions'] = ['READ']
        self.inventory['identity'] = self.put('evidence/model-user.json', self.who)
        pending = self.route('create_topic')
        self.assertEqual(self.load(pending)['route'], 'discovery_pending')
        self.inventory.update(topic_names=['orders'], suitability={'orders':{'status':'suitable','reason':'verified scope'}})
        reusable = self.route(previous=pending, key='reuse-observed')
        self.assertEqual(self.load(reusable)['route'], 'reuse_existing')

    def test_unsuitable_existing_topic_offers_a_scoped_edit(self):
        self.inventory.update(topic_names=['orders'], suitability={
            'orders':{'status':'unsuitable','reason':'Missing the approved order-count measure'}})
        initial = self.route()
        self.assertEqual(self.load(initial)['route'], 'offer_extend_topic')
        selected = self.route('extend_topic', previous=initial, key='approved-extension')
        self.assertEqual(self.load(selected)['route'], 'extend_topic')

    def test_unavailable_original_is_pending(self):
        spec, _, _, _, _ = self.bind(True)
        checks = self.load(spec['checks'])
        checks['policy'] = {'path':'evidence/future-policy.json','sha256':'0' * 64}
        spec['checks'] = self.put('contracts/incomplete-checks.json', checks)
        assessment = self.load(self.run_request('verify', spec))
        self.assertEqual(assessment['status'], 'pending')
        self.assertFalse(assessment['model_ready'])

    def test_late_dma_adoption_and_replay(self):
        route = self.route('create_topic')
        incoming = F.Fixture(self.root.parent/'foreign')
        review = self.root/'inputs/incoming.json'
        P.write_json(review,incoming.review)
        with self.assertRaisesRegex(ValueError,'record_late_dma_reconciliation'):
            P.import_dma(self.root,review)
        self.assertFalse((self.root/'inputs/dma-catalog.json').exists())
        pin = self.put('contracts/adoption.json',{'role':'user','reference':'chat/late','response_text':'Adopt this DMA review',
                  'prior_context':self.context,'destination':self.context,'action':'adopt_dma','route':route,
                  'handoff_sha256':P.digest(review.read_bytes()),'topics':[incoming.topic]})
        self.assertEqual(P.import_dma(self.root,review,pin['path'])['status'],'imported_candidate')
        self.assertEqual(P.import_dma(self.root,review)['status'],'already_imported_candidate')
        self.assertEqual(S.execute(self.root,P,'route','unused')['owner'],'dma')
        with self.assertRaisesRegex(ValueError,'dma_owner'):
            self.candidate(route)

    def bind(self, reuse):
        surface = P.load_project(self.root)[1]['surfaces'][0]
        if reuse:
            self.inventory.update(topic_names=['orders'],suitability={'orders':{'status':'suitable','reason':'exact scope and access'}})
            route = self.route()
            self.assertEqual(self.load(route)['route'],'reuse_existing')
            digest = P.digest(P.canonical(self.response))
            cand = None
        else:
            route = self.route('create_topic')
            cand = self.candidate(route)
            digest = self.load(cand)['candidate']['candidate_sha256']
        application = None
        if cand:
            raw = self.load(cand)['candidate']['files']
            after = copy.deepcopy(self.branch_yaml)
            after['files'].update(raw)
            after['checksums'].update({k:'native-revision' for k in raw})
            original = self.put('evidence/branch-yaml.json', after)
            application = self.put('evidence/branch-file.json', {'kind':'omni_branch_file_readback','model_id':'dev',
                'candidate_sha256':digest, 'context':self.context, 'source_ref':'original/branch-model','yaml_response':original})
        case = V.Case(self.context['branch_id'])
        for key in case.refs:
            def edit(r):
                r['scope']['candidate_sha256'] = digest
                if key == 'readback':
                    r['response'] = self.response
                if key == 'policy':
                    r['topic_response_sha256'] = P.digest(P.canonical(self.response))
                    if surface == 'app':
                        r['surfaces']['control'] = {'resources':[],'not_applicable_reason':'No controls on the App.'}
                        for persona in r['personas'].values():
                            persona['probes'] = [p for p in persona['probes'] if p['kind'] != 'control']
                if surface == 'app' and key in ('allowed','restricted','default'):
                    r['probes'] = [p for p in r['probes'] if p['id'] != 'control']
            case.edit(key,edit)
        for path, data in case.originals.items():
            (self.root/path).write_bytes(data)
        effective_model = self.context['branch_id'] or self.context['model_id']
        scope = {'context':self.context,'effective_model_id':effective_model,'topic':'orders','query_ref':'trial/1'}
        trial = {**scope,'query':self.query,'status':'succeeded',
                 'result':self.put('evidence/trial-result.json',{**scope,'kind':'omni_topic_trial_result','status':'complete',
                     'query_sha256':P.digest(P.canonical(self.query)),'columns':['orders.n'],'rows':[{'orders.n':3}]})}
        obs = {'schema_version':1,'kind':'omni_topic_observation','review_sha256':digest,'context':self.context,
               'observed_at':'2026-10-01T16:00:00Z','identity':self.inventory['identity'],'models':self.inventory['models'],
               'topics':{'orders':self.put('evidence/topic.json',{'context':self.context,'effective_model_id':effective_model,
                                                                 'topic_name':'orders','response':self.response})},
               'trials':{'orders':self.put('evidence/trial.json',trial)}}
        obs_pin = self.put('evidence/observation.json',obs)
        spec = {'kind':'omni_modeling_access','route':route,'candidate':cand,'topic_response_sha256':digest,
                'application':application,'checks':self.put('contracts/checks.json',case.spec),'observation':obs_pin,'fields':['orders.n']}
        access = self.run_request('access',spec)
        self.assertEqual(self.load(access)['kind'],'omni_topic_access')
        tile = {'type':'query','isSql':False,'topicName':'orders','query':self.query}
        row = {'consumer_id':'count','document_id':'doc','query_key':'1','surface':surface,'topic':'orders',
               'question':'How many orders?','grain':'order','population':'orders','access_case':'assigned audience',
               'expectation_text':'Three orders','expectation':case.refs['policy'],'disposition':'new','tile':tile}
        queries = self.run_request('queries',{'kind':'omni_topic_consumer_plan','schema_version':1,'access':access,
                                              'consumers':[row],'controls':[]})
        cycle = F.G.Lifecycle(self.root,P)
        original = cycle.evidence
        files = {'access-data':access['path'],'access-user_access':obs_pin['path'],'analysis-queries':queries['path']}
        cycle.evidence = lambda name, content=None: files.get(name) or original(name, content)
        # Lifecycle's default fixture sets fixture-user. Use the real scoped principal in the gate.
        return spec, access, queries, tile, cycle

    def check_binding(self,reuse):
        spec, access, queries, tile, cycle = self.bind(reuse)
        data={'source_scope':'orders','user_identity':'analyst','evidence':{'data':access['path'],'user_access':spec['observation']['path']}}
        P.stage_record(self.root,dict(data,stage='access'))
        cycle.stage('analysis')
        params = dict(surface='dashboard',document_id='doc',context=self.context,presentations={'data':{'1':tile},'order':['1']})
        self.assertEqual(D.guard(self.root,P,**params)['policy'],'omni-modeling-v1')
        bad = copy.deepcopy(tile)
        bad['topicName'] = 'other'
        params['presentations']['data']['1'] = bad
        with self.assertRaises(ValueError):
            D.guard(self.root,P,**params)
        wrong = dict(spec, fields=['orders.missing'])
        with self.assertRaisesRegex(ValueError,'field_missing'):
            self.run_request('access',wrong,key='wrong')

    def test_reused_topic_through_saved_consumer(self):
        self.check_binding(True)

    def test_authored_topic_through_saved_consumer(self):
        self.check_binding(False)

    def test_deployment_wave_handoff_from_normal_cli_keeps_blocked_status_and_exact_scope(self):
        wave = S.specialist('omni_wave_receipt')
        route = self.route('create_topic')
        target = {'instance_url':self.context['base_url'],'model_id':'model','branch_id':'dev'}
        case = {'case_id':'group','dashboard_id':'doc','wave_id':'current','query_sha256':wave.digest('query'),
                'state_sha256':wave.digest('filters'),'expected_sha256':wave.digest('rows')}
        plan = {'kind':'omni_migration_wave','schema_version':1,'target':target,'action':'build','wave_id':'current',
                'baseline':{**target,'branch_id':None,'revision':9,'authored':{},'resolved':{},'schema':{}},
                'changes':{'orders.topic':'{"base_view":"order"}'},'resolved_changes':{'orders.topic':'{"base_view":"order"}'},
                'new_files':['orders.topic'],'portfolio':{'wave_ids':['current'],'dashboard_ids':['doc'],'cases':[case]}}
        report = {'kind':wave.RECEIPT,'schema_version':1,'target':target,'action':'build','wave_id':'current',
                  'request_sha256':wave.digest(plan),'execution_mode':'simulation','steps':[],'status':'blocked',
                  'started_at':'2026-01-01T00:00:00+00:00','finished_at':'2026-01-01T00:00:01+00:00','approvals':[],
                  'external_authorization_conferred':False,'native_verified':False,'finding':'wave.denied'}
        report['receipt_sha256'] = wave.digest(report)
        req = {'route':route,'plan':self.put('inputs/wave.json',plan),'receipt':self.put('evidence/wave.json',report)}
        self.put('inputs/handoff.json',req)
        output = 'contracts/deployment-wave-current.json'
        cli = [sys.executable,'-I','-S','-B',P.__file__,'semantic-model','--operation','deployment-wave','--project',
               str(self.root),'--request','inputs/handoff.json','--output',output]
        run = subprocess.run(cli,capture_output=True,text=True)
        self.assertEqual(run.returncode,0,(run.stdout,run.stderr))
        saved = self.load(D.pin(self.root,output,P))
        self.assertEqual(saved['assessment']['observed_status'],'blocked')
        self.assertEqual(saved['assessment']['case_denominator'],1)
        self.assertEqual(saved['assessment']['case_status_counts']['not_run'],1)
        self.assertFalse(saved['authorizes_target_write'])
        changed = {**plan,'target':{**target,'branch_id':'wrong'}}
        req['plan'] = self.put('inputs/wrong-wave.json',changed)
        self.put('inputs/handoff.json',req)
        with self.assertRaisesRegex(ValueError,'deployment_wave_destination_changed'):
            S.execute(self.root,P,'deployment-wave','inputs/handoff.json',output)

    def test_shared_standalone_topic_prepares_native_app_from_sparse_plan(self):
        self.root = self.root.with_name('shared-app')
        self.setup_project(surface='app', branch=None)
        spec, access, queries, tile, cycle = self.bind(True)
        P.stage_record(self.root, {'stage':'access','source_scope':'orders','user_identity':'analyst',
            'evidence':{'data':access['path'],'user_access':spec['observation']['path']}})
        cycle.stage('analysis')
        def delivery(artifact):
            checks = self.load(spec['checks'])
            observations = []
            for pin in checks['access']:
                observed = self.load(pin)
                document = next(probe for probe in observed['probes'] if probe['id'] == 'document')
                document['artifact_sha256'] = artifact
                observations.append(self.put('evidence/delivery-'+observed['id']+'.json', observed))
            checks['access'] = observations
            self.run_request('delivery', {'access':access,'queries':queries,'artifact_sha256':artifact,
                'checks':self.put('contracts/checked-app-delivery.json', checks)})
        F.assert_shared_app_create(self, cycle, self.context, tile, 'count', 'doc', queries, 'omni-modeling-v1',
                                   delivery=delivery)


if __name__ == '__main__':
    unittest.main()
