"""Plan Looker tile comparisons, translate typed filters, and reconcile private observations."""
import argparse
import copy
import csv
import importlib.util
import json
import re
import sys
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit


def sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = sibling('looker_compile_plan')
M = sibling('looker_parity_mapping')
R = sibling('looker_parity_rows')
V = sibling('looker_presentation')
C, F, need = P.C, P.F, M.require
PROFILE = 'omni-query-typed-v1'


def pinned(root, pin):
    need(isinstance(pin,dict) and set(pin)=={'path','sha256'} and isinstance(pin['path'],str)
         and not any(x in pin['path'] for x in ('\\',':','\0')) and not Path(pin['path']).is_absolute()
         and all(x not in ('','.','..') for x in pin['path'].split('/')), 'private_relative_pin_required')
    path=root/pin['path']
    raw=F.read_file(path,F.MAX_JSON)
    need(F.raw_sha(raw)==pin['sha256'],'evidence_pin_changed')
    return path, raw


def capture_pin(root, pin):
    path, _ = pinned(root,pin)
    cap=C.check_capture(path)
    need(F.raw_sha(F.read_file(path))==pin['sha256'],'capture_changed')
    return path,cap


def indexed_capture(cap):
    source = cap['source']
    dash=C.dashboard(source['dashboard_export'])
    deps={(d['kind'],d['id']):d['payload'] for d in source['dependencies']}
    need(len(deps)==len(source['dependencies']), 'duplicate_dependency')
    return dash,deps


def plan(cap, selected=None):
    dash,deps=indexed_capture(cap)
    elements={e['id']:e for e in dash['dashboard_elements']}
    need(len(elements)==len(dash['dashboard_elements']),'duplicate_tile_identity')
    view_ids = {v['element_id'] for v in cap['request']['views'] if v['element_id'] is not None}
    allowed = set(elements) & view_ids if cap['request']['views'] else set(elements)
    selected = [eid for eid in elements if eid in allowed] if selected is None else selected
    need(M.ids(selected) and selected and set(selected)<=allowed and len(selected)<=200,'selected_scope')
    req=cap['request']
    all_cases=[]; assets=[]
    for eid in selected:
        element=elements[eid]
        refs=C.references('dashboard',{'dashboard_elements':[element]})
        merges=[x for k,x in refs if k=='merge_query']
        components=[]
        if merges:
            if len(merges)==1 and ('merge_query',merges[0]) in deps:
                for ordinal,member in enumerate(deps['merge_query',merges[0]].get('source_queries') or []):
                    qid=member.get('query_id')
                    components.append((deps.get(('query',qid)),{'merge_id':merges[0],'ordinal':ordinal},qid))
        else:
            q, _=P.tile_query(element,deps)
            if q:
                components=[(q,None,q['id'])]
        unresolved=[]
        if not components:
            content=element.get('type') in ('text','text_tile','button','image','markdown','note') and not refs
            unresolved=[] if content else ['missing_query_or_merge_definition']
        for q, component, qid in components:
            key='tile-'+F.sha([dash['id'],eid,component,qid,req['state']])[:24]
            case={'binding_id':key,'element_id':eid,'source_query_id':qid,'merge_component':component,
                  'source_query_sha256':F.sha(q) if q else None,'reason':None,'compile_request':None}
            if not q:
                case['reason']='missing_component_query_definition'
            else:
                kind = M.map_kind(q,element,deps.get(('merge_query',merges[0])) if len(merges)==1 else None)
                if kind:
                    case['map_kind'] = kind
                state=req['state']
                row={}
                problem=P.tile_binding(dash,element,P.filter_defaults(dash),q,{'controls':state['filters'],
                                   'parameters':state['parameters']},row,{'timezone':state['timezone']})
                # An unapplied dashboard control does not remove the original tile from the scope.
                if problem=='control_does_not_apply_to_tile':
                    problem=P.tile_binding(dash,element,P.filter_defaults(dash),q,{},row,{'timezone':state['timezone']})
                if problem:
                    case['reason']=problem
                else:
                    binding={'binding_id':key,'element_id':eid,'source_query_id':qid,
                             'expected_baseline_sha256':F.sha(q),'filter_overrides':row['filter_overrides'],
                             'context_reference':'Reviewed dashboard controls and captured query.'}
                    if component is not None:
                        binding['merge_component']=component
                    compile_req=copy.deepcopy(req)
                    compile_req.update(capture_id=key, views=[{'element_id':eid,'tab_id':None,'layout_id':None}],
                                       compilations=[binding], queries=[],renders=[])
                    case['compile_request']=C.validate_request(compile_req)
            all_cases.append(case)
        qs=[q for q,_,_ in components if q]
        assets.append({'element_id':eid,'type':element.get('type'),'cases':[r['binding_id'] for r in all_cases if r['element_id']==eid],
                       'gaps':unresolved,'layout':[p for lay in dash.get('dashboard_layouts') or [] for p in
                                                 lay.get('dashboard_layout_components') or [] if p.get('dashboard_element_id')==eid],
                       'visuals':[M.captured_visual(q,element,deps.get(('merge_query',merges[0])) if len(merges)==1 else None) for q in qs],
                       'builder_handoff':M.handoff(dash,element,qs,merges,P.listeners)})
    return {'schema_version':'looker-parity-plan.v1','dashboard_id':dash['id'],'scope':selected,
            'definition_fingerprint':cap['source']['definition_fingerprint'],'state_sha256':F.sha(req['state']),
            'evidence_mode':cap['evidence_mode'],'assets':assets,'cases':all_cases}


def compile_receipt(root, pin, case, plan_value, capture):
    path, cap=capture_pin(root,pin)
    need(case['compile_request'] and cap['status']=='complete' and cap['request']==case['compile_request']
         and cap['source']['definition_fingerprint']==plan_value['definition_fingerprint']
         and cap['source']['identity']['observed_user_id']==capture['source']['identity'].get('observed_user_id')
         and len(cap.get('compilations',[]))==1, 'wrong_compilation_context')
    row=cap['compilations'][0]
    sql=F.read_file(path.parent/row['sql_file']['path'])
    need(F.raw_sha(sql)==row['sql_file']['sha256'], 'sql_bytes_changed')
    return row,sql


