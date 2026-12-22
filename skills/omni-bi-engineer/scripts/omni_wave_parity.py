"""Bridge checked Looker tile comparisons to the model owner's main-only regression portfolio."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import importlib.util
from pathlib import Path
import re


def module(name, path):
    spec = importlib.util.spec_from_file_location(name,path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


HERE = Path(__file__).resolve().parent
W = module('oaa_wave_contract',HERE/'omni_wave_receipt.py')
A = module('oaa_wave_looker',HERE.parents[1]/'omni-artifact-translator/scripts/looker_parity.py')


def regression_scope(portfolio, bindings, *, full_sweep=False, sample_size=3, budget_seconds=3600,
                     promotions=None, topic_regression=None):
    """Bind a complete Looker migration roster to the exact registered cases."""
    scope = {'kind':'looker_model_regression.v1','mode':'migration','platform':'looker','surface':'dashboard',
             'full_sweep':full_sweep,'sample_size':sample_size,'budget_seconds':budget_seconds,
             'bindings':deepcopy(bindings)}
    if promotions is not None:
        scope['promotions'] = deepcopy(promotions)
    if topic_regression is not None:
        scope['topic_regression'] = deepcopy(topic_regression)
    return W.checked_looker_scope(scope, portfolio)


def migration_portfolio(groups, **options):
    """Register (LookerWave, wave ID) pairs for one main destination, without executing a query."""
    cases, bindings = [], {}
    main = None
    for adapter, wave_id in groups:
        W.need(isinstance(adapter, LookerWave), 'parity_looker_wave_required')
        W.need(main is None or adapter.main == main, 'parity_mixed_destinations')
        main = adapter.main
        registered, index = adapter._registration(wave_id)
        cases.extend(registered)
        bindings.update(index)
        W.need(len(cases) <= W.MAX_CASES, 'portfolio_cases')
    portfolio = {'wave_ids':sorted({c['wave_id'] for c in cases}),
                 'dashboard_ids':sorted({c['dashboard_id'] for c in cases}), 'cases':cases}
    return {**portfolio, 'looker_regression':regression_scope(portfolio, bindings, **options)}


def branch_registration(groups, *, target, wave_id, mode, authenticate=None):
    """Reopen the saved dashboard evidence for an existing-branch comparison.

    Only a trusted host passes this in-memory result to DMA. The independent
    roster must still match. Never downgrade a missing prior to a new wave.
    """
    W.checked_target(target)
    groups = list(groups)
    main = dict(target, branch_id=None)
    W.need(groups and all(isinstance(adapter, LookerWave) and adapter.main == main
                          for adapter, _ in groups), 'parity_main_destination_required')
    inputs = private_regression_inputs(groups, mode=mode, authenticate=authenticate)
    portfolio = inputs['portfolio']
    W.need(wave_id in portfolio['wave_ids'] and set(inputs['prior']) == set(inputs['requests']),
           'parity_prior_result_required')
    return dict(portfolio=portfolio, looker_regression=regression_scope(portfolio, inputs['bindings']),
                inputs=inputs)


def private_regression_inputs(groups, *, mode, initial_waves=(), authenticate=None):
    """Rebuild private request material from checked OAA pins. Never serialize in a wave plan.

    Pair this with the public migration_portfolio. The operator must independently
    authenticate the complete population and the active principal before dispatch.
    """
    groups = list(groups)
    roster = migration_portfolio(groups)
    bindings = roster.pop('looker_regression')['bindings']
    W.need(mode in ('simulation', 'qualified_host') and W.names(list(initial_waves))
           and set(initial_waves) <= set(roster['wave_ids']), 'private_wave_scope')
    expected = 'live_tenant' if mode == 'qualified_host' else 'synthetic_fixture'
    cases = {c['case_id']: c for c in roster['cases']}
    requests, prior = {}, {}
    for original, wave_id in groups:
        wave = LookerWave(original.path, original.main)
        W.need(wave.spec_sha256 == original.spec_sha256 and wave.capture['evidence_mode'] == expected,
               'parity_evidence_mode')
        members, revisions = [], set()
        for key in wave.cases:
            inputs, query = wave._inputs(key, with_request=True)
            item, ctx, _, obs = inputs
            case = wave._baseline(key, wave_id, inputs)
            cid = case['case_id']
            W.need(cases[cid] == case and cid not in requests, 'parity_case_changed')
            members.append(case)
            runtime = obs['observations']['target']['runtime']
            W.need(not A.runtime_issues(runtime, wave.preflight, ctx, 'target')
                   and all(runtime.get(k) == v for k, v in wave.main.items()), 'parity_target_scope')
            revisions.add(runtime['model_revision'])
            profile = item['profiles']['target']
            headers = profile['headers']
            columns = sorted(profile['columns'], key=lambda c: c['ordinal'])
            types = {c['target']:c['type'] for c in item['columns']}
            W.need(profile['format'] == 'csv' and headers and len(headers) == len(set(headers))
                   and len(columns) == len(headers) == len(types)
                   and [c['ordinal'] for c in columns] == list(range(len(headers)))
                   and {c['field'] for c in columns} == set(types), 'parity_csv_columns')
            requests[cid] = {
                'case_sha256': W.digest(case), 'principal_ref': runtime['principal_ref'],
                'scope_sha256': runtime['scope_sha256'],
                'query_proof': {k:ctx[k] for k in ('source_query_sha256', 'compiled_sql_sha256',
                                                    'target_request_sha256')},
                'binding': {'query': query, 'timezone': runtime['timezone'], 'columns': headers,
                            'ordered': bool(query.get('sorts')),
                            'numeric_fields': [h for h,c in zip(headers, columns)
                                               if types[c['field']] == 'number']}}
        if wave_id not in initial_waves:
            W.need(len(revisions) == 1, 'parity_mixed_revisions')
            checked = wave.compare_main(members, revisions.pop(), mode=mode, authenticate=authenticate)
            for cid, result in checked.items():
                W.need(result.get('http_status') == 200 and result.get('actual_sha256')
                       == cases[cid]['expected_sha256'], 'parity_prior_result_required')
                prior[cid] = result['evidence_sha256']
        W.need(A.F.raw_sha(A.F.read_file(wave.path)) == wave.spec_sha256, 'parity_spec_changed')
    W.need(set(requests) == set(cases), 'parity_case_scope')
    return {'kind':'looker_private_inputs.v1', 'mode':mode, 'target':deepcopy(groups[0][0].main),
            'portfolio':roster, 'bindings':bindings, 'requests':requests, 'prior':prior}


_FIELD = re.compile(r'([A-Za-z_]\w*)\.([A-Za-z_]\w*)(?:\[[A-Za-z_]\w*\])?', re.ASCII)


class _Dependencies:
    """Only typed query slots are identifiers. Never scan titles, labels or filter values."""
    def __init__(self, model_id):
        self.model_id = model_id
        self.fields, self.views, self.topics = set(), set(), set()
        self.complete = True

    def field(self, name):
        match = isinstance(name, str) and _FIELD.fullmatch(name)
        if not match or not W.ident('.'.join(match.groups())):
            self.complete = False
            return
        self.fields.add('.'.join(match.groups()))
        self.views.add(match[1])

    def name(self, values, name):
        if W.ident(name):
            values.add(name)
        else:
            self.complete = False

    def query(self, query):
        if not isinstance(query, dict):
            self.complete = False
            return
        # Unknown query features may add implicit consumers. Do not narrow on partial knowledge.
        if (query.get('modelId', self.model_id) != self.model_id
                or set(query) - {'fields','table','base_view','modelId','topic','join_paths_from_topic_name',
                                 'calculations','sorts','filters','pivots','limit'}):
            self.complete = False
        for key in ('base_view','table'):
            if key in query:
                self.name(self.views, query[key])
        for key in ('topic','join_paths_from_topic_name'):
            if key in query:
                self.name(self.topics, query[key])
        calculations = query.get('calculations', [])
        aliases = set()
        if not isinstance(calculations, list):
            self.complete = False
            calculations = []
        for calc in calculations:
            if (not isinstance(calc, dict) or set(calc) != {'calc_name','sql_expression'}
                    or not W.ident(calc['calc_name']) or '.' in calc['calc_name'] or calc['calc_name'] in aliases):
                self.complete = False
                continue
            aliases.add(calc['calc_name'])
            pending = [calc['sql_expression']]
            while pending:
                node = pending.pop()
                if not isinstance(node, dict):
                    self.complete = False
                elif node.get('type') == 'field' and set(node) == {'type','field_name'}:
                    self.field(node['field_name'])
                elif (node.get('type') == 'call' and set(node) == {'type','operator','operands'}
                      and node['operator'] == 'Omni.OMNI_PIVOT_OFFSET'
                      and isinstance(node['operands'], list) and len(node['operands']) == 3):
                    pending.extend(node['operands'])
                elif node.get('type') != 'literal' or set(node) - {'type','value','string_value'}:
                    self.complete = False
        fields = query.get('fields')
        if not isinstance(fields, (list, dict)) or not fields:
            self.complete = False
        else:
            # Query-view helpers map field ID to output alias. Aliases are not field IDs.
            for field in fields:
                if not isinstance(field, str) or field not in aliases:
                    self.field(field)
        filters = query.get('filters', {})
        if isinstance(filters, dict):
            for field in filters:
                self.field(field)
            # Composite typed filters still target the enclosing field. More general
            # workbook predicates may contain expressions or field comparisons.
            pending = list(filters.values())
            while pending:
                rule = pending.pop()
                if (not isinstance(rule, dict) or rule.get('type') not in
                        ('number','string','date','boolean','null','composite') or set(rule) -
                        {'type','kind','conjunction','filters','is_negative','treat_nulls_as_false',
                         'left_side','right_side','values'} or not isinstance(rule.get('filters', []), list)
                        or not isinstance(rule.get('values', []), list)
                        or any(isinstance(v, (dict, list)) for v in
                               [*rule.get('values', []), rule.get('left_side'), rule.get('right_side')])):
                    self.complete = False
                else:
                    pending.extend(rule.get('filters', []))
        else:
            self.complete = False
        for key in ('pivots','sorts'):
            rows = query.get(key, [])
            if not isinstance(rows, list):
                self.complete = False
                continue
            for value in rows:
                if key == 'sorts' and isinstance(value, dict):
                    if set(value) - {'column_name','sort_descending'}:
                        self.complete = False
                    value = value.get('column_name')
                if not isinstance(value, str) or value not in aliases:
                    self.field(value)

    def controls(self, listeners, mapping):
        if listeners is None:
            self.complete = False
            return
        for source in listeners.values():
            target = mapping['filter_map'].get(source, {}).get('target_filter', {}).get('field')
            # A cleared control may have no effective filter but still expose a mapped field.
            self.field(target if target is not None else mapping['fields'].get(source))

    def workbook(self, doc, controls, key, query):
        saved = doc['tiles'].get(key)
        if (not saved or not query or doc['drafts'] or saved['scope_sha256'] != doc['scope_sha256']
                or saved['query_sha256'] != W.digest(query) or not W.hashed(saved.get('tile_sha256'))):
            self.complete = False
        # No narrower helper-to-tile or control-to-tile proof. Include all helpers and
        # control dependencies on this document, regardless of display labels.
        for helper in doc['helpers'].values():
            if (helper['scope_sha256'] != doc['scope_sha256']
                    or helper['query_sha256'] != W.digest(helper['query'])):
                self.complete = False
            self.query(helper['query'])
        if controls is None:
            self.complete = False
        else:
            for control in controls.values():
                if not isinstance(control, dict):
                    self.complete = False
                    continue
                if set(control) - {'id','field','topic','consumer_ids'}:
                    self.complete = False
                self.field(control.get('field'))
                if 'topic' in control:
                    self.name(self.topics, control['topic'])
        # Follow workbook-local dependencies transitively, including fields used only
        # through a control, without mistaking labels or SQL text for references.
        pending = [e for e in doc['edits'] if key in e['tiles'] or e['controls']]
        by_field, visited = {}, set()
        for edit in doc['edits']:
            if edit.get('field'):
                by_field.setdefault(edit['field'], []).append(edit)
        while pending:
            edit = pending.pop()
            if edit['id'] in visited:
                continue
            visited.add(edit['id'])
            if edit.get('tier') != 'local' or not edit.get('field'):
                self.complete = False
            if edit.get('field'):
                self.field(edit['field'])
            for dependency in edit['depends_on']:
                self.field(dependency)
                pending.extend(by_field.get(dependency, []))

    def binding(self, tile_id, case):
        return {'case_sha256':W.digest(case), 'tile_id':tile_id, 'topics':sorted(self.topics),
                'views':sorted(self.views), 'fields':sorted(self.fields),
                'complete':bool(self.complete and self.topics and self.views and self.fields)}


def _typed_cell(value, kind):
    value = A.R.column_value(value,kind)
    if isinstance(value,Decimal):
        # Keep all digits without rounding the Decimal to the current working precision.
        text = format(value,'f')
        return (text.rstrip('0').rstrip('.') if '.' in text else text) if value else '0'
    return value


class LookerWave:
    """One checked dashboard/state. Reuse this object for all its tiles in one regression pass."""
    def __init__(self, spec_path, main_target):
        self.path = Path(spec_path)
        self.root = self.path.absolute().parent
        spec_bytes = A.F.read_file(self.path)
        self.spec_sha256 = A.F.raw_sha(spec_bytes)
        self.spec = A.F.decode(spec_bytes)
        self.main = dict(main_target)
        target = self.spec['target']
        W.need(set(self.main) == {'instance_url','model_id','branch_id'} and self.main['branch_id'] is None
               and all(target.get(k) == v for k,v in self.main.items()) and 'branch_id' in target,
               'parity_main_destination_required')
        _,self.capture = A.capture_pin(self.root,self.spec['capture'])
        self.plan = A.plan(self.capture,self.spec['scope'])
        self.cases = {row['binding_id']:row for row in self.plan['cases']}
        self.preflight = A.F.decode(A.pinned(self.root,self.spec['preflight'])[1])
        A.eligible(self.preflight,self.capture,self.spec['capture']['sha256'],self.spec['target'])
        self.defaults = A.F.decode(A.pinned(self.root,self.spec['topic_defaults'])[1])
        self.source_queries = A.indexed_capture(self.capture)[1]

    def _inputs(self, binding_id, *, with_request=False):
        case = self.cases[binding_id]
        item = self.spec['cases'][binding_id]
        row,_ = A.compile_receipt(self.root,item['compilation'],case,self.plan,self.capture)
        q = self.source_queries['query',case['source_query_id']]
        effective = {**(q.get('filters') or {}),**row['filter_overrides']}
        body = A.target_request(case,item['mapping'],self.spec['target'],self.defaults,q,effective)
        ctx = A.linked_context(case,row,body,self.spec,self.capture['evidence_mode'])
        path,raw = A.pinned(self.root,item['observation'])
        obs = A.F.decode(raw)
        W.need(obs.get('schema_version') == 'looker-parity-observation.v1' and obs.get('binding') == ctx,'parity_observation_scope')
        inputs = item,ctx,path,obs
        return (inputs, body['query']) if with_request else inputs

    def _case_id(self, binding_id, wave_id):
        identity = [self.capture['request']['source_instance'], self.plan['dashboard_id'],binding_id,wave_id]
        return 'case-'+W.digest(identity)

    def baseline(self, binding_id, wave_id):
        """Register independent source results before the merge; the target result is unnecessary."""
        W.need(W.ident(wave_id),'wave_id')
        return self._baseline(binding_id, wave_id, self._inputs(binding_id))

    def _baseline(self, binding_id, wave_id, inputs):
        item,ctx,path,obs = inputs
        source = obs['observations']['source']
        W.need(not A.runtime_issues(source.get('runtime'),self.preflight,ctx,'source'),'parity_source_scope')
        _, raw = A.pinned(path.parent,source['file'])
        rows = A.R.rows(raw,item['profiles']['source'],A.F.decode)
        W.need(rows,'parity_source_empty')
        columns = item['columns']
        fields = [c['source'] for c in columns]
        W.need(len(set(fields)) == len(fields) and all(set(row) == set(fields) for row in rows),'parity_columns')
        counts = Counter(W.digest([_typed_cell(r[c['source']],c['type']) for c in columns]) for r in rows)
        query_hash = W.digest({k:ctx[k] for k in ('source_query_sha256','compiled_sql_sha256','target_request_sha256')})
        state_hash = W.digest({'binding':ctx,'definition':self.plan['definition_fingerprint'],'scope':self.plan['scope'],
                               'columns':columns,'profiles':item['profiles'],'mapping':item['mapping']})
        return {'case_id':self._case_id(binding_id,wave_id),'wave_id':wave_id,'dashboard_id':self.plan['dashboard_id'],
                'query_sha256':query_hash,'state_sha256':state_hash,
                'expected_sha256':W.digest({'source_multiset':sorted(counts.items()),'query':query_hash,'state':state_hash})}

    def regression_bindings(self, wave_id):
        """Return one exact binding per source case, unioning every component of the same tile."""
        return self._registration(wave_id)[1]

    def _registration(self, wave_id):
        W.need(W.ident(wave_id), 'wave_id')
        # Reopen the original pins, including preflight, defaults and capture, rather than
        # deriving lineage from a caller's cached or edited in-memory object.
        wave = LookerWave(self.path, self.main)
        W.need(wave.spec_sha256 == self.spec_sha256, 'parity_spec_changed')
        W.need(wave.spec.get('schema_version') == 'looker-parity-spec.v1' and wave.cases and
               set(wave.spec['cases']) == set(wave.cases) and not any(a['gaps'] for a in wave.plan['assets']),
               'parity_case_scope')
        dashboard = A.indexed_capture(wave.capture)[0]
        elements = {e['id']:e for e in dashboard['dashboard_elements']}
        rebuilt = A.rebuilt_ids(wave.spec, wave.plan['cases'])
        cases, by_tile, queries = [], {}, {}
        for key, row in wave.cases.items():
            inputs, query = wave._inputs(key, with_request=True)
            case = wave._baseline(key, wave_id, inputs)
            tile = row['element_id']
            cases.append((case, tile))
            deps = by_tile.setdefault(tile, _Dependencies(wave.main['model_id']))
            deps.query(query)
            if wave.capture.get('status') != 'complete':
                deps.complete = False
            if dashboard.get('dashboard_filters'):
                source = wave.source_queries['query',row['source_query_id']]
                deps.controls(A.P.listeners(elements[tile], source), inputs[0]['mapping'])
            if not row['merge_component']:
                queries[tile] = query
            elif tile not in rebuilt:
                # Individual components cannot prove the final merge keys or grain.
                deps.complete = False
        for tile in rebuilt:
            # The combined result has a separate query and readback. Never use component
            # arithmetic as a substitute for the saved result's independent proof.
            result = A.compare_rebuilt(wave.root, wave.spec, wave.plan, wave.capture, wave.preflight, tile)
            proof = A.F.decode(A.pinned(wave.root, wave.spec['rebuilt_merges'][tile])[1])
            readback = A.F.decode(A.pinned(wave.root, proof['readback'])[1])
            query = readback['state']['queryPresentations']['data'][proof['query_key']]['query']
            queries[tile] = query
            by_tile[tile].query(query)
            if result['status'] != 'matched':
                by_tile[tile].complete = False
        if 'regression_workbook' in wave.spec:
            wave._workbook(by_tile, queries)
        index = {case['case_id']:by_tile[tile].binding(tile, case) for case, tile in cases}
        W.need(A.F.raw_sha(A.F.read_file(self.path)) == self.spec_sha256, 'parity_spec_changed')
        return [case for case, _ in cases], index

    def _workbook(self, by_tile, queries):
        """Supplement target requests with an explicitly pinned Looker workbook audit document."""
        link = self.spec['regression_workbook']
        doc = A.F.decode(A.pinned(self.root, link['document'])[1])
        pins = {k:doc[k] for k in ('source','source_revision','capture_sha256','target','document_sha256',
                                  'workbook_model_id','workbook_revision','workbook_sha256','baseline_sha256','access_sha256')}
        source = {'platform':'looker','origin':self.capture['request']['source_instance'],
                  'dashboard_id':self.plan['dashboard_id']}
        revision = self.capture['request'].get('source_revision')
        W.need(doc['source'] == source and doc['capture_sha256'] == self.spec['capture']['sha256']
               and (not revision or doc['source_revision'] == revision)
               and doc['target']['origin'] == self.main['instance_url'] and doc['target']['revision']
               and doc['workbook_revision'] and doc['workbook_model_id'] and doc['scope_sha256'] == W.digest(pins)
               and doc['access_sha256'] == A.F.sha(self.preflight['access_scopes'])
               and all(W.hashed(doc[k]) for k in ('document_sha256','workbook_sha256','baseline_sha256',
                                                   'controls_sha256')), 'parity_workbook_scope')
        # The audit exports only a hash of the controls. A nonempty set needs its raw pin.
        controls = {} if doc['controls_sha256'] in (W.digest({}), W.digest({'data':{}})) else None
        if 'controls' in link:
            raw = A.F.decode(A.pinned(self.root, link['controls'])[1])
            W.need(isinstance(raw, dict) and W.digest(raw) == doc['controls_sha256'], 'parity_workbook_controls')
            controls = raw.get('data', raw)
            W.need(isinstance(controls, dict), 'parity_workbook_controls')
        consumers = Counter(link['tiles'].values())
        for tile, deps in by_tile.items():
            key = link['tiles'].get(tile)
            deps.workbook(doc, controls, key, queries.get(tile))
            if consumers[key] != 1:
                deps.complete = False

    def compare_main(self, portfolio_cases, revision, *, mode, authenticate=None):
        """Rebuild from original files. A live host must independently attest this evidence and current revision."""
        mode_expected = {'simulation':'synthetic_fixture','qualified_host':'live_tenant'}
        W.need(mode in mode_expected and self.capture['evidence_mode'] == mode_expected[mode],'parity_evidence_mode')
        approved = {c['case_id']:c for c in portfolio_cases}
        waves = {case['wave_id'] for case in portfolio_cases}
        W.need(approved and len(waves) == 1 and len(approved) == len(portfolio_cases),'parity_case_scope')
        wave = waves.pop()
        W.need({self._case_id(key,wave) for key in self.cases} == set(approved),'parity_case_scope')
        W.need(A.F.raw_sha(A.F.read_file(self.path)) == self.spec_sha256,'parity_spec_changed')
        captured_report = A.compare(self.path)
        W.need(captured_report['target'] == self.spec['target'] and captured_report['scope'] == self.plan['scope']
               and captured_report['capture_sha256'] == self.spec['capture']['sha256']
               and captured_report['definition_fingerprint'] == self.plan['definition_fingerprint']
               and captured_report['preflight_sha256'] == self.spec['preflight']['sha256']
               and captured_report['topic_defaults_sha256'] == self.spec['topic_defaults']['sha256']
               and captured_report['evidence_mode'] == mode_expected[mode],'parity_compare_inputs_changed')
        proof = W.digest(captured_report)
        results = {}
        for row in captured_report['cases']:
            key = row['binding_id']
            portable_id = self._case_id(key,wave)
            case = approved[portable_id]
            original = self.baseline(key,case['wave_id'])
            W.need(original == case,'parity_case_changed')
            item,ctx,_,obs = self._inputs(key)
            runtime = obs['observations']['target']['runtime']
            W.need(all(k in runtime and runtime[k] == v for k,v in self.main.items())
                   and W.encoded(runtime.get('model_revision')) == W.encoded(revision) and revision is not None
                   and row.get('binding') == ctx and row.get('observation_sha256') == item['observation']['sha256'],
                   'parity_main_revision_or_context_changed')
            evidence = {'main':self.main,'revision':revision,'case_sha256':W.digest(case),'report_sha256':proof,
                        'source_sha256':row.get('source_sha256'),'target_sha256':row.get('target_sha256'),
                        'observation_sha256':row.get('observation_sha256')}
            W.need(all(W.hashed(evidence[k]) for k in ('source_sha256','target_sha256','observation_sha256')),'parity_result_evidence')
            if mode == 'qualified_host':
                W.need(callable(authenticate) and authenticate(evidence) is True,'parity_origin_unverified')
            response = {'target':self.main.copy(),'model_revision':revision,'case_sha256':W.digest(case),
                        'evidence_sha256':W.digest(evidence),'http_status':422}
            # Ambiguities including unverified merged output, cutoff ties, missing tiles, and stale
            # populations leave the portfolio pending even when some component arithmetic matches.
            if row['status'] == 'mismatch':
                response.update(http_status=200,actual_sha256=W.digest({'mismatch':evidence}))
            elif row['status'] == 'matched' and captured_report['status'] == 'matched':
                response.update(http_status=200,actual_sha256=case['expected_sha256'])
            results[portable_id] = response
        W.need(A.F.raw_sha(A.F.read_file(self.path)) == self.spec_sha256,'parity_spec_changed')
        W.need(set(results) == set(approved),'parity_case_scope')
        return results
