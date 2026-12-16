"""Project-bound, offline coordination of standalone Omni semantic work."""
from functools import lru_cache
import importlib.util
import os
from pathlib import Path
import re
import tempfile


POLICY = 'omni-modeling-v1'
FIRST = 'contracts/semantic-route-000001.json'
OPERATIONS = ('route', 'placement', 'candidate', 'branch-plan', 'governance', 'verify', 'access', 'queries', 'panels', 'gap', 'delivery', 'deployment-wave')
AUTHOR = {'create_topic', 'translate_semantics', 'extend_topic'}


def need(value, reason):
    if not value:
        raise ValueError('semantic_lane.' + reason)


@lru_cache(maxsize=5)
def specialist(name):
    need(name in {'semantic_modeler', 'semantic_verification', 'semantic_branch', 'semantic_governance', 'omni_wave_receipt'}, 'unknown_specialist')
    source = Path(__file__).resolve().parents[2] / 'omni-bi-engineer/scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location('oaa_' + name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_wave_route(project, plan):
    if 'looker_regression' in plan:
        sources = {str(source).strip().casefold() for key in ('migration_route', 'surface_routing')
                   if (source := (project.get(key) or {}).get('source_platform'))}
        need(project.get('mode') == 'migration' and 'dashboard' in project.get('surfaces', [])
             and sources == {'looker'}, 'looker_migration_wave_required')


def active(root, project):
    return project.get('semantic_lane') == POLICY or (root / FIRST).exists()


def routes(root):
    return sorted((root / 'contracts').glob('semantic-route-??????.json'))


def latest(root, P, D):
    versions = routes(root)
    if not versions:
        return None
    path = versions[-1].relative_to(root).as_posix()
    return D.pin(root, path, P)


def store(root, relative, value, P, D):
    """Publish complete immutable records; identical retries converge."""
    dest = P.no_links(root / D.safe_output(relative))
    need(dest.parent == root / 'contracts', 'output_must_be_in_contracts')
    P.validation_helper().before_mutation()
    raw = P.canonical(value) + b'\n'
    try:
        if os.name == 'nt':
            P.private_write(dest, raw)
        else:
            with tempfile.NamedTemporaryFile(dir=dest.parent) as new:
                new.write(raw)
                new.flush()
                os.link(new.name, dest)
    except FileExistsError:
        need(D.same(D.read(root, relative, P)[0], value, P), 'output_conflict')
    return D.pin(root, relative, P)