def target_request(case, mapping, target, defaults, query, source_filters):
    need(isinstance(target,dict) and set(target)=={'instance_url','model_id','branch_id','topic','table'} and
         all(C.text(target[k]) for k in ('model_id','topic','table')) and
         (target['branch_id'] is None or C.text(target['branch_id'])), 'explicit_destination_required')
    origin=urlsplit(target['instance_url'])
    need(origin.scheme=='https' and origin.hostname and not origin.username and not origin.password and
         not origin.path and not origin.query and not origin.fragment and origin.port in (None,443),
         'exact_https_target_origin_required')
    require_fields=query.get('fields')
    fm=mapping.get('fields')
    projection = M.projected_fields(require_fields,fm,case.get('map_kind') if case else M.map_kind(query,{}))
    if any(isinstance(v,dict) for v in fm.values()):
        need(not query.get('pivots') and query.get('dynamic_fields') in (None,'',[],'[]'),
             'map_location_calculations_require_review')
    need(isinstance(defaults,dict) and set(defaults)=={'target','filters','profile','filter_contract'} and
         defaults['target']==target and defaults['profile']==PROFILE,'topic_default_destination_changed')
    mapped=mapping.get('filter_map')
    need(isinstance(mapped,dict) and set(mapped)==set(source_filters), 'all_source_filters_require_mapping')
    typed=[]
    for key,raw in source_filters.items():
        row=mapped[key]
        need(isinstance(row,dict) and set(row)=={'source_value','target_filter'} and row['source_value']==raw and
             isinstance(row['target_filter'],dict),'source_filter_value_changed')
        target_filter = row['target_filter']
        M.verify_source_filter(raw, target_filter)
        typed.append(target_filter)
    # Only generate the successfully understood semantic subset. Freeform source SQL, custom
    # filter expressions and unqualified calculations stay in the dashboard-builder handoff.
    for key in ('filter_expression','filter_config','fill_fields','subtotals','row_total','total','column_limit'):
        if query.get(key) not in (None, '', [], {}, False, '[]'):
            need(False,'source_shape_requires_separate_reconciliation:'+key)
    extra = {}
    if query.get('limit') is not None:
        limit = str(query['limit'])
        need(limit.isdecimal() and 0 < int(limit) <= 100000, 'explicit_supported_source_limit_required')
        extra['limit'] = int(limit)
    sorts = []
    for sort in query.get('sorts') or []:
        parts=sort.split() if isinstance(sort,str) else []
        need(len(parts) in (1,2) and parts[0] in fm and isinstance(fm[parts[0]],str)
             and (len(parts)==1 or parts[1] in ('asc','desc')),
             'source_sort_requires_reviewed_equivalent')
        sorts.append({'column_name':fm[parts[0]], 'sort_descending':len(parts)==2 and parts[1]=='desc'})
    if sorts:
        extra['sorts']=sorts
    if query.get('pivots'):
        need(M.ids(query['pivots']) and set(query['pivots']) <= fm.keys(), 'source_pivots_require_target_binding')
        extra['pivots']=[fm[field] for field in query['pivots']]
    calculations=M.pivot_calculation_objects(query,fm)
    if calculations:
        extra['calculations']=calculations
        need('Omni.OMNI_PIVOT_OFFSET/3' in defaults['filter_contract']['supported'],
             'target_three_operand_pivot_calculation_unqualified')
    need(set(mapping)<= {'fields','filter_map'}, 'reviewed_unsupported_query_options')
    filters=M.filters([*defaults['filters'],*typed],PROFILE)
    contract=defaults['filter_contract']
    need(isinstance(contract,dict) and set(contract)=={'version','reference','supported'} and C.text(contract['version'])
         and C.text(contract['reference']) and M.ids(contract['supported']), 'target_filter_capabilities_required')
    pending=list(filters.values())
    while pending:
        obj=pending.pop()
        signature='/'.join([obj['type'],obj.get('kind',obj.get('conjunction',''))]).rstrip('/')
        need(signature in contract['supported'],'unsupported_target_filter_shape:'+signature)
        pending.extend(obj.get('filters',[]))
    q={**extra, 'modelId':target['model_id'], 'table':target['table'],'join_paths_from_topic_name':target['topic'],
       'fields':projection+[calc['calc_name'] for calc in calculations], 'filters':filters}
    request={'query':q,'resultType':'csv','formatResults':False}
    if target['branch_id'] is not None:
        request['branchId']=target['branch_id']
    return request


def eligible(preflight, capture, capture_sha256, target=None):
    need(preflight.get('schema')=='migration-preflight.v1' and preflight.get('parity_ready') is True and
         isinstance(preflight.get('access_scopes'),list) and preflight.get('findings')==[] and
         preflight.get('write_authorized') is False, 'matched_effective_access_preflight_required')
    if preflight['access_scopes']:
        need(preflight.get('access_model')=='mapped', 'mapped_scope_profile_required')
    else:
        need(preflight.get('access_model')=='confirmed_unrestricted' and all(
            C.text(preflight.get('principals',{}).get(side,{}).get('unrestricted_evidence_ref'))
            for side in ('source','target')), 'independent_unrestricted_observations_required')
    evidence=preflight.get('source_evidence',{})
    allowed=evidence.get('artifact_sha256s')
    need(evidence.get('mode') in ('read_only_clone','retained_capture') and isinstance(allowed,list)
         and isinstance(capture_sha256,str) and re.fullmatch('[0-9a-f]{64}',capture_sha256)
         and capture_sha256 in allowed, 'preflight_does_not_cover_original_capture')
    # The same person can use different workspaces or several models on one workspace.
    need(C.text(evidence.get('source_origin')) and evidence['source_origin']==capture['request']['source_instance'],
         'source_origin_differs_from_preflight')
    if target is not None:
        need(C.text(evidence.get('target_origin')) and evidence['target_origin']==target['instance_url'] and
             C.text(evidence.get('target_model_id')) and evidence['target_model_id']==target['model_id'],
             'target_origin_or_model_differs_from_preflight')
    if evidence['mode']=='read_only_clone':
        clone=preflight.get('source_clone',{})
        need(clone.get('status')=='push_urls_disabled' and evidence.get('revision')==clone.get('revision')
             and C.text(clone.get('revision')), 'preflight_clone_not_observed')
        revision=capture['request'].get('source_revision')
        if revision:
            need(revision==clone['revision'],'source_revision_differs_from_preflight_clone')
    need(capture['request']['principal_ref']==preflight['principals']['source']['principal_ref'] and
         C.opaque(capture['source']['identity'].get('observed_user_id')), 'source_principal_evidence_differs')
    for row in preflight['access_scopes']:
        need(type(row.get('source_count')) is int and type(row.get('target_count')) is int and
             row['source_count']==row['target_count'] and row['source_count']>0 and
             row.get('source_members_sha256')==row.get('target_members_sha256') and
             re.fullmatch('[0-9a-f]{64}', row.get('source_members_sha256','')) and
             all(re.fullmatch('[0-9a-f]{64}', row.get(k,'')) for k in ('source_predicate_sha256','target_predicate_sha256')),
             'visible_set_or_guard_unproven')
    need(all(C.text(preflight.get('principals',{}).get(side,{}).get('principal_ref')) for side in ('source','target')),
         'principal_reference_required')


