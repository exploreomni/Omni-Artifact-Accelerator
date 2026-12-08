"""Typed placement contracts for the existing local semantic-candidate exchange."""
from pathlib import PurePosixPath
import re
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit


def need(value, reason):
    if not value:
        raise ValueError('cowork.placement.' + reason)


def label(value):
    return isinstance(value,str) and bool(value.strip()) and value == value.strip() and value.isprintable()


def sha(value):
    return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{64}',value) is not None


def labels(values):
    return isinstance(values,list) and len(values)<=512 and all(label(x) for x in values) and len(values)==len(set(values))


def check_target(value):
    need(isinstance(value,dict) and set(value)=={'instance_url','model_id','branch_id'} and
         all(label(x) for x in value.values()),'named_branch_target_required')
    url=urlsplit(value['instance_url'])
    need(url.scheme=='https' and url.hostname and url.username is None and url.password is None and
         not url.path and not url.query and not url.fragment and url.port in (None,443),'exact_https_origin_required')


def typed(spec):
    return [r for r in spec['requirements'] if 'semantic_placement' in r]


def check_spec(spec):
    requirements=typed(spec)
    if not requirements:
        return
    need(spec['route']=='omni_semantic_reconstruction','semantic_route_required')
    baseline=None
    for r in requirements:
        p=r['semantic_placement']
        keys={'scope','kind','owner','target','baseline_revision','topics','native_candidates','access_cases','definition','grain'}
        need(isinstance(p,dict) and keys <= set(p) <= keys | {'exception_reason'} and p['scope'] in ('shared','topic')
             and p['kind'] in ('field','relationship') and label(p['owner']) and label(p['grain']) and
             label(p['baseline_revision']),'typed_requirement_required')
        if p['scope']=='topic':
            need(label(p.get('exception_reason')), 'topic_exception_reason_required')
        check_target(p['target'])
        context=(p['target'],p['baseline_revision'])
        need(baseline is None or baseline==context,'one_target_revision_per_exchange')
        baseline=context
        need(labels(p['topics']) and p['topics'] and (p['scope']=='shared' or len(p['topics'])==1)
             and labels(p['native_candidates']),'object_scope_required')
        ac=p['access_cases']
        need(isinstance(ac,list) and 0<len(ac)<=100 and all(isinstance(row,dict) and
             {'case_id','persona','expected'}<=set(row)<={'case_id','persona','expected','expected_rows','query_sha256'} and
             ('query_sha256' not in row or sha(row['query_sha256'])) and
             ('expected_rows' not in row or isinstance(row['expected_rows'],list))
             and label(row['case_id']) and label(row['persona']) and row['expected'] in ('allowed','denied') for row in ac)
             and len({row['case_id'] for row in ac})==len(ac),'access_cases_required')
        need(all('query_sha256' not in c or sha(c['query_sha256']) for c in r['expected_cases']), 'case_query_hash_invalid')
        definition=p['definition']
        if p['kind']=='field':
            need(isinstance(definition,dict) and {'field_id'}<=set(definition)<={'field_id','semantics'} and label(definition['field_id']) and
                 '.' in definition['field_id'],'qualified_field_required')
            if 'semantics' in definition:
                semantics=definition['semantics']
                need(isinstance(semantics,dict) and {'field','aggregate_type'}<=set(semantics)<={'field','aggregate_type','filters'}
                     and label(semantics['field']) and label(semantics['aggregate_type']) and
                     isinstance(semantics.get('filters',{}),dict) and len(json.dumps(semantics,allow_nan=False))<=8192,
                     'invalid_field_semantics')
        else:
            need(isinstance(definition,dict) and set(definition)=={'role','from_view','to_view','predicate','join_type','cardinality'}
                 and all(label(v) for v in definition.values()),'relationship_contract_required')