def discovery(root, project, source, P, D):
    req = D.evidence(root, source, P)
    need(req.get('kind') == 'omni_modeling_discovery' and req.get('schema_version') == 1,
         'discovery_contract_required')
    ctx = D.context(req.get('context'))
    topic = req.get('topic_name')
    need(isinstance(topic, str) and re.fullmatch(r'[a-z_][a-z0-9_]*', topic), 'topic_name_required')
    inventory = D.evidence(root, req['inventory'], P)
    need(inventory.get('context') == ctx and inventory.get('kind') == 'omni_modeling_inventory'
         and D.text(inventory.get('connection_id')), 'inventory_scope_changed')
    names = inventory.get('topic_names')
    need(D.strings(names, 8192) and type(inventory.get('complete')) is bool, 'topic_inventory_required')
    suitability = inventory.get('suitability')
    need(isinstance(suitability, dict) and set(suitability) <= set(names)
         and all(isinstance(row, dict) and row.get('status') in ('suitable','unsuitable','unknown')
                 and D.text(row.get('reason')) for row in suitability.values()), 'invalid_suitability')
    physical = inventory.get('physical_status')
    need(physical in ('ready', 'missing', 'unknown'), 'physical_status_required')
    identity = D.evidence(root, inventory['identity'], P)
    models = D.evidence(root, inventory['models'], P)
    D.check_models(models, ctx)
    need(models[ctx['model_id']]['connectionId'] == inventory['connection_id'], 'connection_changed')
    role = identity.get('rolesByModel', {}).get(ctx['model_id'], {})
    principal_seen = (isinstance(role, dict) and identity.get('keyScope') == 'user'
                      and identity.get('user', {}).get('membershipId') == ctx['principal_id'] and bool(role))
    author_scope = 'user' if principal_seen else None
    if not principal_seen and inventory.get('branch_author'):
        authorization = D.evidence(root, inventory['branch_author'], P)
        need(authorization.get('topic_name') == topic, 'branch_author_topic_changed')
        author_scope = specialist('semantic_branch').author_scope(identity, models, ctx, authorization)
    # A successful scoped user listing alone may omit restricted Topics.
    permissions = role.get('permissions') if isinstance(role, dict) else None
    can_inspect_model = author_scope == 'organization_branch_author' or (
        principal_seen and isinstance(permissions, list) and 'USE_IDE' in permissions and 'UPDATE' in permissions)
    visible = (can_inspect_model and inventory.get('model_visibility') == 'complete'
               and inventory['complete'] and identity.get('rolesByModelTruncated') is not True)
    selected = req.get('choice')
    if selected is not None:
        choice = D.evidence(root, selected, P)
        need(choice.get('role') == 'user' and D.text(choice.get('reference')) and D.text(choice.get('response_text'))
             and choice.get('context') == ctx and choice.get('topic_name') == topic, 'choice_scope_mismatch')
        decision = choice.get('action')
        need(decision in ('create_topic', 'translate_semantics', 'extend_topic', 'reuse_existing', 'defer'), 'choice_action')
    else:
        decision = None
    source_export = req.get('source_inventory')
    if source_export is not None:
        D.evidence(root, source_export, P)
    suitable = [n for n, review in suitability.items() if review['status'] == 'suitable']
    if decision == 'defer':
        route = 'deferred'
    elif author_scope is None:
        route = 'access_pending'
    elif topic in suitable:
        route = 'reuse_existing' if principal_seen else 'access_pending'
    elif (topic in names and suitability.get(topic, {}).get('status') == 'unsuitable'
          and visible and physical == 'ready' and (decision == 'extend_topic' or not suitable)):
        route = ('extend_topic' if decision == 'extend_topic' and ctx['branch_id']
                 and not ctx['workbook_model_id'] else 'offer_extend_topic')
    elif suitable:
        route = 'select_existing'
    elif topic in names or not visible or set(suitability) != set(names) or any(
            r['status'] == 'unknown' for r in suitability.values()):
        route = 'discovery_pending'
    elif physical == 'missing':
        route = 'upstream_required'
    elif physical != 'ready':
        route = 'discovery_pending'
    else:
        proposed = 'translate_semantics' if source_export is not None else 'create_topic'
        route = proposed if decision == proposed and ctx['branch_id'] and not ctx['workbook_model_id'] else 'offer_' + proposed
    return {'kind': 'omni_modeling_route', 'schema_version': 1, 'project_id': project['id'],
            'source': source, 'previous': req.get('previous'), 'route': route, 'topic_name': topic,
            'context': ctx, 'author_scope': author_scope, 'inventory': req['inventory'], 'source_inventory': source_export,
            'owner': 'oaa' if route in AUTHOR else 'model_owner' if route == 'reuse_existing' else 'unassigned',
            'authorizes_target_write': False}


def current_route(root, project, ref, P, D):
    need(not D.bound(project, root), 'dma_owner_use_existing_handoff')
    need(ref is not None and ref == latest(root, P, D), 'current_route_required')
    saved = D.evidence(root, ref, P)
    need(saved == discovery(root, project, saved['source'], P, D), 'route_evidence_changed')
    return saved


