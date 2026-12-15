"""Pure transformations shared by Looker dashboard handoff and numerical comparison."""
import importlib.util
from pathlib import Path
from datetime import date
from decimal import Decimal
import json
import re


_spec = importlib.util.spec_from_file_location('looker_visual_settings', Path(__file__).with_name('looker_visual_settings.py'))
_settings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_settings)

POINT_MAPS = {'google_map','map'}
MAPS = POINT_MAPS | {'geo_choropleth'}
COORDINATES = ('latitude','longitude')
MAP_COLOR_KEYS = ('point_color_mode','map_color_mode','point_color','map_color')


def require(value, reason):
    if not value:
        raise ValueError('looker.parity.' + reason)


def day(value):
    require(isinstance(value, str) and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value)), 'date_required')
    return date.fromisoformat(value)


def ids(value):
    return isinstance(value, list) and all(isinstance(x, str) and x for x in value) and len(set(value)) == len(value)


def css(value):
    return isinstance(value,str) and bool(re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?',value))


def map_kind(query, element, merge=None):
    # Only the effective type is needed here. Avoid copying large chart configs during parity planning.
    raw = element.get('type')
    for _,cfg in _settings.layers(query,element,merge):
        if isinstance(cfg,dict) and 'type' in cfg:
            raw = cfg['type']
    kind = raw.removeprefix('looker_') if isinstance(raw,str) else ''
    return kind if kind in MAPS else None


def coordinate_pair(target):
    """Only explicit, distinct native field names. A location is never guessed from its label."""
    require(isinstance(target,dict) and set(target)==set(COORDINATES)
            and all(isinstance(v,str) and re.fullmatch(r'[A-Za-z_]\w*\.[A-Za-z_]\w*',v) for v in target.values())
            and target['latitude']!=target['longitude'], 'qualified_map_coordinate_fields_required')
    return [target[k] for k in COORDINATES]


def location_fields(name, field):
    """Resolve direct LookML coordinate references through a reviewed crosswalk, without running SQL."""
    if 'location_sql' not in field:
        require(set(field)=={'target','label','type'}, 'qualified_map_location_required')
        coordinate_pair(field['target'])
        return field['target']
    require(set(field) in ({'type','label','location_sql','coordinate_fields'},
                           {'type','label','location_sql','coordinate_fields','target'}),
            'qualified_map_location_required')
    sql, mapped = field['location_sql'], field['coordinate_fields']
    if isinstance(sql,str):
        pair = sql.split(',')
        require(len(pair)==2, 'direct_location_sql_required')
        sql = dict(zip(COORDINATES,pair))
    require(isinstance(sql,dict) and set(sql)==set(COORDINATES) and isinstance(mapped,dict),
            'direct_location_sql_required')
    result = {}
    for role in COORDINATES:
        expression = sql[role]
        match = isinstance(expression,str) and re.fullmatch(
            r'\s*\$\{([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)?)\}(?:\.([a-zA-Z_]\w*))?\s*(?:;;)?\s*',expression)
        require(match and (bool(match[2]) == (match[1]=='TABLE')), 'direct_location_sql_required')
        ref = match[2] or match[1]
        if '.' not in ref:
            ref = name.split('.')[0]+'.'+ref
        require(ref in mapped and ref != name, 'coordinate_mapping_required')
        result[role] = mapped[ref]
    coordinate_pair(result)
    require(field.get('target',result)==result, 'conflicting_location_sql_mapping')
    return result


def projected_fields(source_fields, crosswalk, kind):
    """Expand a mapped location here, before anyone freezes or runs a query."""
    require(ids(source_fields) and isinstance(crosswalk,dict) and set(crosswalk)==set(source_fields)
            and crosswalk, 'field_crosswalk_required')
    fields = []
    locations = 0
    for name in source_fields:
        target = crosswalk[name]
        if isinstance(target,dict):
            require(kind in MAPS and not locations, 'single_map_location_required')
            fields.extend(coordinate_pair(target))
            locations += 1
        else:
            fields.append(target)
    require(ids(fields), 'field_crosswalk_required')
    return fields


def map_intent(kind, query, cfg, fields):
    """Preserve field order and explicit source visibility. Numeric dimensions are not measures."""
    selected = query.get('fields')
    require(ids(selected) and selected and isinstance(fields,dict) and all(
        isinstance(fields.get(name),dict) and ('target' in fields[name] or fields[name].get('type')=='location') and
        fields[name].get('type') in ('date','timestamp','boolean','string','number','location')
        for name in selected), 'map_metadata_required')
    order = cfg.get('column_order',selected)
    hidden = cfg.get('hidden_fields',[])
    require(ids(order) and ids(hidden) and set(order+hidden) <= set(selected), 'map_field_scope_required')
    order = order + [k for k in selected if k not in order]
    mapping = {k:location_fields(k,fields[k]) if fields[k]['type']=='location' else fields[k]['target']
               for k in selected}
    projection = projected_fields(selected,mapping,kind)
    locations = [k for k in selected if fields[k].get('type')=='location']
    require(locations == [k for k in selected if isinstance(mapping[k],dict)], 'map_location_type_required')
    visible = [k for k in order if k not in hidden and k not in locations]
    tips = [mapping[k] for k in visible]
    result = {'query_fields':projection,'tooltips':tips,'hidden_fields':[f for f in projection if f not in tips]}
    if not locations or kind == 'geo_choropleth':
        require(tips, 'map_region_no_visible_columns')
        return {**result,'kind':'region'}
    modes = {cfg[k] for k in MAP_COLOR_KEYS if k in cfg and isinstance(cfg[k],str) and cfg[k] in ('fixed','value')}
    require(len(modes)==1 and all(cfg[k] in ('fixed','value') or (not k.endswith('_mode') and css(cfg[k]))
                                 for k in MAP_COLOR_KEYS if k in cfg), 'map_color_mode_unverified')
    colors = {cfg[k] for k in ('point_color','map_color') if k in cfg and css(cfg[k])}
    if 'value' in modes:
        require(not colors, 'map_color_mode_unverified')
        require(all(fields[k].get('role') in ('measure','dimension') for k in visible), 'map_field_roles_required')
        measures = [k for k in visible if fields[k]['role']=='measure']
        require(measures or len(visible)>1, 'map_color_field_missing')
        color = {'field':mapping[measures[0] if measures else visible[-1]]}
    else:
        require(len(colors)==1, 'map_fixed_color_required')
        color = {'fixed':colors.pop()}
    return {**result,'kind':'point','coordinates':mapping[locations[0]],'color':color}


def filters(rows, profile):
    """Lower reviewed typed source meanings, preserving SQL NULL semantics."""
    require(profile == 'omni-query-typed-v1' and isinstance(rows, list) and len(rows) <= 512, 'filter_profile')
    result = {}
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get('field'), str) and row['field'] and
                set(row) <= {'field','type','op','value','start','end','timezone','anchor_reference'}, 'filter_fields')
        field, kind, op = row['field'], row.get('type'), row.get('op')
        require(kind in ('string','number','date','boolean'), 'unsupported_field_type')
        base = {'field','type','op'}
        if op == 'is_null' or op == 'not_null':
            require(set(row) == base, 'null_filter_has_value')
            obj = {'type':'null','is_negative':op == 'not_null'}
        elif (kind, op) == ('string','not_empty'):
            require(set(row) == base, 'not_empty_has_value')
            obj = {'type':'composite','conjunction':'AND','filters':[
                {'type':'null','is_negative':True},{'type':'string','kind':'IS_EMPTY','values':[],'is_negative':True}]}
        elif (kind, op) in (('number','gte'), ('number','lt')):
            v = row.get('value')
            require(set(row) == base | {'value'} and type(v) in (int,float) and Decimal(str(v)).is_finite(), 'numeric_threshold_required')
            obj = {'type':'number','kind':'LESS_THAN','values':[v]}
            if op == 'gte':
                obj = {'type':'composite','conjunction':'AND','filters':[
                    {'type':'null','is_negative':True}, dict(obj, is_negative=True)]}
        elif (kind, op) == ('boolean','equals'):
            require(set(row) == base | {'value'} and type(row['value']) is bool, 'boolean_required')
            obj = {'type':'boolean','is_negative': not row['value'], 'treat_nulls_as_false':False}
        elif (kind, op) == ('string','in'):
            require(set(row) == base | {'value'} and ids(row['value']) and row['value'], 'string_values_required')
            obj = {'type':'string','kind':'EQUALS','values':row['value']}
        elif (kind, op) == ('string','equals'):
            require(set(row) == base | {'value'} and isinstance(row['value'], str), 'string_required')
            obj = {'type':'string','kind':'EQUALS','values':[row['value']]}
        elif kind == 'date' and op in ('before','on_or_after'):
            require(set(row) == base | {'value'}, 'date_boundary_required')
            day(row['value'])
            obj = {'type':'date','kind':op.upper(), 'right_side' if op == 'before' else 'left_side':row['value']}
        elif kind == 'date' and op in ('interval','relative_interval'):
            needed = {'start','end'} | ({'timezone','anchor_reference'} if op == 'relative_interval' else set())
            require(set(row) == base | needed and day(row['start']) < day(row['end']) and
                    all(isinstance(row[k], str) and row[k].strip() for k in needed), 'anchored_half_open_window_required')
            obj = {'type':'date','kind':'BETWEEN','left_side':row['start'],'right_side':row['end']}
        else:
            raise ValueError('looker.parity.unsupported_filter_translation')
        if field in result:
            obj = {'type':'composite','conjunction':'AND','filters':[result[field],obj]}
        result[field] = obj
    return result