def groups(spec, ap):
    """Requirements keep separate cases; identical requested objects share one change for the owner."""
    result={}
    for r in typed(spec):
        p=r['semantic_placement']
        key=ap.digest(ap.canonical({k:p[k] for k in ('scope','kind','owner','target','baseline_revision','definition','grain')} |
                                  {'local_topics':p['topics'] if p['scope']=='topic' else []}))
        group=result.setdefault(key,{'change_sha256':key,'requirements':[],'topics':set(),'frontend_asset_ids':set()})
        group['requirements'].append(r['id'])
        group['topics'].update(p['topics'])
        group['frontend_asset_ids'].update(r['frontend_asset_ids'])
    return [{**group,'requirements':sorted(group['requirements']),'topics':sorted(group['topics']),
             'frontend_asset_ids':sorted(group['frontend_asset_ids'])} for _,group in sorted(result.items())]


def authored(path, scope, kind):
    if not label(path) or '\\' in path or ':' in path or PurePosixPath(path).is_absolute() or any(
            part in ('','.','..') for part in path.split('/')):
        return False
    name=PurePosixPath(path).name
    name=name.removesuffix('.yaml').removesuffix('.yml')
    return (name.endswith('.topic') if scope=='topic' else
            name.endswith('.view') if kind=='field' else name=='relationships')


def candidate(request,resolutions,catalog):
    requirements=typed(request['spec'])
    if not requirements:
        need(not any('semantic_placement' in row for row in resolutions['requirements']),'unexpected_placement_resolution')
        return
    rows={row['id']:row for row in resolutions['requirements']}
    typed_ids={r['id'] for r in requirements}
    need(not any('semantic_placement' in row and row['id'] not in typed_ids for row in rows.values()),'unexpected_placement_resolution')
    revisions=set()
    for req in requirements:
        row=rows[req['id']]
        if row['status']!='proposed':
            need('semantic_placement' not in row,'unresolved_cannot_return_definition')
            continue
        want=req['semantic_placement']
        answer=row.get('semantic_placement')
        need(isinstance(answer,dict) and set(answer)=={'action','target','scope','kind','owner','baseline_revision',
             'candidate_revision','candidate_model_sha256','authored_path','definition','definition_sha256','impact','validation_refs'},
             'typed_response_required')
        need(answer['action']!='change_proposed' or resolutions['backend_action']=='semantic_candidate',
             'change_requires_semantic_candidate')
        need(answer['action'] in ('reused','change_proposed') and all(answer[k]==want[k] for k in
             ('target','scope','kind','owner','definition','baseline_revision')),'wrong_scope_definition_or_target')
        need(label(answer['candidate_revision']) and answer['candidate_model_sha256']==catalog['pins']['model_candidate_sha256']
             and sha(answer['definition_sha256']) and authored(answer['authored_path'],want['scope'],want['kind']),
             'candidate_revision_authored_path_or_hash_invalid')
        revisions.add(answer['candidate_revision'])
        impact=answer['impact']
        need(isinstance(impact,dict) and set(impact)=={'topics','frontend_asset_ids','summary'} and label(impact['summary'])
             and labels(impact['topics']) and set(want['topics'])<=set(impact['topics']) and labels(impact['frontend_asset_ids'])
             and set(req['frontend_asset_ids'])<=set(impact['frontend_asset_ids']) and
             labels(answer['validation_refs']) and answer['validation_refs'],'impact_and_validation_evidence_required')
        need(set(want['topics']) <= {t['id'] for t in catalog['topics']},'candidate_topic_missing')
        if want['kind']=='field':
            visible={row['topic'] for row in catalog['dictionary'] if row.get('id')==want['definition']['field_id'] and
                     row.get('definition_sha256')==answer['definition_sha256'] and row.get('selected_for_query') is True}
            need(set(want['topics'])<=visible,'candidate_scoped_field_or_hash_missing')
    need(len(revisions)<=1,'candidate_revision_conflict')
    for group in request['semantic_placement_groups']:
        shared=[rows[key]['semantic_placement'] for key in group['requirements'] if rows[key]['status']=='proposed']
        need(len({(r['authored_path'],r['definition_sha256']) for r in shared})<=1, 'group_candidate_conflict')