def view_binding(root, ref, route, inventory, baseline, definition, P, D, *, placement_review=None):
    """Recheck captured effective branch evidence for only the views this Topic uses."""
    evidence = D.evidence(root, ref, P)
    ctx = route['context']
    expected_request = {'modelId':ctx['model_id'], 'branchId':ctx['branch_id'], 'mode':'combined', 'includeChecksums':True}
    need(evidence.get('kind') == 'omni_view_binding_observation' and evidence.get('schema_version') == 1
         and evidence.get('context') == ctx and evidence.get('connection_id') == inventory['connection_id']
         and evidence.get('request') == expected_request and D.text(evidence.get('source_ref')),
         'view_observation_scope_changed')
    D.timestamp(evidence.get('observed_at'))
    models = D.evidence(root, inventory['models'], P)
    branch_version = models[ctx['branch_id']].get('modelVersionId')
    need(baseline.get('model_version_id') in (None, branch_version), 'view_observation_version_changed')
    raw = D.evidence(root, evidence['yaml_response'], P)
    branch = specialist('semantic_branch').inventory(raw)
    selected = {definition['topic']['base_view']}
    for edge in definition.get('joins', []):
        selected.update(edge[key].split('.')[0] for key in ('from_field', 'to_field'))
    need(selected <= baseline['views'].keys(), 'view_inventory_incomplete')
    resolved = None
    if 'model_views' in evidence:
        capture = D.evidence(root, evidence['model_views'], P)
        need(capture.get('context') == ctx and capture.get('request') == {'modelId':ctx['model_id'], 'branch_id':ctx['branch_id']},
             'model_views_scope_changed')
        response = D.evidence(root, capture['response'], P)
        need(response.get('success') is True and isinstance(response.get('views'), list), 'native_model_views_required')
        resolved = {}
        for row in response['views']:
            need(isinstance(row, dict) and isinstance(row.get('name'), str), 'native_model_view_required')
            name = row['name']
            if name not in selected:
                continue
            need(name not in resolved and isinstance(row.get('fields'), list), 'ambiguous_or_incomplete_model_view')
            fields = {'dimensions':set(), 'measures':set(), 'filters':set()}
            for field in row['fields']:
                need(isinstance(field, dict) and D.text(field.get('name'))
                     and field.get('type') in ('dimension','measure','filter'), 'incomplete_model_view_fields')
                field_name = field['name'].removeprefix(name + '.')
                fields[field['type'] + 's'].add(field_name)
            resolved[name] = fields
    modeler = specialist('semantic_modeler')
    bindings = modeler.observed_bindings(raw, {v:baseline['views'][v] for v in sorted(selected)}, resolved)
    if placement_review is not None and (definition.get('measures') or definition.get('joins')):
        modeler.qualified_placement_inventory(raw, baseline, selected, resolved, definition=definition, review=placement_review)
    return {'observation':ref, 'branch_inventory':branch, 'model_version_id':branch_version,
            'view_names_sha256':specialist('semantic_branch').digest(raw['viewNames']),
            'views':bindings, 'connection_id':inventory['connection_id'],
            'origin_authenticated':False}


def modeling_inputs(root, spec, route, P, D):
    inventory = D.evidence(root, route['inventory'], P)
    baseline = D.evidence(root, inventory['baseline'], P)
    definition = D.evidence(root, spec['definition'], P)
    ctx, topic = route['context'], route['topic_name']
    need('baseline' not in definition and 'source_inventory' not in definition and
         baseline.get('model_id') == ctx['model_id'] and baseline.get('branch_id') == ctx['branch_id'] and
         sorted(baseline.get('topic_names', [])) == sorted(inventory['topic_names'])
         and definition.get('topic', {}).get('name') == topic, 'baseline_or_topic_changed')
    need(('update' in definition) == (route['route'] in ('extend_topic', 'offer_extend_topic')), 'reviewed_edit_scope_required')
    model = {**definition, 'baseline': baseline}
    if route['source_inventory']:
        model['source_inventory'] = D.evidence(root, route['source_inventory'], P)
    return inventory, model


def placement_interview(review, topic, observed):
    if not observed:
        return {'summary':'Obtain the visible shared fields and relationships for this branch before choosing placement.',
                'exceptions':[]}
    reused, exceptions = [], []
    for row in review['objects']:
        status, name = row['status'], row['object_id']
        if status == 'reuse_shared':
            if row['kind'] == 'relationship':
                edge = row['requested']
                reused.append(f"the join from {edge['from_field']} to {edge['to_field']}")
            else:
                reused.append(row.get('canonical_target') or name)
            continue
        case = {'object_id':name, 'status':status}
        if status == 'preserved_local':
            case['explanation'] = f"The existing {topic} Topic already defines this {row['kind']}. Keeping it here preserves its current behavior for this migration."
        elif status == 'topic_only':
            case['explanation'] = f"Only {topic} will use this definition. " + row['decision']['reason']
        elif status == 'needs_decision':
            requested = row['requested']
            if row['kind'] == 'relationship':
                detail = f"the join from {requested['from_field']} to {requested['to_field']}"
            else:
                detail = f"the {requested['aggregate_type']} calculation for {name}"
                if requested.get('filters'):
                    detail += ' filtered by ' + ', '.join(sorted(requested['filters']))
            case['question'] = f"Is {detail} specific to {topic}, or should other Topics use it?"
            case['explanation'] = f"A local definition applies only to {topic}. The model owner can make a shared definition available to other Topics."
        else:
            if status == 'shared_required':
                case['explanation'] = row.get('decision', {}).get('reason') or 'Other Topics use this logic. A shared definition keeps their results consistent.'
            elif row.get('known_targets'):
                case['explanation'] = 'The existing definitions need review to confirm the intended meaning and access.'
            else:
                case['explanation'] = 'The captured model does not establish a shared definition with the required meaning and access.'
            case['next_action'] = 'Resolve the definition and intended scope with the model owner.'
        exceptions.append(case)
    unique = list(dict.fromkeys(reused))
    summary = 'No shared match was selected for this request.'
    if unique:
        summary = 'I’ll reuse ' + ', '.join(unique[:5])
        if len(unique) > 5:
            summary += f' and {len(unique) - 5} more shared fields or joins'
        summary += '.'
    if review['gaps'] and not exceptions:
        summary += ' The placement review still has unresolved evidence. Check the reported gaps before building.'
    return {'summary':summary, 'exceptions':exceptions}