def pivot_offset(expression):
    """Translate the narrow single-call grammar; never evaluate a source expression."""
    if not isinstance(expression, str):
        return None
    match = re.fullmatch(r'\s*pivot_offset\s*\(\s*(\$\{[A-Za-z_][A-Za-z0-9_.]*\})\s*,\s*([+-]?\d{1,5})\s*\)\s*', expression)
    return f'OMNI_PIVOT_OFFSET({match[1]}, 0, {int(match[2])})' if match else None


def visual_spec(query, element, merge=None):
    vis = _settings.resolved_config(query, element, merge)
    require(isinstance(vis, dict), 'visual_config_required')
    raw_order = vis.get('column_order', query.get('fields', []))
    require(ids(raw_order), 'ambiguous_column_order')
    labels = vis.get('series_labels') or {}
    require(isinstance(labels, dict), 'unsupported_header_mapping')
    headers = {k:labels.get(k, k) for k in raw_order}
    conditional = []
    rules = vis.get('conditional_formatting') or []
    require(isinstance(rules, list) and all(isinstance(r,dict) for r in rules), 'conditional_formatting_shape')
    for index, rule in enumerate(rules):
        applies = rule.get('fields')
        conditional.append({'ordinal':index,'applies_to':'all_numeric' if 'fields' not in rule else
                            'none' if applies == [] else 'listed' if ids(applies) else 'unresolved',
                            'source_rule':rule})
    raw_calcs = query.get('dynamic_fields') or []
    if isinstance(raw_calcs, str):
        try:
            raw_calcs = json.loads(raw_calcs)
        except ValueError:
            raw_calcs = None
    calcs = [{'name':c.get('table_calculation'),'source_expression':c.get('expression'),
              'target_expression':pivot_offset(c.get('expression'))}
             for c in (raw_calcs or []) if isinstance(c,dict) and c.get('table_calculation')]
    series = vis.get('series_colors') or {}
    palette = vis.get('color_application') or {}
    require(isinstance(series,dict) and isinstance(palette,dict),'unsupported_color_mapping')
    kind = map_kind(query,element,merge)
    if kind:
        require(ids(query.get('fields')) and set(raw_order)<=set(query['fields']), 'ambiguous_column_order')
        raw_order = raw_order + [k for k in query['fields'] if k not in raw_order]
        headers.update({k:labels.get(k,k) for k in raw_order})
    return {**({'map_kind':kind} if kind else {}),'column_order':raw_order,'source_headers':headers, 'header_origin':{
            k:'series_label' if k in labels else 'field_id_needs_source_display_label' for k in raw_order},
            'series_colors':series,'palette':palette,'source_colors':vis.get('colors'),'palette_resolution':'resolve_collection_or_palette_name'
            if palette else 'explicit_series_or_source_default','conditional_priority':'first_match',
            'conditional_rules':conditional,'table_calculations':calcs,
            'opaque_calculations':raw_calcs is None or not isinstance(raw_calcs,list),
            'filters':query.get('filters',{}),'source_sort':query.get('sorts',[])}