def pivot_csv_request(compilation):
    original = compilation['request']
    path = original['path'].split('?',1)[0]
    need(path.endswith('/run/sql'), 'sql_compilation_route_required')
    path = path[:-3]+'csv?force_production=true&rebuild_pdts=false&apply_formatting=false&apply_vis=false&server_table_calcs=true'
    return {'method':original['method'],'path':path,'body':original['body']}


def linked_context(case, compilation, target_body, spec, evidence_mode):
    return {'binding_id':case['binding_id'], 'element_id':case['element_id'],'source_query_id':case['source_query_id'],
            'merge_component':case['merge_component'],'state_sha256':compilation['state_sha256'],
            'pivot_csv_request_sha256':F.sha(pivot_csv_request(compilation)) if target_body['query'].get('pivots') else None,
            'source_instance':compilation['context']['source_instance'],'source_user_id':compilation['context']['observed_user_id'],
            'compiled_sql_sha256':compilation['sql_file']['sha256'],'source_query_sha256':case['source_query_sha256'],
            'target_request_sha256':F.sha(target_body),'preflight_sha256':spec['preflight']['sha256'],
            'topic_defaults_sha256':spec['topic_defaults']['sha256'],'target':spec['target'],'evidence_mode':evidence_mode}


def health(error):
    need(isinstance(error,dict) and type(error.get('status')) is int and C.text(error.get('operation')), 'source_error_required')
    status=error['status']
    if status in (401,403):
        return 'source_access_denied'
    if error.get('operation') in ('compile','explore') and status in (400,404,422) and error.get('confirmed_definition_error') in (
            'missing_source_field','invalid_source_sql','removed_explore'):
        return 'source_broken'
    return 'unavailable_or_not_visible' if status==404 else 'source_error_unclassified'


def freshness(health_info):
    need(isinstance(health_info,dict) and isinstance(health_info.get('base_tables'),list) and health_info['base_tables']
         and type(health_info.get('max_lag_days')) is int and health_info['max_lag_days']>=0,'table_watermarks_required')
    today=M.day(health_info['as_of'])
    rows=[]
    for t in health_info['base_tables']:
        latest=M.day(t['latest'])
        need(latest<=today and all(C.text(t.get(k)) for k in ('table','owner','capture_ref')),'invalid_table_watermark')
        rows.append({'table':t['table'],'latest':latest.isoformat(),'owner':t['owner'],'age_days':(today-latest).days,
                     'stale':(today-latest).days>health_info['max_lag_days']})
    need(len({r['table'] for r in rows})==len(rows),'duplicate_base_table')
    return rows


def run_bound(root, spec, binding_id, host, directory):
    """Entry for an already-qualified host. An operator file cannot supply the host or create grants.

    authorize(binding) must check exact scopes, operation and effective read-only DB users;
    request(side, method, path, body) is bound to the authorized origins and credentials.
    observe(side, binding, response) returns runtime state evidence independent of the author.
    """
    _, capture = capture_pin(root, spec['capture'])
    baseline=plan(capture,spec['scope'])
    cases=[r for r in baseline['cases'] if r['binding_id']==binding_id]
    need(len(cases)==1 and cases[0]['compile_request'] is not None,'unresolved_live_source_binding')
    case=cases[0]
    need(case['element_id'] not in rebuilt_ids(spec,baseline['cases']), 'use_merged_result_comparison')
    item=spec['cases'][binding_id]
    row, sql=compile_receipt(root,item['compilation'],case,baseline,capture)
    preflight=F.decode(pinned(root,spec['preflight'])[1]); eligible(preflight,capture,spec['capture']['sha256'],spec['target'])
    defaults=F.decode(pinned(root,spec['topic_defaults'])[1])
    query=indexed_capture(capture)[1][('query',case['source_query_id'])]
    effective={**(query.get('filters') or {}),**row['filter_overrides']}
    body=target_request(case,item['mapping'],spec['target'],defaults,query,effective)
    context=linked_context(case,row,body,spec,capture['evidence_mode'])
    auth={**context,'source_instance':capture['request']['source_instance'],'source_model':query['model'],
          'source_user_id':row['context']['observed_user_id'],'principals':preflight['principals'],
          'lookersql_runner':True, 'read_only_database_session_required':True,
          'operations':['create_scoped_sql_runner_query','run_scoped_sql_csv','run_structured_topic_csv']}
    if body['query'].get('pivots'):
        auth['operations'].append('run_exact_source_pivot_csv')
    need(host.authorize(auth) is True,'privileged_host_scope_not_granted')
    out=F.private_directory(directory)
    F.write_once(out,'execution-intent.json',F.encoded(auth))
    # Reserve globally in the approved host as well, so changing output folders cannot resubmit
    # a previously interrupted POST. Explicit reconciliation is the host's responsibility.
    need(host.reserve(F.sha(auth),auth) is True, 'previous_invocation_requires_reconciliation')
    sql_create=host.request('source','POST',C.API+'/sql_queries',{'model_name':query['model'],'sql':sql.decode('utf-8')})
    def fail(side, operation, status, raw):
        failure={'binding_id':case['binding_id'],'dashboard_id':baseline['dashboard_id'],'element_id':case['element_id'],'source_query_id':case['source_query_id'],
                 'merge_component':case['merge_component'],'capture_sha256':spec['capture']['sha256'],
                 'observation_reference':'runtime-'+F.sha(auth),'operation':operation,'status':status,'side':side,
                 'response_sha256':F.raw_sha(raw)}
        F.write_once(out,side+'-failure.json',F.encoded(failure))
        raise ValueError('looker.parity.'+side+'_operation_failed')
    if sql_create[0]!=200:
        fail('source','create_sql_runner_query',*sql_create)
    slug=F.decode(sql_create[1]).get('slug')
    need(C.opaque(slug),'sql_runner_identity_invalid')
    observations={}
    for side,path,request in [('source',C.API+'/sql_queries/'+C.segment(slug)+'/run/csv',None),
                              ('target','/api/v1/query/run',body)]:
        status,raw=host.request(side,'POST',path,request)
        if status!=200:
            fail(side,'run_scoped_query',status,raw)
        need(type(raw) is bytes and 0 < len(raw) <= F.MAX_JSON, side+'_execution_failed')
        sql_runner_file=None
        if side=='source' and auth['pivot_csv_request_sha256'] is not None:
            sql_runner_file=F.write_once(out,'source-sql-runner.csv',raw)
            native=pivot_csv_request(row)
            status,raw=host.request('source',native['method'],native['path'],native['body'])
            if status!=200:
                fail('source','run_exact_source_pivot_csv',status,raw)
            need(type(raw) is bytes and 0<len(raw)<=F.MAX_JSON,'source_pivot_csv_size')
        file=F.write_once(out,side+'.csv',raw)
        runtime=host.observe(side,auth,file)
        observations[side]={'file':{'path':file['path'],'sha256':file['sha256']},'runtime':runtime}
        if sql_runner_file is not None:
            observations[side]['sql_runner_file']={k:sql_runner_file[k] for k in ('path','sha256')}
    evidence={'schema_version':'looker-parity-observation.v1','binding':context,'observations':observations}
    F.write_once(out,'observation.json',F.encoded(evidence))
    return evidence