def carry_record(request, requirement, ap):
    """Bind source meaning and its consumers across model revisions without duplicating evidence."""
    placement = requirement['semantic_placement']
    meaning = {k:v for k,v in requirement.items() if k not in ('id','semantic_placement')}
    meaning['semantic_placement'] = {k:v for k,v in placement.items() if k not in ('baseline_revision','native_candidates')}
    key = ap.digest(ap.canonical(meaning))
    # The selector supports cheap independent-consumer checks on an unrelated delta.
    selector = {'frontend_asset_ids': requirement['frontend_asset_ids'], 'semantic_placement': {
        'scope':placement['scope'],'kind':placement['kind'],'topics':placement['topics'],
        'definition':{k:v for k,v in placement['definition'].items() if k in ('field_id','from_view','to_view')}}}
    return key, {'exchange_id':request['request_id'],'request_sha256':request['sha256'],
                 'request_path':'requests/'+request['request_id']+'.json','requirement_id':requirement['id'],'selector':selector}


def dependencies(req, row):
    p=req['semantic_placement']
    if row.get('asset_id',row.get('consumer_id')) in req['frontend_asset_ids']:
        return True
    if p['scope']=='topic' and row.get('topic') not in p['topics']:
        return False
    if p['kind']=='field':
        return p['definition']['field_id'] in row.get('fields',[])
    # If a query can traverse the affected edge, an alternate consumer name cannot exempt it.
    views={s.split('.',1)[0] for s in row.get('fields',[]) if isinstance(s,str) and '.' in s}
    ends={p['definition']['from_view'],p['definition']['to_view']}
    if row.get('topic') in p['topics']:
        # A metric on the destination or a selected consumer can depend on this join.
        return p['definition']['to_view'] in views or ends <= views
    return ends <= views


def pending(request, resolutions):
    by_id = {row['id']: row for row in resolutions['requirements']}
    return report(request, {req['id']: ('native_observations_required' if by_id[req['id']]['status'] == 'proposed'
                                       else by_id[req['id']]['status']) for req in typed(request['spec'])})


def report(request, statuses):
    assets = {}
    for req in typed(request['spec']):
        if req['id'] in statuses:
            for asset in req['frontend_asset_ids']:
                assets.setdefault(asset, []).append(req['id'])
    return {'status': 'placement_evidence_checked', 'ready_requirements': sorted(k for k,v in statuses.items() if v == 'verified'),
            'held_requirements': {k:v for k,v in statuses.items() if v != 'verified'},
            'asset_requirements': assets, 'ready_assets': sorted(a for a,rs in assets.items() if all(statuses[r]=='verified' for r in rs)),
            'authorizes_target_write': False}


def pinned(root, pin, ap):
    need(isinstance(pin, dict) and set(pin)=={'path','sha256'} and sha(pin['sha256']), 'observation_pin_required')
    obj, raw = ap.read_json(ap.relative_file(root, pin['path']))
    need(ap.digest(raw)==pin['sha256'] and isinstance(obj,dict), 'observation_changed')
    return obj


def readback(record, answer, want, ap):
    path, scope = answer['authored_path'], answer['scope']
    need(record.get('authored_path')==path and record.get('scope')==scope and
         record.get('layer') in ('extension','schema') and
         (answer['action']=='reused' or record['layer']=='extension'), 'wrong_native_file_or_layer')
    body = record.get('file_content')
    obj = want['definition']
    if scope=='topic':
        need(record.get('topic')==want['topics'][0] and isinstance(body,dict), 'wrong_topic_readback')
        name=PurePosixPath(path).name.removesuffix('.yaml').removesuffix('.yml').removesuffix('.topic')
        need(name==record['topic'], 'wrong_topic_file')
    if want['kind']=='field':
        view, field=obj['field_id'].rsplit('.',1)
        if scope=='topic':
            body=body.get('views',{}).get(view)
        else:
            names=record.get('view_names')
            need(isinstance(names,dict) and (names.get(path)==view or names.get(view)==path) and
                 all((k,v) in ((view,path),(path,view)) for k,v in names.items() if k in (view,path) or v in (view,path)),
                 'different_native_view')
        need(isinstance(body,dict), 'missing_readback_view')
        candidates=[fields[field] for key in ('measures','dimensions','filters')
                    if isinstance(fields:=body.get(key),dict) and field in fields]
    else:
        edges=body.get('relationships') if isinstance(body,dict) else body
        native={'join_from_view':obj['from_view'],'join_to_view':obj['to_view'],'on_sql':obj['predicate'],
                'join_type':obj['join_type'],'relationship_type':obj['cardinality']}
        need(isinstance(edges,list) and record.get('role')==obj['role'], 'missing_relationship_role_or_file')
        candidates=[edge for edge in edges if isinstance(edge,dict) and all(edge.get(k)==v for k,v in native.items())]
    need(len(candidates)==1 and isinstance(candidates[0],dict) and
         ap.digest(ap.canonical(candidates[0]))==answer['definition_sha256'], 'native_definition_mismatch')
    if semantics:=obj.get('semantics'):
        native=candidates[0]
        expected={'sql':'${'+semantics['field']+'}','aggregate_type':semantics['aggregate_type']}
        if semantics.get('filters'):
            expected['filters']=semantics['filters']
        observed={k:v for k,v in native.items() if k not in ('label','description') and not (k=='filters' and v=={})}
        need(ap.canonical(observed)==ap.canonical(expected),'field_semantics_differ')