def captured_visual(query, element, merge=None):
    # A malformed display option blocks its fidelity claim without losing numerical parity cases.
    try:
        return visual_spec(query,element,merge)
    except ValueError as exc:
        known={'ambiguous_column_order','unsupported_header_mapping','conditional_formatting_shape','unsupported_color_mapping'}
        if str(exc) not in {'looker.parity.'+reason for reason in known}:
            raise
        return {'source_visual_gap':str(exc)}


def handoff(dashboard, element, queries, merged, listeners):
    """Return paths to source-owned behavior. Never execute embedded links, Liquid or calculations."""
    items = []
    if merged:
        items.append({'kind':'merge_reconciliation','action':'Bind source queries in order and verify native merge keys, grain and combined output.'})
    controls = [c for c in dashboard.get('dashboard_filters') or [] if isinstance(c,dict)]
    known = {c.get('name') for c in controls}
    applied = set()
    bindings = {}
    unknown = False
    for query in queries:
        mapping = listeners(element, query)
        if mapping is None:
            unknown = True
        else:
            applied.update(mapping)
            for control, field in mapping.items():
                bindings.setdefault(control,set()).add(field)
    for control in controls:
        if control.get('name') in bindings:
            items.append({'kind':'dashboard_control','control':control['name'],'source_id':control.get('id'),
                          'source_fields':sorted(bindings[control['name']]),'source_type':control.get('type'),
                          'source_dimension':control.get('dimension'),'source_default':control.get('default_value'),
                          'source_configuration':control.get('ui_config'),'required':control.get('required')})
    for name in sorted(n for n in known if isinstance(n,str) and n not in applied):
        items.append({'kind':'listener_unverified' if unknown else 'unwired_filter','control':name,
                      'action':'Check source listener and intended target before connecting this control.'})
    for i, obj in enumerate([element,*queries]):
        stack=[(obj, 'element' if i == 0 else f'query/{i-1}')]
        while stack:
            obj, path=stack.pop()
            if isinstance(obj,dict):
                for key, value in obj.items():
                    sub = path + '/' + str(key).replace('~','~0').replace('/','~1')
                    if key in {'links','link','url','href','link_fields','drill_fields','drill_url'}:
                        items.append({'kind':'link_binding','path':sub,'action':'Review template, field bindings and allowed destination.'})
                    stack.append((value,sub))
            elif isinstance(obj,list):
                stack.extend((v,path+'/'+str(n)) for n,v in enumerate(obj))
            elif isinstance(obj,str) and re.search(r'(_user_attributes\b|user_attributes\s*[\[.])', obj):
                items.append({'kind':'attribute_dependent_liquid','path':path,'action':'Use approved persona mapping and verify access under the effective user.'})
    return items