def cutoff_tie(source, target, columns, proof):
    """A top-N difference is explained only by matching full cohorts at the observed boundary."""
    need(isinstance(proof,dict) and set(proof)=={'key','descending','limit','source','target','reference'}
         and C.text(proof['reference']) and type(proof['descending']) is bool and
         type(proof['limit']) is int and proof['limit']>0,'invalid_cutoff_proof')
    order=proof['key']
    col=next((c for c in columns if c['source']==order),None)
    need(col is not None and col['type']=='number' and not R.number(col.get('absolute_tolerance',0)), 'exact_sort_key_required')
    n=proof['limit']
    if len(source)!=n or len(target)!=n:
        return False
    # The caller supplied the independently captured complete boundary cohorts; raw rows, not just a count.
    a,b=proof['source'],proof['target']
    need(all(isinstance(v,list) and v and len(v)<=10000 and all(isinstance(r,dict) for r in v) for v in (a,b)),
         'complete_cutoff_cohorts_required')
    av, bv=[R.number(r[order]) for r in source], [R.number(r[col['target']]) for r in target]
    cut=min(av) if proof['descending'] else max(av)
    if (min(bv) if proof['descending'] else max(bv))!=cut or \
            any(R.number(r[order])!=cut for r in a) or any(R.number(r[col['target']])!=cut for r in b):
        return False
    def equals(x,y):
        num=R.compare_rows(x,y,columns)
        return not num['missing_rows'] and not num['extra_rows']
    x=[r for r in source if R.number(r[order])!=cut]
    y=[r for r in target if R.number(r[col['target']])!=cut]
    if not equals(x,y) or not equals(a,b) or len(a)<=n-len(x):
        return False
    for chosen, cohort, side in ((source,a,'source'),(target,b,'target')):
        field=col[side]
        chosen=[row for row in chosen if R.number(row[field])==cut]
        single=[{**c,'source':c[side],'target':c[side],'absolute_tolerance':0} for c in columns]
        if R.compare_rows(chosen,cohort,single)['missing_rows']:
            return False
    return True


def runtime_issues(runtime, preflight, context, side):
    required={'principal_ref','scope_sha256','filters_observed','watermark','timezone','complete','at_limit','observation_reference'}
    if not isinstance(runtime,dict) or not required <= set(runtime) or not C.text(runtime['observation_reference']):
        return [side+'_runtime_evidence_missing']
    gaps=[]
    if runtime['principal_ref']!=preflight['principals'][side]['principal_ref'] or runtime['scope_sha256']!=F.sha(preflight['access_scopes']):
        gaps.append(side+'_effective_access_differs')
    if side=='target' and any(k not in runtime or runtime[k]!=context['target'][k] for k in ('instance_url','model_id','branch_id')):
        gaps.append('target_destination_unverified')
    if side=='source' and (runtime.get('instance_url')!=context['source_instance'] or
                          runtime.get('observed_user_id')!=context['source_user_id']):
        gaps.append('source_destination_or_identity_unverified')
    expected=context['target_request_sha256'] if side=='target' else context['compiled_sql_sha256']
    if side=='source' and context.get('pivot_csv_request_sha256') and runtime.get('pivot_csv_request_sha256')!=context['pivot_csv_request_sha256']:
        gaps.append('source_pivot_query_unobserved')
    if runtime.get('request_sha256')!=expected or runtime['filters_observed'] is not True:
        gaps.append(side+'_effective_query_unobserved')
    if runtime['complete'] is not True or runtime['at_limit'] is not False:
        gaps.append(side+'_population_limited')
    if not C.text(runtime['watermark']) or not C.text(runtime['timezone']):
        gaps.append(side+'_watermark_or_timezone_unknown')
    return gaps