def placement_value(root, project, source, P, D):
    spec = D.evidence(root, source, P)
    route = current_route(root, project, spec['route'], P, D)
    if route['route'] not in AUTHOR and not route['route'].startswith('offer_'):
        reuse = route['route'] == 'reuse_existing'
        return {'kind':'omni_semantic_placement_review','schema_version':1,'source':source,'route':spec['route'],
                'context':route['context'],'topic_name':route['topic_name'],'inventory_status':route['route'],
                'interview':{'summary':(f"Use the existing {route['topic_name']} Topic. Verify the requested fields and join paths against its current definition at Stage A."
                                        if reuse else 'Resolve the current discovery or access decision before choosing placement.'),
                             'exceptions':[]},'authorizes_target_write':False}
    inventory, model = modeling_inputs(root, spec, route, P, D)
    review = specialist('semantic_modeler').placement_review(model)
    ref = spec.get('view_observation', inventory.get('view_observation'))
    if ref:
        view_binding(root, ref, route, inventory, model['baseline'], model, P, D, placement_review=review)
    return {'kind':'omni_semantic_placement_review', 'schema_version':1, 'source':source,
            'route':spec['route'], 'topic_name':route['topic_name'], 'context':route['context'],
            'review':review, 'inventory_status':'observed' if ref else 'pending',
            'interview':placement_interview(review, route['topic_name'], ref is not None),
            'view_observation':ref, 'authorizes_target_write':False}


def semantic_gap(root, project, req, route, requirements, P, D):
    saved = D.evidence(root, req['placement'], P)
    need(saved.get('kind') == 'omni_semantic_placement_review' and saved.get('route') == req['route']
         and saved == placement_value(root, project, saved['source'], P, D), 'current_placement_review_required')
    missing = {item['object_id']:item for item in saved.get('review', {}).get('owner_requests', [])}
    need(missing and requirements['route'] == 'omni_semantic_reconstruction', 'semantic_owner_requirement_required')
    ctx = route['context']
    target = {'instance_url':ctx['base_url'], 'model_id':ctx['model_id'], 'branch_id':ctx['branch_id']}
    inventory = D.evidence(root, route['inventory'], P)
    baseline = D.evidence(root, inventory['baseline'], P)
    revision = baseline.get('model_version_id') or ctx.get('model_version_id') or baseline['evidence_ref']
    shared = {row['object_id'] for row in saved['review']['objects'] if row['status'] == 'shared_required'}
    for item in requirements['requirements']:
        placement = item.get('semantic_placement')
        need(isinstance(placement, dict) and placement.get('target') == target and placement['baseline_revision'] == revision
             and route['topic_name'] in placement['topics'], 'owner_request_target_changed')
        definition = placement['definition']
        identity = (definition['field_id'] if placement['kind'] == 'field' else
                    'relationship:' + definition['from_view'] + '->' + definition['to_view'])
        need(identity in missing and set(missing[identity]['consumer_topics']) <= set(placement['topics']),
             'owner_request_object_changed')
        need(identity not in shared or placement['scope'] == 'shared', 'owner_request_placement_changed')
        requested = missing[identity]['definition']
        if missing[identity]['kind'] == 'measure' and requested:
            semantics = {key:requested[key] for key in ('field','aggregate_type','filters') if key in requested}
            need(definition.get('semantics') == semantics, 'owner_request_measure_changed')
        if placement['kind'] == 'relationship':
            edge = requested
            need(definition['join_type'] == edge['join_type'] and definition['cardinality'] == edge['relationship_type']
                 and definition['predicate'] == '${' + edge['from_field'] + '} = ${' + edge['to_field'] + '}',
                 'owner_request_relationship_changed')