def verify_source_filter(source_expression, target):
    """Qualify only the recognized scalar Looker filter grammar against the typed target."""
    require(isinstance(source_expression,str), 'text_source_filter_required')
    raw=source_expression
    op=target.get('op')
    kind=target.get('type')
    if op in ('is_null','not_null','not_empty'):
        require(raw.upper()=={'is_null':'NULL','not_null':'-NULL','not_empty':'-EMPTY'}[op], 'filter_semantics_changed')
    elif kind=='string' and op=='equals':
        # Punctuation with native expression meaning needs a source-aware parser or independent evidence.
        require(raw==target.get('value') and raw.upper() not in ('NULL','EMPTY') and
                not raw.startswith('-') and re.fullmatch(r"[\w &'./-]+",raw) is not None, 'unsupported_literal_filter')
    elif kind=='string' and op=='in':
        vals=target.get('value')
        require(ids(vals) and vals and raw==','.join(vals) and all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _./-]*',v)
                and v.upper() not in ('NULL','EMPTY') for v in vals),'unsupported_literal_set_filter')
    elif kind=='number' and op in ('gte','lt'):
        pattern = r'>=\s*' if op=='gte' else r'<\s*'
        match=re.fullmatch(pattern+r'([+-]?\d+(?:\.\d+)?)',raw)
        require(match is not None and type(target.get('value')) in (int,float) and Decimal(match[1])==Decimal(str(target['value'])),'filter_semantics_changed')
    elif kind=='boolean' and op=='equals':
        require(type(target.get('value')) is bool and raw.lower() in (('yes','true') if target['value'] else ('no','false')),
                'filter_semantics_changed')
    elif kind=='date' and op in ('before','on_or_after'):
        prefix = 'before ' if op=='before' else 'on or after '
        require(raw.lower()==prefix+str(target.get('value')),'filter_semantics_changed')
    elif kind=='date' and op=='interval':
        require(raw==str(target.get('start'))+' to '+str(target.get('end')),'filter_semantics_changed')
    elif kind=='date' and op=='relative_interval':
        require(re.fullmatch(r'[1-9]\d{0,2} (days?|weeks?|months?|years?)',raw.lower()) is not None and
                isinstance(target.get('anchor_reference'),str) and target['anchor_reference'],'relative_filter_needs_observed_bounds')
    else:
        raise ValueError('looker.parity.unsupported_source_filter')