def verify_one(root, req, answer, manifest, evidence, ap):
    p=req['semantic_placement']
    context=manifest['context']
    need(context.get('base_url')==p['target']['instance_url'] and
         all(context.get(k)==p['target'][k] for k in ('model_id','branch_id')) and
         label(context.get('principal_id')) and context.get('model_version_id')==answer['candidate_revision'],
         'candidate_or_principal_context_stale')
    need(isinstance(evidence,dict) and isinstance(evidence.get('topics'),dict) and
         set(evidence['topics'])==set(p['topics']), 'topic_observations_required')
    def observation(pin, kind, principal, topic=None):
        entry=pinned(root,pin,ap)
        expected={'kind':kind,'request_sha256':manifest['request_sha256'],'requirement_id':req['id'],
                  'target':p['target'],'candidate_revision':answer['candidate_revision'],
                  'candidate_model_sha256':answer['candidate_model_sha256'],'principal_id':principal,
                  'workbook_model_id':context.get('workbook_model_id')}
        if topic is not None:
            expected['topic']=topic
        need(all(k in entry and entry[k]==v for k,v in expected.items()) and label(entry.get('source_ref')),
             'evidence_origin_scope_or_version_changed')
        return entry
    def query_result(entry, topic, persona, *, allow_denial=False):
        subject={**context,'principal_id':persona}
        query=entry.get('query')
        policy=ap.routing_helper('dma_topics')
        fields=policy.semantic_fields(query,topic)
        # Each result must exercise the governed subject (possibly in its filters or sorts).
        if p['kind']=='field':
            need(p['definition']['field_id'] in fields, 'query_does_not_exercise_field')
        else:
            views={f.split('.',1)[0] for f in fields}
            views.add(query.get('table'))
            need({p['definition']['from_view'],p['definition']['to_view']}<=views, 'query_does_not_exercise_relationship')
        query_ref=entry.get('query_ref')
        need(label(query_ref), 'original_query_reference_required')
        scope={'context':subject,'effective_model_id':subject.get('workbook_model_id') or subject['branch_id'],
               'topic':topic,'query_ref':query_ref}
        result=pinned(root,entry.get('result'),ap)
        if allow_denial and result.get('kind')=='omni_topic_trial_error':
            need(type(result.get('status_code')) is int and result['status_code']==403 and label(result.get('error')) and
                 all(result.get(k)==v for k,v in scope.items()) and result.get('query_sha256')==ap.digest(ap.canonical(query)),
                 'permission_denial_not_observed')
            return None
        policy.check_execution_result(result,scope,query,ap)
        return result['rows']

    readback(observation(evidence.get('readback'),'placement_readback',context['principal_id']),answer,p,ap)
    for topic, proof in evidence['topics'].items():
        need(isinstance(proof,dict), 'topic_observations_required')
        grain=observation(proof.get('grain'),'placement_grain',context['principal_id'],topic)
        rows=query_result(grain,topic,context['principal_id'])
        keys=grain.get('key_fields')
        need(grain.get('grain')==p['grain'] and labels(keys) and keys and set(keys)<=set(grain['query']['fields'])
             and rows and all(all(row[key] is not None for key in keys) for row in rows) and
             len({ap.canonical([row[key] for key in keys]) for row in rows})==len(rows),
             'grain_or_fanout_unverified')
        for category,cases in [('cases',req['expected_cases']),('access',p['access_cases'])]:
            pins=proof.get(category)
            need(isinstance(pins,dict) and set(pins)=={c['case_id'] for c in cases}, 'case_coverage_incomplete')
            for case in cases:
                access=category=='access'
                principal=case['persona'] if access else context['principal_id']
                trial=observation(pins[case['case_id']], 'placement_access' if access else 'placement_result',principal,topic)
                need(trial.get('case_id')==case['case_id'] and 'expected' in case, 'case_or_access_did_not_match')
                if 'query_sha256' in case:
                    need(case['query_sha256']==ap.digest(ap.canonical(trial.get('query'))),'expected_query_changed')
                result=query_result(trial,topic,principal,allow_denial=access)
                if access:
                    if 'expected_rows' in case:
                        need(result is not None and ap.canonical(result)==ap.canonical(case['expected_rows']),
                             'access_rows_did_not_match')
                        need(case['expected']!='denied' or not result, 'denied_case_exposed_rows')
                    else:
                        need(result is None if case['expected']=='denied' else bool(result), 'access_behavior_not_observed')
                else:
                    field=trial.get('result_field')
                    if field is not None:
                        need(field in trial['query']['fields'] and len(result)==1,'scalar_result_not_observed')
                        result=result[0][field]
                    need(ap.canonical(result)==ap.canonical(case['expected']), 'case_or_access_did_not_match')