def checked_placement_choice(root, spec, route, model, review, observation, P, D):
    scoped = {row['object_id'] for row in review['objects'] if row['status'] == 'topic_only'}
    if not scoped:
        return
    choice = spec.get('placement_choice')
    need(choice, 'record_topic_exception_answer')
    pins = choice if isinstance(choice, list) else [choice]
    need(len(pins) <= len(scoped), 'topic_exception_answer_changed')
    remaining = scoped.copy()
    for pin in pins:
        answer = D.evidence(root, pin, P)
        decisions = answer.get('decisions')
        need(answer.get('kind') == 'omni_topic_placement_choice' and answer.get('role') == 'user'
             and D.text(answer.get('reference')) and D.text(answer.get('response_text'))
             and answer.get('context') == route['context'] and answer.get('topic_name') == route['topic_name']
             and answer.get('input_sha256') == review['input_sha256'] and answer.get('view_observation') == observation
             and isinstance(decisions, dict) and decisions and decisions.keys() <= remaining,
             'topic_exception_answer_changed')
        for key, decision in decisions.items():
            need(decision == model['placement']['decisions'][key] and decision['review_ref'] == answer['reference'],
                 'topic_exception_answer_changed')
        remaining.difference_update(decisions)
    need(not remaining, 'missing_topic_exception_answer')


def candidate_value(root, project, source, P, D, *, replay_legacy=False, replay_v2=False):
    spec = D.evidence(root, source, P)
    route = current_route(root, project, spec['route'], P, D)
    need(route['route'] in AUTHOR, 'standalone_branch_authoring_required')
    inventory, model = modeling_inputs(root, spec, route, P, D)
    ctx, topic = route['context'], route['topic_name']
    modeler = specialist('semantic_modeler')
    historical = replay_legacy or replay_v2
    value = modeler._legacy_candidate(model) if historical else modeler.build_candidate(model)
    if route['source_inventory']:
        scope = D.evidence(root, spec['source_scope'], P)
        crosswalk = {r['asset_key']: r for r in value['crosswalk']}
        required, deferred = scope.get('required'), scope.get('deferred')
        need(scope.get('inventory') == route['source_inventory'] and D.text(scope.get('reference')) and
             D.strings(required, 5000) and required and isinstance(deferred, dict) and
             all(D.text(reason) for reason in deferred.values()) and not set(required).intersection(deferred) and
             set(required) | set(deferred) == set(crosswalk), 'complete_source_dispositions_required')
        gaps = [key for key in required if crosswalk[key]['status'] != 'reviewed_mapping']
        if gaps:
            value = {**value, 'status':'blocked', 'files':{}, 'changes':[], 'rollback':[], 'candidate_sha256':None,
                     'gaps':[*value['gaps'], {'code':'required_source_mapping_missing','keys':gaps,'blocking':True}]}
    wrapper = {'kind': 'omni_modeling_candidate', 'schema_version': 1, 'source': source,
               'route': spec['route'], 'context': ctx, 'topic_name': topic, 'candidate': value,
               'authorizes_target_write': False}
    if replay_legacy:
        return wrapper
    wrapper.update(schema_version=2 if replay_v2 else 3, view_binding=None)
    if value['status'] == 'candidate':
        ref = spec.get('view_observation', inventory.get('view_observation'))
        if ref is None:
            wrapper['candidate'] = {**value, 'status':'blocked', 'files':{}, 'changes':[], 'rollback':[],
                                    'candidate_sha256':None, 'gaps':[*value['gaps'],
                                     {'code':'native_view_observation_required', 'path':'view_observation', 'blocking':True}]}
        else:
            wrapper['view_binding'] = view_binding(root, ref, route, inventory, model['baseline'], model, P, D,
                                                   placement_review=None if historical else value['placement'])
            if not historical:
                checked_placement_choice(root, spec, route, model, value['placement'], ref, P, D)
    return wrapper


def checked_candidate(root, project, ref, route_pin, P, D):
    saved = D.evidence(root, ref, P)
    version = saved.get('schema_version')
    need(type(version) is int and version in (1, 2, 3), 'unsupported_candidate_version')
    value = candidate_value(root, project, saved['source'], P, D, replay_legacy=version == 1, replay_v2=version == 2)
    need(value == saved and saved['route'] == route_pin and value['candidate']['status'] == 'candidate',
         'current_resolved_candidate_required')
    return value


