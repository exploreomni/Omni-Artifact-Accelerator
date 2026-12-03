"""Bridge checked Looker tile comparisons to the model owner's main-only regression portfolio."""
from collections import Counter
from decimal import Decimal
import importlib.util
from pathlib import Path


def module(name, path):
    spec = importlib.util.spec_from_file_location(name,path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


HERE = Path(__file__).resolve().parent
W = module('oaa_wave_contract',HERE/'omni_wave_receipt.py')
A = module('oaa_wave_looker',HERE.parents[1]/'omni-artifact-translator/scripts/looker_parity.py')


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

    def _inputs(self, binding_id):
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
        return item,ctx,path,obs

    def _case_id(self, binding_id, wave_id):
        identity = [self.capture['request']['source_instance'], self.plan['dashboard_id'],binding_id,wave_id]
        return 'case-'+W.digest(identity)

    def baseline(self, binding_id, wave_id):
        """Register independent source results before the merge; the target result is unnecessary."""
        W.need(W.ident(wave_id),'wave_id')
        item,ctx,path,obs = self._inputs(binding_id)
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