def verify(root, request, resolutions, manifest, ap, required=None):
    requirements=typed(request['spec'])
    need(isinstance(manifest,dict) and manifest.get('kind')=='semantic_placement_observations' and
         type(manifest.get('schema_version')) is int and manifest['schema_version']==1 and
         manifest.get('request_sha256')==request['sha256'] and isinstance(manifest.get('context'),dict) and
         isinstance(manifest.get('requirements'),dict) and
         set(manifest['requirements'])<={r['id'] for r in requirements}, 'observation_inventory_wrong_request')
    observed=manifest['context']
    policy=ap.routing_helper('dma_topics')
    need(set(observed)=={'base_url','model_id','branch_id','workbook_model_id','model_version_id','principal_id'}
         and all(label(observed[k]) for k in ('base_url','model_id','branch_id','model_version_id','principal_id')),
         'full_candidate_context_required')
    now=datetime.now(timezone.utc)
    need(policy.timestamp(manifest.get('observed_at'))<=now, 'observation_in_future')
    if manifest.get('valid_until') is not None:
        need(now<policy.timestamp(manifest['valid_until']), 'observation_expired')
    policy.check_models(pinned(root,manifest.get('models'),ap),observed)
    need(isinstance(manifest.get('identities'),dict), 'native_identity_pins_required')
    by_id={r['id']:r for r in resolutions['requirements']}
    statuses={}
    for req in requirements if required is None else required:
        key=req['id']
        row=by_id[key]
        if row['status']!='proposed':
            statuses[key]=row['status']
            continue
        answer=row['semantic_placement']
        try:
            need(manifest.get('model_candidate_sha256')==answer['candidate_model_sha256'], 'candidate_model_changed')
            p=req['semantic_placement']
            for persona in {observed.get('principal_id'),*[c['persona'] for c in p['access_cases']]}:
                identity=pinned(root,manifest['identities'].get(persona),ap)
                need(identity.get('keyScope')=='user' and isinstance(identity.get('user'),dict)
                     and identity['user'].get('membershipId')==persona,'intended_identity_not_observed')
            verify_one(root,req,answer,manifest,manifest['requirements'].get(key),ap)
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            # File errors can contain system-specific or sensitive absolute paths.
            msg=str(exc)
            statuses[key]=msg if msg.startswith('cowork.placement.') else 'invalid_or_missing_observation'
        else:
            statuses[key]='verified'
    return report(request,statuses)