def compare_case(root, spec, case, baseline, capture, preflight, defaults):
    record={k:case[k] for k in ('binding_id','element_id','source_query_id','merge_component')}
    def finish(status, cause, **kwargs):
        return {**record,'status':status,'cause':cause,**kwargs}
    item=spec['cases'].get(case['binding_id'])
    if not item:
        return finish('inconclusive','missing_scoped_case')
    if 'source_failure' in item:
        _,raw=pinned(root,item['source_failure'])
        failure=F.decode(raw)
        need(failure.get('binding_id')==case['binding_id'] and failure.get('merge_component')==case['merge_component'] and
             failure.get('element_id')==case['element_id'] and failure.get('source_query_id')==case['source_query_id']
             and failure.get('side','source')=='source' and failure.get('capture_sha256')==spec['capture']['sha256'] and C.text(failure.get('observation_reference')), 'unbound_failure')
        cause=health(failure)
        if cause=='source_broken' and not (C.text(failure.get('independent_definition_check')) and failure.get('authorized_visibility') is True):
            cause='definition_failure_unverified'
        return finish('source_broken' if cause=='source_broken' else 'inconclusive',cause,
                      substitute={'candidate':item.get('substitute_reference'),'status':'requires_source_and_user_verification'})
    if case['reason']:
        return finish('inconclusive',case['reason'])
    row,_=compile_receipt(root,item['compilation'],case,baseline,capture)
    q=indexed_capture(capture)[1][('query',case['source_query_id'])]
    effective={**(q.get('filters') or {}),**row['filter_overrides']}
    body=target_request(case,item['mapping'],spec['target'],defaults,q,effective)
    # Each canonical result dimension or measure must account for a selected query field.
    # Independent result profiles can rename a header or expand it into pivot coordinates.
    expected = dict(item['mapping']['fields'])
    for calc in body['query'].get('calculations', []):
        expected[calc['calc_name']] = calc['calc_name']
    pairs = {(name,field) for name,target in expected.items() for field in
             (M.coordinate_pair(target) if isinstance(target,dict) else [target])}
    columns = item['columns']
    need(isinstance(columns,list) and len(columns)==len(pairs) and
         all(isinstance(c,dict) and isinstance(c.get('source_field'),str) and isinstance(c.get('target_field'),str)
             and (not isinstance(expected.get(c['source_field']),dict) or c.get('type')=='number') for c in columns)
         and {(c['source_field'],c['target_field']) for c in columns}==pairs,
         'incomplete_projected_field_crosswalk')
    ctx=linked_context(case,row,body,spec,capture['evidence_mode'])
    file,raw=pinned(root,item['observation'])
    obs=F.decode(raw)
    need(obs.get('schema_version')=='looker-parity-observation.v1' and obs.get('binding')==ctx,'observation_binding_changed')
    parsed={}; times={}; gaps=[]
    result_context={'binding':ctx,'observation_sha256':item['observation']['sha256']}
    for side in ('source','target'):
        sample=obs['observations'][side]
        if side=='source' and ctx.get('pivot_csv_request_sha256'):
            need(item['profiles'][side].get('format')=='csv' and
                 any('pivot' in c for c in item['profiles'][side].get('columns',[])), 'explicit_pivot_csv_profile_required')
            _,sql_rows=pinned(file.parent,sample['sql_runner_file'])
            result_context['sql_runner_rows_sha256']=F.raw_sha(sql_rows)
        _,raw=pinned(file.parent,sample['file'])
        result_context[side+'_sha256']=F.raw_sha(raw)
        stats={}
        parsed[side]=R.rows(raw,item['profiles'][side],F.decode,stats)
        times[side]=sample.get('runtime')
        gaps.extend(runtime_issues(times[side],preflight,ctx,side))
        observed=times[side] or {}
        if type(observed.get('raw_row_count')) is not int or observed['raw_row_count']!=stats['raw_rows']:
            gaps.append(side+'_observed_row_count_differs')
        if not C.text(observed.get('completeness_reference')):
            gaps.append(side+'_completeness_evidence_required')
        limits=[]
        if q.get('limit') is not None:
            limits.append(int(q['limit']))
        actual_limit=observed.get('effective_row_limit')
        if 'effective_row_limit' not in observed or not (actual_limit is None or type(actual_limit) is int and actual_limit>0):
            gaps.append(side+'_effective_row_limit_unobserved')
        elif actual_limit is not None:
            limits.append(actual_limit)
        if limits and stats['raw_rows']>=min(limits) and observed.get('at_limit') is not True:
            gaps.append(side+'_limit_at_boundary_requires_verification')
    times={s:(v or {}) for s,v in times.items()}
    if any(times['source'].get(k)!=times['target'].get(k) for k in ('timezone','watermark')):
        gaps.append('incompatible_timezone_or_watermark')
    arithmetic=R.compare_rows(parsed['source'],parsed['target'],item['columns'],diagnose=True)
    watermarks=F.decode(pinned(root,item['freshness'])[1])
    health_rows=freshness(watermarks)
    need(watermarks.get('source_query_sha256')==case['source_query_sha256'] and watermarks.get('base_table_inventory_complete') is True,
         'incomplete_base_table_lineage')
    stale=[t for t in health_rows if t['stale']]
    result_context.update(arithmetic=arithmetic,base_tables=health_rows)
    for mapping in item['mapping']['filter_map'].values():
        target_filter=mapping['target_filter']
        if target_filter.get('op')=='relative_interval':
            required = {k:target_filter[k] for k in ('start','end','timezone','anchor_reference')}
            if any(times[s].get('relative_window')!=required for s in ('source','target')):
                gaps.append('relative_interval_not_observed_on_both_sides')
    if stale:
        suggestion=(min(M.day(t['latest']) for t in health_rows)+timedelta(days=1)).isoformat()
        window=watermarks.get('aligned_window',{})
        if not (window.get('end')==suggestion and window.get('start') and M.day(window['start'])<M.day(suggestion)
                and all(times[s].get('window')==window for s in ('source','target')) and
                any(r.get('start')==window['start'] and r.get('end')==suggestion for r in
                    [*defaults['filters'], *(m['target_filter'] for m in item['mapping']['filter_map'].values())])):
            gaps.append('stale_base_tables_rerun_both_in_last_loaded_window')
        result_context['suggested_end_exclusive']=suggestion
    different=bool(arithmetic['missing_rows'] or arithmetic['extra_rows'])
    if any(times[s].get('at_limit') is True for s in times):
        result_context['next_action']='Retain the source case; narrow both queries identically and record a new state with its own receipts.'
        if 'cutoff' in item and different and set(gaps)<={'source_population_limited','target_population_limited'}:
            proof=F.decode(pinned(root,item['cutoff'])[1])
            need(proof.get('binding')==ctx and proof.get('observations_complete') is True,'cutoff_evidence_unbound')
            ss=q.get('sorts') or []
            ts=body['query'].get('sorts') or []
            p=proof['cohorts']
            sort_column=next((c for c in columns if c['source']==p['key']),{})
            field=sort_column.get('source_field',''); target_field=sort_column.get('target_field')
            desc=p['descending']
            expected_sorts = ([field+' desc'],) if desc else ([field],[field+' asc'])
            if (str(q.get('limit'))==str(p['limit']) and ss in expected_sorts and
                    ts==[{'column_name':target_field,'sort_descending':desc}] and
                    cutoff_tie(parsed['source'],parsed['target'],item['columns'],p)):
                return finish('order_tie','observed_complete_cutoff_cohort',**result_context)
    if gaps:
        return finish('inconclusive',sorted(set(gaps)),**result_context)
    if not parsed['source'] and not parsed['target']:
        return finish('inconclusive','empty_population_requires_positive_case',**result_context)
    return finish('mismatch' if different else 'matched', arithmetic['diagnostics']['summary'] if different else
                  'equal_row_multisets_within_declared_tolerance',**result_context)