def fidelity(visual, metadata):
    """Build a per-field handoff for a dashboard builder, with source priority and explicit gaps."""
    require(isinstance(metadata,dict) and set(metadata) in ({'fields','palette_catalog','reference'}, {'fields','palette_catalog','reference','presentation'})
            and isinstance(metadata['reference'],str) and metadata['reference'], 'source_visual_metadata_required')
    mapped=metadata['fields']
    require(isinstance(mapped,dict) and set(visual['column_order'])<=set(mapped), 'column_mapping_incomplete')
    columns=[]; gaps=[]
    for source in visual['column_order']:
        field=mapped[source]
        if visual.get('map_kind') in MAPS and isinstance(field,dict) and field.get('type')=='location':
            for role,name in zip(COORDINATES,coordinate_pair(location_fields(source,field))):
                columns.append({'source':source,'target':name,'label':field['label'],'type':'number',
                                'coordinate':role,'hidden':True,'rules_first_match_wins':[]})
            continue
        require(isinstance(field,dict) and (set(field)=={'target','label','type'} or
                visual.get('map_kind') in MAPS and set(field)=={'target','label','type','role'}
                and field['role'] in ('measure','dimension'))
                and isinstance(field['target'],str) and field['target'] and field['type'] in ('date','timestamp','boolean','string','number'),
                'qualified_target_column_required')
        label=visual['source_headers'][source] if visual['header_origin'][source]=='series_label' else field['label']
        if not isinstance(label,str) or not label:
            gaps.append('source_header_missing:'+source)
        rules=[]
        for rule in visual['conditional_rules']:
            applies=rule['applies_to']
            if applies=='unresolved':
                gaps.append('conditional_field_scope_unknown:'+str(rule['ordinal']))
            elif (applies=='all_numeric' and field['type']=='number') or (applies=='listed' and source in rule['source_rule']['fields']):
                rules.append(rule['source_rule'])
        columns.append({'source':source,'target':field['target'],'label':label,'type':field['type'],
                        'rules_first_match_wins':rules})
    require(len({r['target'] for r in columns})==len(columns),'duplicate_target_column')
    ref=visual['palette']
    palette_id=None
    if isinstance(ref,dict):
        palette_id=ref.get('palette_id')
        if not palette_id and isinstance(ref.get('palette'),dict):
            palette_id=ref['palette'].get('id')
        palette_id=palette_id or ref.get('collection_id')
    direct=visual.get('source_colors')
    if isinstance(direct,str):
        palette_id=direct
    colors=direct if isinstance(direct,list) else metadata['palette_catalog'].get(palette_id) if palette_id else None
    if (ref or direct) and not (isinstance(colors,list) and colors and all(css(x) for x in colors)):
        gaps.append('source_palette_unresolved')
        colors=None
    series=[]
    for name,color in visual['series_colors'].items():
        if not css(color):
            gaps.append('source_series_color_unresolved:'+name)
        else:
            series.append({'source_series':name,'target_field':mapped.get(name,{}).get('target'),'color':color})
    controls=[]
    for key, value in (visual.get('filters') or {}).items():
        field=mapped.get(key,{})
        kind=field.get('type')
        if kind not in ('date','boolean','string','number') or not field.get('target'):
            gaps.append('filter_control_type_or_target_unresolved:'+key)
        controls.append({'source':key,'target':field.get('target'),'source_expression':value,'field_type':kind,
                         'target_control':{'date':'date_or_date_range','boolean':'yes_no',
                                           'string':'text_or_choice','number':'numeric'}.get(kind),
                         'requires_runtime_verification':True})
    return {'columns':columns,'controls':controls,'palette_colors':colors,'series_overrides':series,'table_calculations':visual['table_calculations'],
            'filters':visual['filters'],'source_metadata_reference':metadata['reference'],'gaps':gaps,
            'runtime_render_observed':False}