class Originals(dict):
    """Read only explicitly requested, bounded engagement-local original captures."""
    def __init__(self, root, P):
        super().__init__()
        self.root, self.P = root, P

    def __contains__(self, path):
        if super().__contains__(path):
            return True
        try:
            original = self.P.relative_file(self.root, path)
        except ValueError as error:
            if str(error).startswith('missing engagement file:'):
                return False
            raise
        self[path] = self.P.read_bytes(original)
        return True


def verification(root, project, spec, P, D, *, artifact_sha256=None):
    route = current_route(root, project, spec['route'], P, D)
    topic = route['topic_name']
    target = D.context(spec.get('context', route['context']))
    need(all(target[k] == route['context'][k] for k in ('base_url','model_id','branch_id','workbook_model_id')),
         'verified_model_route_changed')
    if route['route'] in AUTHOR:
        candidate = checked_candidate(root, project, spec['candidate'], spec['route'], P, D)
        generated = candidate['candidate']
        fingerprint = generated['candidate_sha256']
        application = D.evidence(root, spec['application'], P)
        readback_context = D.context(application.get('context'))
        need(all(readback_context[k] == target[k] for k in ('base_url','model_id','branch_id','workbook_model_id'))
             and readback_context['principal_id'] in (target['principal_id'], route['context']['principal_id'])
             and readback_context.get('model_version_id') == target.get('model_version_id')
             and application.get('candidate_sha256') == fingerprint and
             application.get('kind') == 'omni_branch_file_readback' and application.get('model_id') == target['branch_id']
             and D.text(application.get('source_ref')), 'candidate_branch_readback_required')
        raw = D.evidence(root, application['yaml_response'], P)
        files = raw.get('files', {})
        checksums = raw.get('checksums', {})
        need(type(raw.get('version')) is int and all(isinstance(files.get(path), str) and D.text(checksums.get(path))
             and specialist('semantic_modeler').matches_readback(expected, files[path])
             for path, expected in generated['files'].items()), 'candidate_branch_file_changed')
        if candidate.get('view_binding'):
            profile = specialist('semantic_modeler')
            actual_paths = profile.native_view_paths(raw)
            for name, binding in candidate['view_binding']['views'].items():
                path = binding['path']
                need(actual_paths.get(name) == path and isinstance(files.get(path), str)
                     and profile.sha(files[path]) == binding['file_sha256'], 'branch_view_binding_changed')
    else:
        need(route['route'] == 'reuse_existing' and spec.get('candidate') is None, 'resolved_topic_required')
        fingerprint = spec.get('topic_response_sha256')
        need(type(fingerprint) is str and re.fullmatch('[0-9a-f]{64}', fingerprint), 'reuse_topic_hash_required')
    checks = D.evidence(root, spec['checks'], P)
    assessment = specialist('semantic_verification').verify_topic(checks, context=target,
        topic_name=topic, candidate_sha256=fingerprint, originals=Originals(root, P), artifact_sha256=artifact_sha256)
    return target, fingerprint, assessment


def access_value(root, project, source, P, D):
    spec = D.evidence(root, source, P)
    need(spec.get('kind') == 'omni_modeling_access', 'standalone_access_spec_required')
    ctx, fingerprint, check = verification(root, project, spec, P, D)
    route = current_route(root, project, spec['route'], P, D)
    need(check.get('model_ready') is True, 'topic_model_verification_pending')
    name = route['topic_name']
    observation = D.evidence(root, spec['observation'], P)
    snapshots = D.check_observation(root, observation, ctx, fingerprint, [name], P, kind='omni_topic_observation')
    actual = P.digest(P.canonical(snapshots[name]))
    need(actual == check['topic_response_sha256'], 'different_topic_readbacks')
    if route['route'] == 'reuse_existing':
        need(actual == fingerprint, 'existing_topic_changed')
    fields = spec.get('fields')
    need(D.strings(fields, 2048) and bool(fields), 'selected_fields_required')
    D.peer('standalone').semantic_definitions({'topics': snapshots}, [{'topic': name, 'field_ids': fields,
                                              'query_key': None, 'query': {}}])
    connection = D.evidence(root, observation['models'], P)[ctx['model_id']]['connectionId']
    need(connection == D.evidence(root, route['inventory'], P)['connection_id'], 'connection_changed')
    return {'kind':'omni_topic_access', 'schema_version':1, 'project_id':project['id'], 'source':source,
            'route_pin':spec['route'], 'context':ctx, 'topics':[name], 'catalog':None,
            'review_sha256':fingerprint, 'fields':fields, 'topic_hashes':{name:actual},
            'observation':spec['observation'], 'connection_id':connection,
            'status':'observed_from_supplied_evidence','origin_authenticated':False}, snapshots, None