def rebuilt_ids(spec, cases):
    explicit = spec.get('rebuilt_merges', {})
    need(isinstance(explicit,dict), 'invalid_rebuilt_merge_index')
    available = {c['element_id'] for c in cases if c['merge_component']}
    result = set(explicit)
    for case in cases:
        item = spec['cases'].get(case['binding_id'], {})
        mapping = item.get('mapping') if isinstance(item,dict) else None
        merge = mapping.get('merge') if isinstance(mapping,dict) else None
        if isinstance(merge,dict):
            # A legacy marker selects the route. It never proves combined parity.
            marker = merge.get('rebuilt_on')
            marked = marker is not None and marker is not False
            if marked:
                need(marker is True or C.text(marker) or
                     (M.ids(marker) and marker and all(C.text(key) for key in marker)),
                     'invalid_rebuilt_merge_marker')
                need(merge.get('rebuilt') is not False, 'conflicting_rebuilt_merge_marker')
            if merge.get('rebuilt') is True or marked:
                result.add(case['element_id'])
    need(result <= available, 'rebuilt_without_source_merge_lineage')
    return result


def compare_rebuilt(root, spec, baseline, capture, preflight, eid):
    """Compare the combined Looker result with the one saved replacement query."""
    components = [c for c in baseline['cases'] if c['element_id'] == eid]
    lineages = [{'merge_component':c['merge_component'],'source_query_sha256':c['source_query_sha256'],
                 'binding_id':c['binding_id']} for c in components]
    pin = spec.get('rebuilt_merges',{}).get(eid)
    need(pin and all(c['source_query_sha256'] for c in components), 'merged_capture_missing')
    item = F.decode(pinned(root,pin)[1])
    need(item.get('schema_version') == 'rebuilt-merge-comparison.v1' and item.get('element_id') == eid and
         item.get('components') == lineages and item.get('capture_sha256') == spec['capture']['sha256'] and
         item.get('preflight_sha256') == spec['preflight']['sha256'] and item.get('model_target') == spec['target']
         and item.get('state_sha256') == baseline['state_sha256'], 'merged_lineage_or_scope_mismatch')
    target_readback = F.decode(pinned(root,item['readback'])[1])
    target = target_readback['target']
    need(target.get('origin') == spec['target']['instance_url'] and C.text(target.get('revision'))
         and C.text(target.get('document_id')) and C.text(target.get('folder_id')) and
         re.fullmatch('[a-f0-9]{64}',target_readback.get('candidate_sha256','')) and
         target_readback.get('phase') in ('candidate','published'), 'merged_document_revision_required')
    key = item['query_key']
    query = target_readback['state']['queryPresentations']['data'][key]['query']
    need(isinstance(query,dict) and query, 'merged_saved_query_required')
    merge_id = components[0]['merge_component']['merge_id']
    source_request = F.sha({'merge':indexed_capture(capture)[1]['merge_query',merge_id],
                            'state':capture['request']['state']})
    ctx = {'source_instance':capture['request']['source_instance'],
           'source_user_id':capture['source']['identity']['observed_user_id'],
           'compiled_sql_sha256':source_request,'target_request_sha256':F.sha(query),'target':spec['target']}
    sides, runtimes = {}, {}
    for side in ('source','target'):
        observation = F.decode(pinned(root,item[side])[1])
        need(observation.get('element_id') == eid and observation.get('method') ==
             ('source_merged_result' if side=='source' else 'run_saved_query') and
             observation.get('preflight_sha256') == spec['preflight']['sha256'] and
             observation.get('state_sha256') == baseline['state_sha256'], 'merged_observation_unbound')
        if side == 'target':
            need(observation.get('readback_sha256') == item['readback']['sha256'] and
                 observation.get('query_key') == key, 'merged_target_readback_unbound')
        runtime = observation['runtime']
        need(not runtime_issues(runtime,preflight,ctx,side), 'merged_runtime_or_access_unverified')
        rows = R.rows(pinned(root,observation['rows'])[1],observation['profile'],F.decode)
        need(rows and runtime.get('raw_row_count') == len(rows), 'merged_population_unverified')
        need(M.ids(runtime.get('grain')) and runtime['grain'] and type(runtime.get('unmatched_rows')) is int and
             0 <= runtime['unmatched_rows'] <= len(rows) and isinstance(runtime.get('totals'),dict),
             'merged_grain_unmatched_or_totals_missing')
        sides[side], runtimes[side] = rows,runtime
    arithmetic = R.compare_rows(sides['source'],sides['target'],item['columns'],diagnose=True)
    for side in ('source','target'):
        names = {c['target']:c[side] for c in item['columns']}
        grain = runtimes[side]['grain']
        need(set(grain) <= set(names),'merged_grain_fields_missing')
        keys = [tuple(row[names[k]] for k in grain) for row in sides[side]]
        need(len(set(keys)) == len(keys), 'merged_result_grain_not_unique')
    same = all(runtimes['source'][k]==runtimes['target'][k] for k in
               ('timezone','watermark','grain','unmatched_rows','totals'))
    return {'element_id':eid,'route':'merged_result','query_key':key,'query_sha256':hashlib.sha256(json.dumps(query,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest(),
            'readback_sha256':item['readback']['sha256'],'candidate_sha256':target_readback['candidate_sha256'],
            'document_target':target,'phase':target_readback['phase'],'component_count':len(components),
            'evidence_sha256':pin['sha256'],'arithmetic':arithmetic,'status':'matched' if
            same and not arithmetic['missing_rows'] and not arithmetic['extra_rows'] else 'mismatch'}


def compare(spec_path):
    spec=F.decode(F.read_file(spec_path))
    root=Path(spec_path).absolute().parent
    need(spec.get('schema_version')=='looker-parity-spec.v1' and isinstance(spec.get('cases'),dict),'spec_required')
    _,cap=capture_pin(root,spec['capture'])
    p=plan(cap,spec['scope'])
    known={r['binding_id'] for r in p['cases']}
    need(set(spec['cases'])<=known,'unknown_binding_in_spec')
    preflight=F.decode(pinned(root,spec['preflight'])[1]); eligible(preflight,cap,spec['capture']['sha256'],spec['target'])
    defaults=F.decode(pinned(root,spec['topic_defaults'])[1])
    rebuilt = rebuilt_ids(spec,p['cases'])
    merged_results = []
    for eid in sorted(rebuilt):
        try:
            merged_results.append(compare_rebuilt(root,spec,p,cap,preflight,eid))
        except (ValueError,KeyError,TypeError,IndexError,OverflowError,csv.Error,OSError):
            merged_results.append({'element_id':eid,'route':'merged_result','status':'inconclusive',
                                   'cause':'missing_or_invalid_merged_evidence'})
    result=[]
    for case in p['cases']:
        if case['element_id'] in rebuilt:
            continue
        try:
            result.append(compare_case(root,spec,case,p,cap,preflight,defaults))
        except (ValueError,KeyError,TypeError,IndexError,OverflowError,csv.Error,OSError) as exc:
            result.append({**{k:case[k] for k in ('binding_id','element_id','source_query_id','merge_component')},
                           'status':'inconclusive','cause':str(exc) if isinstance(exc,ValueError) and
                           str(exc).startswith(('looker.parity.','compile_','source_')) else 'invalid_or_incomplete_evidence'})
    missing=[a['element_id'] for a in p['assets'] if a['gaps']]
    merged=[a['element_id'] for a in p['assets'] if any(i['kind']=='merge_reconciliation' for i in a['builder_handoff'])]
    # Recommend substitutes only as independently checked candidates, never as a replacement for the selected asset.
    matched = {r['binding_id']:r for r in result if r['status']=='matched'}
    for r in result:
        if r['status']=='source_broken':
            candidate=spec['cases'][r['binding_id']].get('substitute_binding_id')
            r['substitute']={'binding_id':candidate, 'status':'working_candidate_requires_owner_semantic_review'
                             if candidate in matched else 'no_verified_working_substitute'}
    merged = sorted(set(merged) - {r['element_id'] for r in merged_results if r['status']=='matched'})
    checks = [*result,*merged_results]
    status='matched' if cap['status']=='complete' and checks and all(r['status']=='matched' for r in checks) and not missing and not merged else 'incomplete'
    return {'schema_version':'looker-parity-receipt.v1','dashboard_id':p['dashboard_id'],'scope':p['scope'],'target':spec['target'],
            'definition_fingerprint':p['definition_fingerprint'],'capture_sha256':spec['capture']['sha256'],
            'preflight_sha256':spec['preflight']['sha256'],'topic_defaults_sha256':spec['topic_defaults']['sha256'],
            'evidence_mode':cap['evidence_mode'],'status':status,'cases':result,'unresolved_tiles':missing,
            'merged_result_reconciliation_required':merged, 'merged_results':merged_results,
            'retirement_candidate':bool(result) and not rebuilt and not missing and all(r['status']=='source_broken' for r in result)
                and all(a['cases'] for a in p['assets']),
            'source_retirement_authorized':False,'native_acceptance':False,'publication_authorized':False}


def dashboard_fidelity(root, spec):
    _, cap = capture_pin(root, spec['capture'])
    return fidelity_from_capture(cap,spec,lambda pin:F.decode(pinned(root,pin)[1]))


def fidelity_from_capture(cap, spec, load_metadata):
    # Callers must pin the capture and all private metadata. Rendering reuses this exact transformation.
    p=plan(cap,spec['scope'])
    metadata=spec['metadata']
    expected={r['binding_id'] for r in p['cases']}
    need(isinstance(metadata,dict) and set(metadata)<=expected, 'unknown_visual_binding')
    registry = spec.get('custom_visualizations', {})
    need(isinstance(registry,dict), 'invalid_custom_visualization_registration_map')
    registrations = {}
    def registration(type_id):
        if type_id not in registry:
            return None
        if type_id not in registrations:
            pin = registry[type_id]
            value = load_metadata(pin)
            registrations[type_id] = V.plugin_registration(
                type_id,value,pin['sha256'],cap['request']['source_instance'])
        return registrations[type_id]
    result=[]
    dash, deps=indexed_capture(cap)
    elements={e['id']:e for e in dash['dashboard_elements']}
    for asset in p['assets']:
        element=elements[asset['element_id']]
        refs=C.references('dashboard',{'dashboard_elements':[element]})
        merges=[oid for kind,oid in refs if kind=='merge_query']
        merge=deps.get(('merge_query',merges[0])) if len(merges)==1 else None
        case_rows=[]
        components=[]
        for row in (r for r in p['cases'] if r['element_id']==asset['element_id']):
            q=deps.get(('query',row['source_query_id']))
            if q is None and not merges:
                q,_=P.tile_query(element,deps)
            meta_pin=metadata.get(row['binding_id'])
            meta=load_metadata(meta_pin) if meta_pin else None
            components.append((row['binding_id'],q,meta))
            if q is None or meta is None:
                case_rows.append({'binding_id':row['binding_id'],'gaps':['source_visual_metadata_missing']})
            else:
                source_vis=M.captured_visual(q,element,merge)
                record=({'gaps':[source_vis['source_visual_gap']]} if 'source_visual_gap' in source_vis else M.fidelity(source_vis,meta))
                case_rows.append({'binding_id':row['binding_id'],**record})
        images=spec.get('approved_image_urls',[])
        need(M.ids(images),'invalid_approved_image_urls')
        visual=V.presentation(dash,element,components,merge=merge,merged=bool(merges),
                              source_instance=cap['request']['source_instance'],approved_images=images,
                              listeners=P.listeners, registration=registration)
        result.append({'element_id':asset['element_id'],'placements':asset['layout'],'builder_handoff':asset['builder_handoff'],
                       'cases':case_rows,'gaps':asset['gaps'],'visual_parity':visual})
    return {'schema_version':'looker-dashboard-fidelity.v1','dashboard_id':p['dashboard_id'],
            'capture_sha256':spec['capture']['sha256'],'assets':result,'rendered_parity_verified':False}


def collect_watermarks(root, spec, binding_id, lineage_pin, host, directory, *, observed_today=None):
    """Capture per-table MAX-date observations through a separately qualified source read port."""
    _,cap=capture_pin(root,spec['capture'])
    p=plan(cap,spec['scope'])
    row=next((r for r in p['cases'] if r['binding_id']==binding_id),None)
    lineage=F.decode(pinned(root,lineage_pin)[1])
    need(row and isinstance(lineage,dict) and lineage.get('source_query_sha256')==row['source_query_sha256']
         and lineage.get('base_table_inventory_complete') is True, 'complete_scoped_lineage_required')
    tables=lineage.get('base_tables')
    need(isinstance(tables,list) and 0 < len(tables)<=128 and all(isinstance(t,dict) and
         set(t)=={'table','date_field','owner','lineage_reference'} and all(C.text(v) for v in t.values()) for t in tables)
         and len({t['table'] for t in tables})==len(tables), 'scoped_table_date_lineage_required')
    pre=F.decode(pinned(root,spec['preflight'])[1]); eligible(pre,cap,spec['capture']['sha256'],spec['target'])
    auth={'operation':'read_table_date_maxima','source_instance':cap['request']['source_instance'],
          'source_query_sha256':row['source_query_sha256'],'lineage_sha256':lineage_pin['sha256'],
          'source_user_id':cap['source']['identity']['observed_user_id'],'tables':tables}
    need(host.authorize(auth) is True, 'watermark_read_scope_not_granted')
    today=observed_today or datetime.now(timezone.utc).date()
    if 'as_of' in lineage:
        need(M.day(lineage['as_of'])==today,'live_watermark_as_of_differs_from_observation_date')
    report={k:lineage[k] for k in ('max_lag_days','source_query_sha256','base_table_inventory_complete')}
    report['as_of']=today.isoformat()
    report['base_tables']=[]
    for t in tables:
        obs=host.latest_date(t['table'],t['date_field'],auth)
        need(isinstance(obs,dict) and obs.get('table')==t['table'] and obs.get('date_field')==t['date_field']
             and C.text(obs.get('capture_ref')) and M.day(obs['latest']), 'watermark_observation_required')
        report['base_tables'].append({'table':t['table'],'owner':t['owner'],'latest':obs['latest'],'capture_ref':obs['capture_ref']})
    freshness(report)
    F.write_once(F.private_directory(directory),'freshness.json',F.encoded(report))
    return report


def narrow(cap, binding_id, control, values):
    """Replan a new state for a strict subset of an ordinary author-visible categorical control."""
    p=plan(cap)
    row=next((r for r in p['cases'] if r['binding_id']==binding_id),None)
    need(row and row['compile_request'], 'scoped_binding_required')
    dash,deps=indexed_capture(cap)
    element=next(e for e in dash['dashboard_elements'] if e['id']==row['element_id'])
    query=deps['query',row['source_query_id']]
    listen=P.listeners(element,query); defs=P.filter_defaults(dash)
    need(control in (listen or {}) and control in (defs or {}) and M.ids(values) and values, 'ordinary_source_control_required')
    literal=lambda v:isinstance(v,str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _./-]*',v)) and v.upper() not in ('NULL','EMPTY')
    need(all(literal(v) for v in values),'literal_subset_required')
    key=listen[control]
    req=cap['request']
    effective={**(query.get('filters') or {}),**row['compile_request']['compilations'][0]['filter_overrides']}
    old=effective.get(key)
    if old:
        parts=old.split(',')
        need(all(literal(v) for v in parts) and set(values)<set(parts),'strict_subset_required')
    new=copy.deepcopy(cap)
    new['request']['state']['filters'][control]=','.join(values)
    new['request']['state']['state_id']='narrow-'+F.sha([req['state'],control,values])[:20]
    result=plan(new,[row['element_id']])
    component=next(r for r in result['cases'] if r['merge_component']==row['merge_component'] and r['source_query_id']==row['source_query_id'])
    need(component['compile_request'], 'narrowed_scope_unresolved')
    return {'schema_version':'looker-narrowed-scope.v1','original_binding_id':binding_id,
            'original_state_sha256':p['state_sha256'],'control':control,'source_field':key,
            'exact_values':values,'target_filter_intent':{'type':'string','op':'in','value':values},
            'request':component['compile_request'],'narrowed_binding_id':component['binding_id'],
            'full_population_verified':False}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest='action',required=True)
    for action in ('plan','compare','filters','fidelity','narrow'):
        p=cmd.add_parser(action)
        p.add_argument('--directory',required=True,type=Path)
        if action=='plan':
            p.add_argument('--capture',required=True,type=Path)
            p.add_argument('--tile',action='append')
            p.add_argument('--preflight',type=Path,help='Qualify this capture against the shared preflight.')
        else:
            p.add_argument('--spec',required=True,type=Path)
    args=parser.parse_args(argv)
    if args.action=='plan':
        capture_sha=F.raw_sha(F.read_file(args.capture))
        capture=C.check_capture(args.capture)
        need(F.raw_sha(F.read_file(args.capture))==capture_sha,'capture_changed')
        preflight_sha=None
        if args.preflight:
            raw=F.read_file(args.preflight)
            eligible(F.decode(raw),capture,capture_sha)
            preflight_sha=F.raw_sha(raw)
        result={**plan(capture,args.tile),'capture_sha256':capture_sha,'preflight_sha256':preflight_sha}
    elif args.action=='filters':
        spec=F.decode(F.read_file(args.spec)); result=M.filters(spec['filters'],spec['profile'])
    elif args.action=='fidelity':
        result=dashboard_fidelity(args.spec.absolute().parent,F.decode(F.read_file(args.spec)))
    elif args.action=='narrow':
        spec=F.decode(F.read_file(args.spec))
        _,cap=capture_pin(args.spec.absolute().parent,spec['capture'])
        result=narrow(cap,spec['binding_id'],spec['control'],spec['values'])
    else:
        result=compare(args.spec)
    out=F.private_directory(args.directory)
    if args.action=='plan':
        for case in result['cases']:
            if case['compile_request']:
                F.write_once(out,case['binding_id']+'.json',F.encoded(case['compile_request']))
    path=args.action+'.json'
    F.write_once(out,path,F.encoded(result))
    print(json.dumps({'output':str(out/path),'status':result.get('status','prepared')}))


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError,OverflowError) as err:
        sys.exit(str(err) if isinstance(err,ValueError) and str(err).startswith('looker.parity.') else 'looker.parity.invalid_input')