def pivot_calculation_objects(query, fields):
    source = query.get('dynamic_fields') or []
    if isinstance(source,str):
        source=json.loads(source)
    require(isinstance(source,list) and len(source)<=100,'unsupported_dynamic_fields')
    calcs=[]
    seen=set()
    for row in source:
        require(isinstance(row,dict) and row.get('category','table_calculation')=='table_calculation' and
                query.get('pivots') and not row.get('is_disabled') and
                isinstance(row.get('table_calculation'),str) and row['table_calculation'] not in seen and
                row['table_calculation'] not in fields.values(), 'unsupported_dynamic_field')
        target=pivot_offset(row.get('expression'))
        require(target is not None,'unsupported_table_calculation_expression')
        operand=re.search(r'\$\{([^}]+)\}',target)[1]
        require(operand in fields,'pivot_operand_unmapped')
        offset=int(re.search(r', 0, ([+-]?\d+)\)$', target)[1])
        literal=lambda v:{'type':'literal','value':v,'string_value':str(v)}
        name=row['table_calculation']
        require(re.fullmatch(r'[a-zA-Z_]\w*',name) is not None,'unsupported_table_calculation_name')
        expr={'type':'call','operator':'Omni.OMNI_PIVOT_OFFSET','operands':[
            {'type':'field','field_name':fields[operand]},literal(0),literal(offset)]}
        calcs.append({'calc_name':name,'sql_expression':expr})
        seen.add(name)
    return calcs