def delivery_value(root, project, req, access, queries, artifact, P, D):
    need(req.get('access') == access and req.get('queries') == queries and req.get('artifact_sha256') == artifact,
         'delivery_context_changed')
    a = D.checked_access(root, project, access, P)[0]
    original = D.evidence(root, a['source'], P)
    checks = dict(original, checks=req['checks'])
    phase_a = D.evidence(root, original['checks'], P)
    phase_f = D.evidence(root, checks['checks'], P)
    need(phase_f.get('policy') == phase_a.get('policy'), 'changed_access_policy')
    _, _, assessment = verification(root, project, checks, P, D, artifact_sha256=artifact)
    need(assessment.get('delivery_ready') is True and assessment['topic_response_sha256'] == a['topic_hashes'][a['topics'][0]],
         'delivery_observations_pending')
    query_receipt = D.evidence(root, queries, P)
    query_spec = D.evidence(root, query_receipt['source'], P)
    policy = D.evidence(root, phase_f.get('delivery_policy', phase_f['policy']), P)
    planned_controls = {(c['document_id'], c['control_key']) for c in query_spec['controls']}
    probed_controls = {(p['request']['document_id'], p['request']['resource'])
                       for persona in policy['personas'].values()
                       for p in (persona if isinstance(persona, list) else persona.get('probes', []))
                       if p.get('kind') == 'control'}
    need(planned_controls == probed_controls, 'delivery_control_scope_changed')
    rows = query_receipt['consumers']
    documents = {r['document_id'] for r in rows if r['disposition'] in ('reuse','new')}
    need(documents and set(assessment['documents']) == documents, 'delivery_document_scope_changed')


def release_check(root, project, access, queries, artifact, P, D):
    path = 'contracts/semantic-delivery-' + artifact + '.json'
    record = D.read(root, path, P)[0]
    req = D.evidence(root, record['source'], P)
    delivery_value(root, project, req, access, queries, artifact, P, D)


def execute(root, P, operation, request, output=None):
    root, project = P.load_project(root)
    D = P.routing_helper('dma_topics')
    need(not set(project['surfaces']) - D.SURFACES, 'app_or_dashboard_required')
    if operation == 'deployment-wave':
        need(isinstance(output,str) and re.fullmatch(r'contracts/deployment-wave-[a-zA-Z0-9_.-]+[.]json',output),
             'deployment_wave_output_required')
        with P.validation_operation(root):
            source = D.pin(root,request,P)
            req = D.evidence(root,source,P)
            owner = 'access' if D.bound(project,root) else 'route'
            need(set(req) == {'plan','receipt',owner}, 'deployment_wave_request')
            if owner == 'access':
                access, _, _ = D.checked_access(root,project,req['access'],P)
                need(access['status'] == 'observed_from_supplied_evidence', 'deployment_wave_context_unverified')
                ctx = access['context']
            else:
                route = current_route(root,project,req['route'],P,D)
                need(route['route'] in AUTHOR | {'reuse_existing'},'deployment_wave_context_unverified')
                ctx = route['context']
            plan = D.evidence(root,req['plan'],P)
            target = {'instance_url':ctx['base_url'],'model_id':ctx['model_id'],'branch_id':ctx['branch_id']}
            need(plan['target'] == target,'deployment_wave_destination_changed')
            receipt = D.evidence(root,req['receipt'],P)
            check_wave_route(project, plan)
            assessment = specialist('omni_wave_receipt').verify_receipt(receipt,plan)
            value = {'kind':'omni_migration_wave_handoff','schema_version':1,'project_id':project['id'],
                     'source':source,'wave_id':plan['wave_id'],'target':target,'assessment':assessment,
                     'authorizes_target_write':False}
        return store(root,output,value,P,D)
    if operation in ('route','placement') and D.bound(project, root):
        selection, _, catalog = D.current(root, project, P)
        result = {'route':'dma_handoff', 'owner':'dma', 'authorizes_target_write':False,
                  'topics':selection['topic_names'] if selection else [t['id'] for t in (catalog or {}).get('topics',[])]}
        if operation == 'placement':
            topics = ', '.join(result['topics']) or 'the Topic named by the model owner'
            result['interview'] = {'summary':f'Use the DMA handoff for {topics}. Confirm the requested fields and join paths there. Return any missing definitions to its model owner.',
                                   'exceptions':[]}
        return result
    need(not D.bound(project, root), 'dma_owner_use_existing_handoff')
    if operation not in ('route', 'delivery') and output:
        need(not Path(output).name.startswith(('semantic-route-', 'semantic-delivery-')), 'reserved_output_name')
    if operation == 'panels':
        need(active(root, project), 'select_route_first')
        return D.prepare_panels(root, P, request)
    with P.validation_operation(root):
        source = D.pin(root, request, P)
        req = D.evidence(root, source, P)
        if operation == 'route':
            value = discovery(root, project, source, P, D)
            prior = latest(root, P, D)
            if prior and D.evidence(root, prior, P) == value:
                return prior
            need(value['previous'] == prior, 'route_changed_supply_previous')
            seq = 1 if prior is None else int(Path(prior['path']).stem.split('-')[-1]) + 1
            need(seq < 1000000, 'route_history_limit')
            name = 'contracts/semantic-route-%06d.json' % seq
        elif operation in ('access','queries'):
            need(active(root, project), 'select_route_first')
            value = (D.access_value(root,project,source,P) if operation == 'access'
                     else D.plan_value(root,project,source,P))[0]
            name = output
        elif operation == 'placement':
            value = placement_value(root, project, source, P, D)
            name = output
        elif operation == 'candidate':
            value = candidate_value(root, project, source, P, D)
            name = output
        elif operation == 'branch-plan':
            wrapper = checked_candidate(root, project, req['candidate'], req['route'], P, D)
            need(wrapper.get('view_binding'), 'legacy_candidate_requires_view_observation_rebuild')
            snapshot = D.evidence(root, req['snapshot'], P)
            if wrapper['schema_version'] == 2 and snapshot.get('previous_attempt') is None:
                current = candidate_value(root, project, wrapper['source'], P, D)
                need(current['candidate']['status'] == 'candidate'
                     and current['candidate']['candidate_sha256'] == wrapper['candidate']['candidate_sha256'],
                     'rebuild_candidate_after_placement_review')
                wrapper = current
            value = specialist('semantic_branch').prepare_branch(wrapper, snapshot)
            name = output
        elif operation == 'governance':
            route = current_route(root, project, req['route'], P, D)
            value = specialist('semantic_governance').plan_access(D.evidence(root, req['policy_request'], P),
                context=route['context'], topic_name=route['topic_name'])
            name = output
        elif operation == 'verify':
            _, _, value = verification(root, project, req, P, D)
            name = output
        elif operation == 'gap':
            route = current_route(root, project, req['route'], P, D)
            value = D.evidence(root, req['requirements'], P)
            D.peer('cowork').check_spec(value)
            if 'placement' in req:
                semantic_gap(root, project, req, route, value, P, D)
            else:
                need(route['route'] == 'upstream_required', 'upstream_requirement_not_established')
                need(value['route'] == 'warehouse_first_refactor', 'upstream_request_route')
            name = output
        elif operation == 'delivery':
            access, queries = D.stage_inputs(root, project, P)
            artifact = P.stage_status(root).get('candidate_sha256')
            need(isinstance(artifact, str), 'frozen_artifact_required')
            delivery_value(root, project, req, access, queries, artifact, P, D)
            value = {'kind':'omni_modeling_delivery', 'source':source}
            name = 'contracts/semantic-delivery-' + artifact + '.json'
        else:
            raise ValueError('semantic_lane.unknown_operation')
    need(isinstance(name, str) and (output is None or output == name), 'output_required_or_fixed')
    return store(root, name, value, P, D)


def check_adoption(root, project, catalog, decision, P):
    """A direct DMA handoff can arrive after standalone discovery. Retain both baselines."""
    D = P.routing_helper('dma_topics')
    prior = latest(root, P, D)
    if prior is None:
        return
    route = current_route(root, project, prior, P, D)
    # A semantic review alone cannot prove the live branch; record the owner's comparison.
    need(decision, 'record_late_dma_reconciliation')
    record = D.read(root, decision, P)[0]
    D.context(record.get('destination'))
    need(record.get('role') == 'user' and D.text(record.get('reference')) and D.text(record.get('response_text'))
         and record.get('route') == prior and record.get('handoff_sha256') == catalog['source']['original_sha256']
         and record.get('prior_context') == route['context'] and record.get('action') == 'adopt_dma'
         and D.strings(record.get('topics'), 16) and record['topics']
         and set(record['topics']) <= {row['id'] for row in catalog['topics']}, 'late_dma_decision_mismatch')
    return D.pin(root, decision, P)
