"""Compile source visual intent to an owned Omni v2 PATCH. No network, query edits or publication."""
import copy
import hashlib
import json
import importlib.util
from pathlib import Path
import re


_spec = importlib.util.spec_from_file_location('oaa_custom_chart_rules', Path(__file__).with_name('custom_chart_rules.py'))
CHART_RULES = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CHART_RULES)

PROFILE = 'omni-documents-v2-dashboard.v1'
CARTESIAN = {'column': ('column', 'bar', 'y'), 'bar': ('bar', 'bar', 'x'),
             'line': ('line', 'line', 'y'), 'area': ('area', 'area', 'y'),
             'scatter': ('point', 'point', 'y')}


def check(condition, reason):
    if not condition:
        raise ValueError('dashboard_visual.' + reason)


def write_shape(tile):
    """v2 GET flattens the inner config that PATCH requires under config."""
    tile = copy.deepcopy(tile)
    tile.pop('model_extension_id', None)
    inner = tile.get('visConfig', {}).get('visConfig')
    if isinstance(inner, dict) and 'visType' in inner and 'config' not in inner:
        tile['visConfig']['visConfig'] = {'visType': inner['visType'],
            'config': {key: value for key, value in inner.items() if key != 'visType'}}
    return tile


NATIVE_FAMILIES = {**{k: ('basic', shape[0]) for k, shape in CARTESIAN.items()},
                   'table': ('omni-table','table'), 'grid': ('omni-table','table'),
                   'single_value': ('omni-kpi','kpi'), 'pie': ('basic','pie'), 'donut': ('basic','pie')}
TEXT_TYPES = {'text','text_tile','rich_text','markdown','note','image','button'}
LOOKER_MAPS = {'map','google_map','geo_choropleth'}
STACK_SUFFIX = {'group':'Grouped', 'stack':'Stacked', 'stack_percentage':'StackedPercentage','overlay':''}


def source_binding_id(presentation, binding):
    ids = {op['binding_id'] for op in presentation['operations'] if op.get('binding_id') is not None}
    for row in presentation.get('settings', []):
        parts = row['path'].split('/')
        if len(parts)>3 and parts[1]=='components':
            ids.add(parts[2].replace('~1','/').replace('~0','~'))
    selected = binding.get('binding_id')
    if selected is None:
        check(len(ids)<=1,'choose_the_displayed_source_binding_for_merged_results')
        return next(iter(ids), None)
    check(not ids or selected in ids,'source_renderer_binding_not_found')
    return selected


def source_renderer_inputs(presentation, binding):
    selected = source_binding_id(presentation,binding)
    operations = [op for op in presentation['operations'] if op.get('binding_id') in (None,selected)
                  and all(op.get(k,binding.get(k))==binding.get(k) for k in ('layout_id','placement_id'))]
    settings = {}
    element_types = []
    rich_text = False
    for row in presentation.get('settings',[]):
        path = row['path']
        parts = path.split('/')
        if len(parts)>2 and parts[1]=='components' and parts[2].replace('~1','/').replace('~0','~')!=selected:
            continue
        if row.get('effective') is False:
            continue
        if path == '/element/type':
            element_types.append(row['value'])
        if re.match(r'^/element/(?:rich_content(?:_json)?|body_text(?:_as_html)?|text)(?:/|$)',path):
            rich_text = True
        match = re.fullmatch(r'/(?:components/[^/]+|content)/(?:query|merge|result_maker|element)/vis_config/(.+)',path)
        if not match:
            continue
        suffix = match[1]
        if row.get('reason','').startswith('Conflicting source layers'):
            if suffix == 'type':
                raise ValueError('dashboard_visual.conflicting_source_renderer_evidence')
            continue
        if suffix in settings and settings[suffix][0] != row['value']:
            raise ValueError('dashboard_visual.conflicting_source_renderer_evidence')
        settings[suffix] = (row['value'],path)
    chart_ops = [op for op in operations if op['property']=='chart.type' and op['scope']=='presentation']
    types = [op['value'] for op in chart_ops]
    paths = [p for op in chart_ops for p in op.get('source_paths',[])]
    if 'type' in settings:
        types.append(settings['type'][0])
        paths.append(settings['type'][1])
    if not types:
        types.extend(t for t in element_types if t not in ('vis','visualization','look'))
        if types:
            paths.append('/element/type')
    check(all(isinstance(t,str) and t.strip() for t in types),'invalid_source_renderer_type')
    normalized = {t.removeprefix('looker_') for t in types}
    check(len(normalized)<=1,'conflicting_source_renderer_evidence')
    kind = next(iter(normalized),None)
    if binding.get('query_key') is None:
        check((kind in TEXT_TYPES or kind is None and rich_text) and selected is None and not binding.get('code_chart'),
              'bind_query_presentation_or_supply_source_text_evidence')
        return None, paths, operations, settings
    check(kind and kind not in TEXT_TYPES,'capture_source_visualization_type_and_bind_the_query')
    return kind, sorted(set(paths)), operations, settings


def exception_evidence(need, source, settings, code):
    """Positive evidence is bounded to the selected source component's captured effective configuration."""
    if need == 'gauge' and source == 'gauge' and settings.get('type'):
        return [settings['type'][1]]
    if need == 'progress' and source == 'progress' and settings.get('type'):
        return [p for key,(v,p) in settings.items() if re.fullmatch(r'thresholds/\d+/value',key) and type(v) in (float,int)]
    if need == 'additional_axes' and source in set(CARTESIAN) | {'combo'}:
        axes = {}
        series = set()
        paths = []
        for key, (value,path) in settings.items():
            match = re.fullmatch(r'y_axes/(\d+)/series/\d+/id',key)
            if match and isinstance(value,str) and value:
                if value in series:
                    return []
                series.add(value)
                axes[match[1]] = True
                paths.append(path)
        if len(axes)>2 and code.get('axis_count')==len(axes):
            return sorted(paths)
    if need == 'stacked_panes' and source in CARTESIAN:
        return [p for k,(v,p) in settings.items() if k=='trellis' and v in ('row','column','wrap')]
    if need == 'specialized_scatter' and source == 'scatter':
        return [p for k,(v,p) in settings.items() if re.fullmatch(r'trend_lines/\d+/regression_type',k)
                and v in ('linear','exponential','logarithmic','power','polynomial','moving_average')]
    return []


def _point_template(binding, intent):
    """Bind verified field slots in a copy of a reviewed map. Never modify a query or add a key."""
    example = binding.get('map_example')
    check(isinstance(example,dict) and set(example)-{'reference_fields'}=={'observation_ref','vis_config','paths','sha256'}
          and isinstance(example['observation_ref'],str) and example['observation_ref'].strip()
          and fingerprint({k:v for k,v in example.items() if k not in ('observation_ref','sha256')})==example['sha256'],
          'reviewed_native_map_example_required')
    outer = example['vis_config']
    check(isinstance(outer,dict) and outer.get('chartType')=='map' and isinstance(outer.get('visConfig'),dict),
          'native_map_example_required')
    inner = write_shape({'visConfig':outer})['visConfig']['visConfig']
    cfg = inner.get('config')
    check(set(inner)=={'config','visType'} and inner['visType'] in ('basic','map','omni-map') and
          isinstance(cfg,dict) and cfg.get('configType','map')=='map' and inert_option(cfg) and
          not any(p and str(p[-1]).lower() in ('module','modulecode','moduletext','code','script','manifest','spec',
                                             'vistype','charttype','markdownconfig') for p,_ in CHART_RULES.walk(cfg)),
          'map_example_must_be_passive_native_config')
    paths = example['paths']
    check(isinstance(paths,dict) and set(paths)=={'latitude','longitude','tooltip','color'},'map_example_paths')
    types = binding.get('model_fields')
    check(isinstance(binding.get('model_reference'),str) and binding['model_reference'].strip() and
          isinstance(types,dict) and all(types.get(name)=='number' for name in intent['coordinates'].values()),
          'numeric_model_coordinates_required')
    wanted = {**intent['coordinates'],'tooltip':intent['tooltips'],'color':intent['color']}
    source = example.get('reference_fields',wanted)
    check(isinstance(source,dict) and set(source)==set(paths) and isinstance(source['tooltip'],list)
          and len(source['tooltip'])==len(wanted['tooltip']) and isinstance(source['color'],dict)
          and set(source['color'])==set(wanted['color']), 'map_example_field_shape')
    for roles in (source,wanted):
        refs = [roles['latitude'],roles['longitude'],*roles['tooltip']]
        check(all(isinstance(name,str) and re.fullmatch(r'[A-Za-z_]\w*\.[A-Za-z_]\w*',name) for name in refs)
              and len(set(refs))==len(refs), 'map_example_field_shape')
        if 'field' in roles['color']:
            check(roles['color']['field'] in roles['tooltip'], 'map_color_binding_mismatch')
        else:
            check(re.fullmatch('#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?',str(roles['color'].get('fixed'))),
                  'map_color_binding_mismatch')
    if 'field' in source['color']:
        check(source['tooltip'].index(source['color']['field'])==wanted['tooltip'].index(wanted['color']['field']),
              'map_color_binding_mismatch')
    # Resolve only disjoint, already-existing channels. The reusable form additionally
    # requires role-named keys and refuses stray fields elsewhere in the example.
    terminals = {'latitude':{'latitude','lat'},'longitude':{'longitude','lon','lng'},
                 'tooltip':{'tooltip','tooltips'},'color':{'color','colour'}}
    slots = {}
    for role,path in paths.items():
        check(isinstance(path,list) and 1<=len(path)<=12, 'map_example_paths')
        current = cfg
        for k in path:
            check(isinstance(current,dict) and isinstance(k,str) and k and k in current
                  and k not in ('__proto__','constructor','prototype'),'map_example_paths')
            parent,current = current,current[k]
        check(all(path[:len(p)]!=list(p) and list(p[:len(path)])!=path for p in slots),'map_example_paths')
        if 'reference_fields' in example:
            check(path[-1].lower() in terminals[role], 'map_example_paths')
        slots[tuple(path)] = (role,parent)
    if 'reference_fields' in example:
        check(not any(isinstance(v,str) and re.fullmatch(r'[A-Za-z_]\w*\.[A-Za-z_]\w*',v)
                      and not any(p[:len(slot)]==slot for slot in slots) for p,v in CHART_RULES.walk(cfg)),
              'map_example_unbound_field')
    def channel(value, old, new, reason):
        if value==old:
            return new
        check(isinstance(value,dict) and isinstance(value.get('field'),dict)
              and value['field'].get('name')==old
              and ('reference_fields' not in example or value=={'field':{'name':old}}), reason)
        value['field']['name'] = new
        return value
    for slot,(role,parent) in slots.items():
        key = slot[-1]
        old,new = source[role],wanted[role]
        if role=='tooltip':
            tip = parent[key]
            check(isinstance(tip,list) and len(tip)==len(old), 'map_tooltip_binding_mismatch')
            parent[key] = [channel(v,a,b,'map_tooltip_binding_mismatch') for v,a,b in zip(tip,old,new)]
        elif role=='color':
            if 'fixed' in old:
                check(parent[key]==old['fixed'], 'map_color_binding_mismatch')
                parent[key] = new['fixed']
            else:
                parent[key] = channel(parent[key],old['field'],new['field'],'map_color_binding_mismatch')
        else:
            parent[key] = channel(parent[key],old,new,'map_coordinate_binding_mismatch')
    return inner


def renderer_decision(presentation, binding):
    source, paths, ops, settings = source_renderer_inputs(presentation,binding)
    if source is None:
        return None
    code = binding.get('code_chart')
    check(code is None or isinstance(code,dict),'invalid_custom_renderer_binding')
    decision = {'source_type':source,'source_paths':paths,'custom_exception':None}
    plugins = [op for op in ops if op['property']=='chart.custom_visualization' and op['scope']=='presentation']
    if source in LOOKER_MAPS:
        intents = [op['value'] for op in ops if op['property']=='map.binding' and op['scope']=='presentation']
        check(not plugins and len(intents)==1 and isinstance(intents[0],dict), 'qualify_source_map_settings')
        intent = intents[0]
        fields,tips,hidden = (intent.get(k) for k in ('query_fields','tooltips','hidden_fields'))
        check(all(isinstance(row,list) and all(isinstance(name,str) and name for name in row)
                  and len(set(row))==len(row) for row in (fields,tips,hidden)) and fields
              and set(tips)<=set(fields) and [name for name in fields if name not in tips]==hidden,
              'map_visibility_binding_mismatch')
        decision['map_binding'] = copy.deepcopy(intent)
        if intent.get('kind')=='region':
            return {**decision,'renderer':'omni-table','chart_type':'table',
                    'region_fallback':'region_map_requires_native_example'}
        coords = intent.get('coordinates')
        check(intent.get('kind')=='point' and source!='geo_choropleth' and isinstance(coords,dict)
              and set(coords)=={'latitude','longitude'} and all(name in hidden for name in coords.values())
              and isinstance(intent.get('color'),dict) and set(intent['color']) in ({'field'},{'fixed'}),
              'qualify_source_map_settings')
        inner = _point_template(binding,intent)
        return {**decision,'renderer':inner['visType'],'chart_type':'map','native_map_sha256':fingerprint(inner)}
    if plugins:
        check(len(plugins)==1 and 'type' in settings,'ambiguous_source_plugin')
        registration = plugins[0]['value']
        raw_type, path = settings['type']
        pin = registration.get('registration_sha256') if isinstance(registration,dict) else None
        check(source not in NATIVE_FAMILIES and source not in TEXT_TYPES and
              isinstance(pin,str) and re.fullmatch('[0-9a-f]{64}',pin) and
              registration.get('origin') in ('looker_manifest','looker_admin') and registration.get('registration_id') and
              raw_type==registration.get('source_type') and path in plugins[0]['source_paths'],
              'conflicting_source_plugin_registration')
        check(code and code.get('need')=='source_plugin' and
              code.get('source_registration_sha256')==pin and code.get('renderer')=='omni-custom-vis' and
              all(isinstance(code.get(k),str) and code[k].strip() for k in
                  ('reason','interaction_tradeoff','chart_type')) and
              isinstance(code.get('config'),dict) and code['config'],'bind_reviewed_custom_renderer_for_registered_plugin')
        modules = [v for key,v in CHART_RULES.walk(code['config']) if key and
                   key[-1] in ('module','moduleText','moduleCode','code') and isinstance(v,str)]
        check(len(modules)==1 and modules[0].strip(),'registered_plugin_requires_one_reviewed_omni_custom_vis_module')
        exception = {k:code[k] for k in ('need','reason','interaction_tradeoff')}
        return {'source_type':raw_type,'source_paths':[path],'renderer':code['renderer'],'chart_type':code['chart_type'],
                'custom_exception':{**exception,**registration,'source_paths':[path],
                                    'reviewed_config_sha256':fingerprint(code['config'])}}
    if code and code.get('native_sufficient') is False:
        evidence = exception_evidence(code.get('need'),source,settings,code)
        if evidence:
            selected = CHART_RULES.select_chart(source,code)
            check(selected and code.get('renderer') in CHART_RULES.RENDERERS and
                  isinstance(code.get('chart_type'),str) and code['chart_type'],'qualified_custom_renderer_required')
            return {**decision,'custom_exception':{**selected,'source_paths':evidence},
                    'renderer':code['renderer'],'chart_type':code['chart_type']}
    if source in CARTESIAN:
        axes = {key.split('/')[1] for key,(v,_) in settings.items()
                if re.fullmatch(r'y_axes/\d+/series/\d+/id',key) and isinstance(v,str) and v}
        check(len(axes)<=2,'review_captured_additional_axes_and_bind_a_qualified_renderer')
        check(not exception_evidence('stacked_panes',source,settings,{}),
              'review_captured_trellis_panes_and_bind_a_qualified_renderer')
    check(source in NATIVE_FAMILIES,'qualify_native_renderer_or_supply_captured_custom_feature_for_'+source+
          '__for_a_plugin_pin_its_source_registration_in_custom_visualizations')
    renderer, chart = NATIVE_FAMILIES[source]
    stack_ops = [op['value'] for op in ops if op['property']=='chart.stacking']
    if stack_ops and source in ('area','column','bar'):
        check(len(set(stack_ops))==1 and stack_ops[0] in STACK_SUFFIX,'unresolved_source_stack_mode')
        chart += STACK_SUFFIX[stack_ops[0]]
    for op in ops:
        if source=='single_value' and op['property']=='kpi.comparison':
            decision['comparison_section'] = 'comparison' if op['value']=='value' else 'progress'
        elif source in ('pie','donut') and op['property']=='chart.inner_radius':
            decision['pastry'] = 'pie' if op['value']==0 else 'donut'
    return {**decision,'renderer':renderer,'chart_type':chart}


def prepare_bound_chart(binding, case, query_fields):
    columns = {entry['target']:entry['type'] for entry in case.get('columns', [])}
    if 'model_fields' in binding:
        check(bool(binding.get('model_reference')) and isinstance(binding['model_fields'],dict),
              'code_chart_model_reference_required')
        columns = binding['model_fields']
    check(isinstance(query_fields,list) and all(isinstance(field,str) and field in columns for field in query_fields),
          'code_chart_model_fields_required')
    fields = {field:columns[field] for field in query_fields}
    # Keep source provenance when reviewed model types replace the translated field dictionary.
    for entry in case.get('columns', []):
        field = entry['target']
        if field in fields and entry['type'] in ('date','timestamp'):
            raw = fields[field]
            fields[field] = {**(raw if isinstance(raw,dict) else {'type':raw}), 'looker_type':entry['type']}
    code = binding['code_chart']
    return CHART_RULES.prepare_config(code.get('renderer'),code.get('config'),fields,
                                      source=binding.get('title') or binding['query_key'], looker=True)


def renderer_matches(decision, tile, binding=None, case=None):
    """Check the stored renderer and data-bearing mark/sections, accepting v2 GET or PATCH envelopes."""
    if not decision or not isinstance(tile,dict) or tile.get('type')!='query':
        return False
    vis = tile.get('visConfig')
    if not isinstance(vis,dict) or vis.get('chartType')!=decision['chart_type']:
        return False
    inner = vis.get('visConfig')
    if not isinstance(inner,dict) or inner.get('visType')!=decision['renderer']:
        return False
    cfg = inner.get('config',inner)
    if not isinstance(cfg,dict) or 'config' in inner and set(inner)-{'config','visType'}:
        return False
    if decision['custom_exception']:
        if decision['custom_exception']['need']=='source_plugin':
            if not binding or not isinstance(tile.get('query'),dict):
                return False
            # Reconstruct the reviewed target independently of the live code or its embedded marker.
            try:
                expected = prepare_bound_chart(binding, case or {}, tile['query'].get('fields'))
            except (ValueError,KeyError,TypeError):
                return False
            actual = cfg if 'config' in inner else {k:v for k,v in cfg.items() if k!='visType'}
            return fingerprint(actual)==fingerprint(expected)
        return bool(cfg)
    kind = decision['source_type']
    query = tile.get('query')
    fields = query.get('fields') if isinstance(query,dict) else None
    if not isinstance(fields,list) or not fields:
        return False
    if kind in LOOKER_MAPS:
        intent = decision['map_binding']
        result = tile.get('resultConfig')
        if (fields!=intent['query_fields'] or not isinstance(result,dict) or
                result.get('hiddenColumns')!=intent['hidden_fields']):
            return False
        if decision.get('region_fallback'):
            return not cfg.get('markdownConfig') and not cfg.get('configType')
        actual = write_shape(tile)['visConfig']['visConfig']
        return (tile.get('prefersChart') is True and vis.get('fields')==fields
                and fingerprint(actual)==decision['native_map_sha256'])
    if kind in ('grid','table'):
        return not cfg.get('markdownConfig') and not cfg.get('configType')
    if kind == 'single_value':
        sections = cfg.get('markdownConfig')
        if not isinstance(sections,list) or not all(isinstance(s,dict) and s.get('type') in ('number','comparison','progress') for s in sections):
            return False
        numbers = [s for s in sections if s['type']=='number']
        if len(numbers)!=1 or (decision.get('comparison_section') and
                sum(s['type']==decision['comparison_section'] for s in sections)!=1):
            return False
        for section in sections:
            params = section.get('config')
            if not isinstance(params,dict):
                return False
            roles = ('field',) if section['type']=='number' else ('field','comparison')
            for role in roles:
                val = params.get(role)
                if not isinstance(val,dict) or not isinstance(val.get('field'),dict) or val['field'].get('name') not in fields:
                    return False
        return True
    if kind in CARTESIAN:
        _, mark, dep = CARTESIAN[kind]
        other = 'y' if dep=='x' else 'x'
        series = cfg.get('series')
        return (cfg.get('configType')=='cartesian' and isinstance(cfg.get('mark'),dict)
                and cfg['mark'].get('type')==mark and cfg.get('_dependentAxis')==dep
                and bound_field(cfg.get(other), fields) and isinstance(series,list) and bool(series)
                and all(bound_field(entry,fields) for entry in series))
    if kind in ('pie','donut'):
        return (cfg.get('configType')=='polar' and cfg.get('pastry')==decision.get('pastry',kind) and
                bound_field(cfg.get('theta'),fields) and bound_field(cfg.get('color'),fields))
    return False


def bound_field(channel, fields):
    return isinstance(channel,dict) and isinstance(channel.get('field'),dict) and channel['field'].get('name') in fields


def visual_kind(source_type, binding, fields, tile):
    kind = str(source_type).removeprefix('looker_')
    # Explicit roles are required when the field list alone cannot establish the intended encoding.
    series = binding.get('series_fields', [])
    category = binding.get('category_field')
    check(isinstance(series, list) and len(set(series)) == len(series) and set(series) <= set(fields), 'series_fields')
    if kind in CARTESIAN:
        if not series or category not in fields or category in series:
            return False
        chart, mark, dep = CARTESIAN[kind]
        other = 'y' if dep == 'x' else 'x'
        info = {'configType': 'cartesian', '_dependentAxis': dep, other: {'field': {'name': category}},
                'mark': {'type': mark}, 'color': {}, 'tooltip': [],
                'series': [{'field': {'name': f}, dep+'Axis': dep} for f in series]}
        renderer = 'basic'
    elif kind in ('grid', 'table'):
        chart, renderer, info = 'table', 'omni-table', {}
    elif kind == 'single_value' and len(series) == 1:
        chart, renderer = 'kpi', 'omni-kpi'
        info = {'markdownConfig': [{'type':'number', 'id':'value', 'config':{'field':
            {'row':'_first', 'field':{'name':series[0],'pivotMap':{}},'label':{'value':''}}}}]}
    elif kind in ('pie','donut') and len(series) == 1 and category in fields and category not in series:
        chart, renderer = 'pie', 'basic'
        info = {'configType':'polar','theta':{'field':{'name':series[0]}},
                'color':{'field':{'name':category}},'pastry':'donut' if kind=='donut' else 'pie'}
        if kind=='pie':
            info['innerRadiusPercent']=0
    else:
        return False
    old = tile.get('visConfig', {})
    inner = old.get('visConfig', {})
    # Preserve custom axis settings, table formats and other owned-but-untargeted visual properties.
    if old.get('chartType') == chart and inner.get('visType') == renderer:
        current = inner.get('config', {})
        if info.get('configType') == 'cartesian' and isinstance(current.get('series'), list):
            old_series = {s.get('field', {}).get('name'): s for s in current['series']}
            info['series'] = [{**s, **old_series.get(s['field']['name'], {})} for s in info['series']]
        info = {**current, **{k: v for k,v in info.items() if k not in current or k=='series'}}
        if kind in CARTESIAN:
            info.update(configType='cartesian', _dependentAxis=dep)
            info['mark'] = {**info['mark'], 'type':mark}
            scale = info[other]
            scale['field'] = {**scale.get('field',{}), 'name':category}
        elif kind in ('pie','donut'):
            info.update(configType='polar',pastry=kind)
            for role,name in (('theta',series[0]),('color',category)):
                channel = info.get(role) or {}
                info[role] = {**channel,'field':{**channel.get('field',{}),'name':name}}
    if kind == 'single_value':
        sections = info['markdownConfig']
        # Retain the formatting on an existing native number. A markdown replica cannot supply its data binding.
        number = next((s for s in sections if isinstance(s,dict) and s.get('type')=='number'),None) if isinstance(sections,list) else None
        wanted = {'row':'_first','field':{'name':series[0],'pivotMap':{}},'label':{'value':''}}
        if number is None:
            number = {'id':'value','type':'number','config':{'field':wanted}}
        else:
            old_ref = number.get('config',{}).get('field')
            ref = old_ref if isinstance(old_ref,dict) and old_ref.get('field',{}).get('name')==series[0] else wanted
            number = {**number,'config':{**number.get('config',{}),'field':ref}}
        info['markdownConfig'] = [number]
    auto = binding.get('automatic_vis', kind in CARTESIAN)
    check(type(auto) is bool, 'automatic_vis_boolean_required')
    if auto and info.get('configType')=='cartesian':
        for entry in info['series']:
            entry.pop('manual',None)
    tile.update(automaticVis=auto, prefersChart=chart != 'table', visConfig={**old, 'chartType':chart,
        'fields':list(fields), 'version':old.get('version',0), 'visConfig':{'visType':renderer,'config':info}})
    return True


def table_formatters(rules, fields):
    result = []
    for rule in rules:
        kind = rule.get('type')
        targets = rule.get('fields')
        if not isinstance(targets,list) or not set(targets) <= set(fields):
            return None
        if not targets:
            continue
        if kind in ('greater than','less than','greater_than','less_than','between'):
            # The native "between" form is renderer-dependent and requires an observed profile.
            if kind=='between' or type(rule.get('value')) not in (int,float):
                return None
            known={'fields','type','value','background_color','font_color','bold','italic','name'}
            if set(rule)-known:
                return None
            fmt = {}
            for k,target_key in (('background_color','backgroundColor'),('font_color','color')):
                if rule.get(k):
                    if not re.fullmatch('#[0-9a-fA-F]{6}',rule[k]):
                        return None
                    fmt[target_key]=rule[k]
            if rule.get('bold') is True:
                fmt['fontWeight']='bold'
            if rule.get('italic') is True:
                fmt['fontStyle']='italic'
            if not fmt:
                return None
            model={'type':'single', 'rule':{'type':kind.replace('_','-').replace(' ','-'),
                   'value':rule['value'],'valueType':'number'}, 'format':fmt}
        else:
            # Native gradient domain/stops depend on the renderer. See observed_option.
            return None
        for field in targets:
            result.append({**model,'id':'conditional-'+str(len(result)+1),
                           'selection':{'type':'field','field':field,'target':field}})
    return result


def kpi_comparison(config, fields, binding, style):
    metric = binding.get('series_fields',[])
    other = binding.get('comparison_field')
    if len(metric)!=1 or metric[0] not in fields or other not in fields or other==metric[0]:
        return False
    def named(field, label):
        return {'row':'_first','field':{'name':field,'pivotMap':{}},'label':{'value':label}}
    section_type = 'comparison' if style=='value' else 'progress'
    if style not in ('value','progress','progress_percentage'):
        return False
    sections = config['markdownConfig']
    comparison = {'field':named(metric[0],''),'comparison':named(other,binding.get('comparison_label','')),
                  'comparisonType':'percent' if style=='progress_percentage' else 'number'}
    if section_type == 'progress':
        comparison['type']='bar'
    existing = [i for i,s in enumerate(sections) if s.get('type') in ('progress','comparison')]
    if len(existing)>1:
        return False
    if existing:
        item = sections[existing[0]]
        item.update(type=section_type,config={**(item.get('config',{}) if item['type']==section_type else {}),**comparison})
    else:
        ids={s.get('id') for s in sections}
        if 'visual-comparison' in ids:
            return False
        sections.append({'id':'visual-comparison','type':section_type,'config':comparison})
    return True


def set_option(tile, binding, prop, value):
    fields = tile['query']['fields']
    vis = tile.get('visConfig', {})
    renderer = vis.get('visConfig', {}).get('visType')
    config = vis.get('visConfig', {}).get('config', {})
    if prop == 'chart.type':
        return visual_kind(value, binding, fields, tile)
    if prop in ('table.hidden_fields', 'table.column_order') and isinstance(value,list) and set(value) <= set(fields):
        key = 'hiddenColumns' if prop == 'table.hidden_fields' else 'columnOrder'
        tile.setdefault('resultConfig', {})[key] = value
        return True
    if prop == 'table.size_to_fit' and renderer == 'omni-table' and type(value) is bool:
        config['tableType'] = 'stretch' if value else 'spreadsheet'
        return True
    if prop == 'table.conditional_formatting' and renderer == 'omni-table' and isinstance(value,list):
        rules = table_formatters(value, fields)
        if rules is None:
            return False
        config['conditionalFormatters']=rules
        return True
    if prop == 'table.text_formats' and renderer=='omni-table' and isinstance(value,dict):
        if not set(value)<=set(fields) or any(not isinstance(v,dict) or set(v)!={'align'} or v['align'] not in
                ('left','center','right') for v in value.values()):
            return False
        for field,style in value.items():
            config.setdefault('columnFormats',{}).setdefault(field,{})['align']=style['align']
        return True
    if renderer=='omni-kpi':
        if prop=='kpi.comparison':
            return kpi_comparison(config,fields,binding,value)
        if prop=='kpi.source_font_size' and type(value) in (int,float) and value>0:
            config.update(dynamicFontSize=True,fontKPISize=value)
            return True
    if prop=='chart.inner_radius' and config.get('configType')=='polar' and type(value) in (int,float) and 0<=value<=100:
        config.update(pastry='pie' if value==0 else 'donut',innerRadiusPercent=value)
        return True
    if prop == 'kpi.title' and renderer == 'omni-kpi' and isinstance(value,str):
        sections = [s for s in config.get('markdownConfig',[]) if s.get('type')=='number']
        if len(sections) != 1:
            return False
        sections[0]['config']['field']['label'] = {'value':value}
        return True
    if config.get('configType') != 'cartesian':
        return False
    match = re.fullmatch(r'axis\.(x2?|y2?)\.(title|grid|sort|date_format|ticks_visible|labels_visible)',prop)
    if match:
        axis_name, setting = match.groups()
        if setting == 'sort' and (not isinstance(value,dict) or value.get('field') not in fields or
                value.get('order') not in ('ascending', 'descending')):
            return False
        if setting in ('title','date_format') and not isinstance(value,str) or setting == 'grid' and type(value) is not bool:
            return False
        axis = config.setdefault(axis_name, {}).setdefault('axis', {})
        if setting == 'title':
            axis.setdefault('title', {})['value'] = value
        elif setting == 'grid':
            axis.setdefault('grid', {})['enabled'] = value
        elif setting == 'sort':
            axis['sort'] = value
        elif setting in ('labels_visible','ticks_visible'):
            if type(value) is not bool:
                return False
            axis['showLabels' if setting=='labels_visible' else 'showTicks']=value
        else:
            # Numeric / named / Excel style formats are not interchangeable with d3 time format strings.
            if '%' not in value:
                return False
            axis.setdefault('label', {}).setdefault('format', {})['format'] = value
        return True
    series = config.get('series', [])
    names = [s['field']['name'] for s in series]
    if prop in ('chart.stack_total_labels','series.labels_visible') and type(value) is bool:
        if not series:
            return False
        for item in series:
            item.setdefault('totals' if prop=='chart.stack_total_labels' else 'dataLabel',{})['enabled']=value
        return True
    if prop=='series.axes' and isinstance(value,list):
        dep=config['_dependentAxis']
        positions={'left':'y','right':'y2'} if dep=='y' else {'bottom':'x','top':'x2'}
        used=set()
        for info in value:
            axis=positions.get(info.get('side'))
            names_requested=info.get('series',[])
            if not axis or not set(names_requested)<=set(names) or set(names_requested)&used:
                return False
            used.update(names_requested)
            axis_info=config.setdefault(axis,{}).setdefault('axis',{})
            if info.get('title') is not None:
                axis_info.setdefault('title',{})['value']=info['title']
            if type(info.get('show_labels')) is bool:
                axis_info['showLabels']=info['show_labels']
            for item in series:
                if item['field']['name'] in names_requested:
                    item[dep+'Axis']=axis
        return True
    if prop=='series.order' and isinstance(value,list) and binding.get('category_field') in value:
        value=[f for f in value if f!=binding['category_field']]
    if prop == 'series.order' and isinstance(value,list) and len(value)==len(names) and set(value)==set(names):
        config['series'] = [series[names.index(field)] for field in value]
        return True
    if prop == 'series.hidden' and isinstance(value,list) and set(value)<=set(fields) and binding.get('category_field') not in value:
        config['series'] = [s for s in series if s['field']['name'] not in value]
        config['tooltip'] = [t for t in config.get('tooltip',[]) if t.get('field', {}).get('name') not in value]
        vis['fields'] = [f for f in vis['fields'] if f not in value]
        return bool(config['series'])
    if prop == 'series.colors' and isinstance(value,dict) and all(re.fullmatch('#[0-9a-fA-F]{6}',str(c)) for c in value.values()):
        unknown = set(value)-set(names)
        if unknown and not config.get('color',{}).get('field'):
            return False
        for item in series:
            name = item['field']['name']
            if name in value:
                item.setdefault('mark', {})['_mark_color'] = value[name]
        if unknown:
            config['color'].setdefault('values', {}).update({k:value[k] for k in unknown})
        return True
    if prop == 'field.labels' and isinstance(value,dict) and set(value) <= set(names):
        for item in series:
            if item['field']['name'] in value:
                item['title'] = {'value':value[item['field']['name']]}
        return True
    if prop == 'chart.palette' and isinstance(value,list) and value and all(re.fullmatch('#[0-9a-fA-F]{6}',str(c)) for c in value):
        config.setdefault('color', {}).update(_scheme='custom', range=value)
        return True
    if prop == 'chart.stacking' and value in ('group','stack','stack_percentage','overlay'):
        chart = vis.get('chartType')
        if chart not in ('bar','column','area') or value=='group' and chart=='area':
            return False
        pivot = binding.get('pivot_field')
        if pivot is not None and pivot not in (tile['query'].get('pivots') or []):
            return False
        config.setdefault('color', {})['_stack'] = value
        if pivot:
            config['color']['field'] = {'name':pivot}
        config.setdefault('behaviors',{})['stackMultiMark'] = value.startswith('stack')
        vis['chartType'] = chart + {'overlay':'','group':'Grouped','stack':'Stacked','stack_percentage':'StackedPercentage'}[value]
        return True
    return False


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


# Qualify destination-specific properties against an exact, previously observed display setting in
# this named draft. Only settings under a rule's narrow display subtree are transferable.
PROFILE_BRANCHES = {
    'CH-15':{'legend','color','legendTitle'},
    'CH-4':{'x','y'}, 'CH-5':{'color','series'}, 'CH-7':{'x','y'}, 'CH-8':{'x','y','mark','size'},
    'CH-9':{'color','behaviors'}, 'CH-10':{'series'}, 'CH-12':{'color'}, 'CH-13':{'pastry','innerRadiusPercent','dataLabelPercentage'},
    'TB-1':{'columnFormats'}, 'TB-3':{'tableType'}, 'TB-4':{'conditionalFormatters'}, 'TB-5':{'columnFormats','headerFormat'},
    'TB-6':{'showTotals'}, 'TB-7':{'tableType'}, 'TB-8':{'columnFormats'},
    'KP-2':{'markdownConfig'}, 'KP-3':{'markdownConfig'}, 'KP-4':{'markdownConfig'},
    'FM-1':{'columnFormats','x','y','markdownConfig'}, 'FM-2':{'columnFormats','x','y'}, 'FM-3':{'columnFormats','series'}
}


def inert_option(value):
    if isinstance(value, dict):
        blocked={'query','sql','usereditedsql','html','markdown','url','href','expression','expr','filter','filters','data'}
        return all(str(k).lower() not in blocked and inert_option(v) for k,v in value.items())
    if isinstance(value, list):
        return all(inert_option(v) for v in value)
    if isinstance(value, str):
        return not re.search(r'://|[<>]|\{\{|(?:javascript|data|vbscript)\s*:',value,re.I)
    return value is None or type(value) in (bool,int,float)


def native_fields_match(op, native_fields, case):
    """Presentation ops already carry reviewed Topic IDs. Check every typed field operand before qualification."""
    prop, value = op['property'], op.get('value')
    fields=set(native_fields)
    if prop == 'series.colors':
        # Literal pivot values can look exactly like field IDs. Only typed source evidence distinguishes them.
        captured = case.get('series_overrides',[])
        field_keys = {r['target_field'] for r in captured if r.get('target_field') is not None}
        literals = {r['source_series'] for r in captured if r.get('target_field') is None}
        return (isinstance(value,dict) and not set(value) & literals & (fields | field_keys)
                and not (set(value) & field_keys)-fields and set(value)<=fields | literals)
    if prop in ('table.column_order','table.hidden_fields','series.order','series.hidden'):
        return isinstance(value,list) and set(value)<=fields
    if prop in ('field.labels','field.colors','field.progress','field.number_formats','field.date_formats',
                'table.text_formats','table.cell_bars'):
        return isinstance(value,dict) and set(value)<=fields
    if re.fullmatch(r'axis\.[xy]2?\.(sort|date_mode)',prop):
        return isinstance(value,dict) and value.get('field') in fields
    if prop == 'series.axes':
        return isinstance(value,list) and all(isinstance(r,dict) and isinstance(r.get('series'),list)
                                              and set(r['series'])<=fields for r in value)
    if prop == 'table.conditional_formatting':
        return isinstance(value,list) and all(isinstance(r,dict) and isinstance(r.get('fields'),list)
                                              and set(r['fields'])<=fields for r in value)
    return True


def observed_option(tile, op, binding, state, owned):
    """Recover a known-good renderer-specific option without copying a reference query, data or markup."""
    matches = [q for q in binding.get('qualifications',[]) if q['rule_id']==op['rule_id'] and
               q['property']==op['property'] and q['value_sha256']==fingerprint(op['value'])]
    if not matches:
        return False
    check(len(matches)==1 and op['rule_id'] in PROFILE_BRANCHES, 'ambiguous_option_qualification')
    q = matches[0]
    check(q['reference_key'] in owned and q.get('observation_ref') and isinstance(q['paths'],list) and 0<len(q['paths'])<=64,
          'unqualified_reference')
    reference = state['queryPresentations']['data'][q['reference_key']]
    check(fingerprint(reference)==q['reference_tile_sha256'] and reference.get('query',{}).get('fields')==tile['query']['fields'],
          'reference_tile_or_fields_changed')
    original = write_shape(reference).get('visConfig',{})
    current = tile.get('visConfig',{})
    check(original.get('chartType')==current.get('chartType') and
          original['visConfig']['visType']==current['visConfig']['visType'],'reference_renderer_differs')
    for path in q['paths']:
        check(isinstance(path,list) and 1<=len(path)<=12 and all(isinstance(k,str) and k for k in path)
              and path[0] in PROFILE_BRANCHES[op['rule_id']], 'qualified_option_outside_rule')
        src = original['visConfig']['config']
        dst = current['visConfig']['config']
        for k in path[:-1]:
            src = src[k]
            dst = dst.setdefault(k,{})
            check(isinstance(src,dict) and isinstance(dst,dict),'qualified_option_shape')
        value = src[path[-1]]
        if op['rule_id']=='CH-15':
            check(op['property']=='chart.legend_title' and len(q['paths'])==1
                  and path in (['legendTitle'],['legend','title'],['color','legend','title'],
                               ['color','legendTitle'],['legend','title','value'],['color','legend','title','value'])
                  and isinstance(value,str) and value==op['value'], 'unqualified_legend_title')
        check(inert_option(value),'qualified_option_not_passive')
        dst[path[-1]] = copy.deepcopy(value)
    return True


def change_container(node, prop, value, binding, owned_keys):
    key = binding['query_key']
    if prop == 'tile.note':
        # Fill one expressly owned native text slot. Never expand hover-only
        # content or replace an existing analyst note.
        slot = binding.get('note_container_key')
        if not key or not slot or slot not in owned_keys or not isinstance(value,dict):
            return False
        content = value.get('text')
        placement = value.get('display')
        if (placement not in ('above','below') or value.get('state') not in (None,'expanded')
                or not isinstance(content,str) or not content.strip() or not inert_option(content)
                or re.search(r'(?<!\\)[\[\]{}]|\x00',content)):
            return False
        children = node.get('children',[])
        slots = [v for v in children if v.get('instanceKey') == slot]
        if (len(slots)!=1 or slots[0].get('type')!='inline-text'
                or slots[0].get('content') not in (None,'',content)
                or children[0 if placement=='above' else -1] is not slots[0]):
            return False
        slots[0]['content'] = content
        return True
    if prop == 'tile.title_visible' and value is False and key is None and node.get('type')=='inline-text':
        return True
    if prop == 'tile.title_visible' and type(value) is bool and key:
        children = node.get('children', [])
        titles = [v for v in children if v.get('id') == key and v.get('as') == 'metadata' and v.get('format') == 'name']
        if value == bool(titles):
            return True
        if value and binding.get('title_container_key') in owned_keys:
            children.insert(0,{'instanceKey':binding['title_container_key'],'type':'query','as':'metadata','format':'name','id':key})
            return True
        if not value and all(v.get('instanceKey') in owned_keys for v in titles):
            node['children'] = [v for v in children if v not in titles]
            return True
        return False
    if prop == 'text.markdown' and isinstance(value,str) and node.get('type') == 'inline-text' and key is None:
        # Source text must not become an executable Omni template or active HTML.
        if '{{' in value or '<' in value or re.search(r'(?:javascript|data|vbscript)\s*:',value,re.I):
            return False
        node['content'] = value
        return True
    return False


def compile_visual(fidelity, bindings, ownership, state, nodes, *, protected_query_keys=()):
    check(fidelity.get('schema_version') == 'looker-dashboard-fidelity.v1' and
          bindings.get('schema_version') == 'dashboard-native-bindings.v1' and
          fidelity.get('dashboard_id') == bindings.get('dashboard_id') and
          bindings.get('capture_sha256') == fidelity.get('capture_sha256') and
          re.fullmatch('[0-9a-f]{64}',str(fidelity.get('capture_sha256',''))), 'source_binding')
    crosswalk = {}
    for b in bindings['placements']:
        key = (b['element_id'],b['layout_id'],b['placement_id'])
        check(key not in crosswalk, 'duplicate_source_placement')
        crosswalk[key] = b
    check(bool(crosswalk),'empty_placements')
    updates, notes, semantic, seen, target_nodes = {}, [], [], set(), set()
    generated, code_reasons, decisions = {}, {}, []
    containers = copy.deepcopy(state.get('containers',[]))
    container_nodes = nodes(containers)
    for asset in fidelity['assets']:
        presentation = asset['visual_parity']
        check(presentation['schema_version']=='looker-visual-presentation.v1','source_schema')
        for p in presentation['placements']:
            source = (asset['element_id'],p['layout_id'],p['placement_id'])
            check(source in crosswalk and source not in seen,'unbound_source_placement')
            seen.add(source)
            binding = crosswalk[source]
            query_key, container_key = binding['query_key'], binding['container_key']
            check(container_key in container_nodes and container_key in ownership['container_keys']
                  and container_key not in target_nodes, 'unowned_or_reused_container')
            target_nodes.add(container_key)
            node = container_nodes[container_key]
            if query_key is None:
                check(node.get('type')=='inline-text','text_binding_required')
                old_tile, tile = None, None
            else:
                check(query_key in ownership['query_keys'] and node.get('metadata',{}).get('attachedQueryKey')==query_key,
                      'wrong_query_placement')
                old_tile = state['queryPresentations']['data'][query_key]
                if query_key in protected_query_keys:
                    notes.append({'placement':list(source), 'query_key':query_key, 'result':'externally_managed_preserved'})
                    continue
                check(old_tile.get('type')=='query','structured_tile_required')
                tile = write_shape(old_tile)
            # Multiple result queries retain separate evidence. The effective displayed query must be explicit.
            decision = renderer_decision(presentation,binding)
            if decision is not None:
                decisions.append({'placement':list(source),'query_key':query_key,**decision})
            component = source_binding_id(presentation,binding)
            binding = {**binding,'binding_id':component}
            case = next((c for c in asset.get('cases',[]) if c.get('binding_id') == component), {})
            code = binding.get('code_chart')
            selected = decision and decision['custom_exception']
            if decision and 'map_binding' in decision:
                intent = decision['map_binding']
                fields = tile['query']['fields']
                check(fields==intent['query_fields'],'prepare_map_query_fields_before_visual_freeze')
                if decision.get('region_fallback'):
                    visual_kind('table',{},fields,tile)
                    notes.append({'placement':list(source),'query_key':query_key,'result':'requires_review',
                                  'reason':decision['region_fallback']})
                else:
                    tile.update(automaticVis=False,prefersChart=True,visConfig={
                        'chartType':'map','fields':list(fields),'visConfig':_point_template(binding,intent)})
                tile.setdefault('resultConfig',{})['hiddenColumns'] = list(intent['hidden_fields'])
            elif decision and not selected:
                check(visual_kind(decision['source_type'],binding,tile['query']['fields'],tile),
                      'native_chart_requires_reviewed_series_fields_and_category_field_for_'+decision['source_type'])
            if selected:
                query_fields = tile['query']['fields']
                renderer = code['renderer']
                envelope = prepare_bound_chart(binding, case, query_fields)
                tile.update(automaticVis=False, prefersChart=True)
                tile['visConfig'] = {**tile.get('visConfig',{}), 'chartType':code['chart_type'], 'fields':list(query_fields),
                                     'visConfig':{'visType':renderer,'config':envelope}}
                generated[query_key] = CHART_RULES.verified_marker(renderer,envelope)
                code_reasons[query_key] = {**selected,'helper_version':CHART_RULES.HELPER_VERSION,
                    'legend_behavior':'Verify code-chart legend actions and provide a visible control when interaction is required.',
                    'pivot_input':'long'}
            for handoff in presentation.get('handoffs', []):
                entry = {'placement':list(source), 'rule_id':handoff['rule_id'], 'reason':handoff['reason'],
                         'source_paths':handoff['source_paths']}
                if handoff['scope'] in ('semantic','interaction'):
                    semantic.append(entry)
                else:
                    notes.append({**entry,'result':'requires_review'})
            ops = sorted(presentation['operations'], key=lambda op:op['property']!='chart.type')
            for op in ops:
                if ('layout_id' in op and op['layout_id'] != p['layout_id'] or
                        'placement_id' in op and op['placement_id'] != p['placement_id']):
                    continue
                entry = {'placement':list(source),'rule_id':op['rule_id'],'property':op['property'],
                         'source_paths':op.get('source_paths',[])}
                if (op['scope']=='container' and 'placement_id' not in op and any(
                        local.get('placement_id')==p['placement_id'] and local.get('layout_id')==p['layout_id']
                        and local['property']==op['property'] for local in ops)):
                    notes.append({**entry,'result':'superseded_by_placement'})
                    continue
                if op['scope'] in ('semantic','interaction'):
                    semantic.append(entry)
                    continue
                # A merged source has several component queries, each with distinct fields and settings.
                # Only reviewed output bindings can author its single destination presentation.
                if op.get('binding_id') is not None and op['binding_id'] != binding.get('binding_id'):
                    notes.append({**entry,'result':'component_requires_reconciliation'})
                    continue
                value = op.get('value')
                if op['scope'] == 'container':
                    applied = change_container(node,op['property'],value,binding,ownership['container_keys'])
                elif op['property'] in ('chart.type','chart.custom_visualization','map.binding') and op['scope']=='presentation':
                    applied = bool(decision) and not decision.get('region_fallback')
                elif selected and op['scope']=='presentation':
                    notes.append({**entry,'result':'requires_review','reason':'Verify this setting in the custom renderer.'})
                    continue
                elif tile is not None and op['scope']=='presentation':
                    if not native_fields_match(op,tile['query']['fields'],case):
                        notes.append({**entry,'result':'requires_review','reason':'Source field or pivot identity is unresolved in this saved query.'})
                        continue
                    attempt = copy.deepcopy(tile)
                    applied = set_option(attempt,binding,op['property'],value)
                    if not applied:
                        attempt = copy.deepcopy(tile)
                        applied = observed_option(attempt,op,binding,state,ownership['query_keys'])
                    if op['property']=='kpi.comparison' and value in ('progress','progress_percentage','value'):
                        check(applied,'native_kpi_comparison_requires_a_distinct_reviewed_comparison_field')
                    if applied:
                        tile = attempt
                else:
                    applied = False
                notes.append({**entry,'result':'compiled' if applied else 'requires_review'})
            if tile is not None:
                check(renderer_matches(decision,tile,binding,case),'native_renderer_or_source_binding_mismatch_for_'+decision['source_type'])
                if query_key in updates:
                    check(updates[query_key]==tile,'shared_query_conflicting_placement_styles')
                updates[query_key] = tile
    check(seen == set(crosswalk),'unexpected_source_binding')
    data = state['queryPresentations']['data']
    changes = {key:value for key,value in updates.items() if fingerprint(value) != fingerprint(write_shape(data[key]))}
    def verify_placement(value, bound_key=None):
        if isinstance(value, dict):
            placement = value.get('instanceKey')
            if placement in target_nodes:
                bound_key = container_nodes[placement].get('metadata',{}).get('attachedQueryKey')
            attached = value.get('metadata',{}).get('attachedQueryKey')
            if attached in changes:
                check(placement in target_nodes, 'shared_query_has_unreviewed_placement')
            if value.get('as') in ('metadata','chart','table') and value.get('id') in changes:
                check(value['id']==bound_key, 'shared_query_has_unreviewed_placement')
            for child in value.values():
                verify_placement(child, bound_key)
        elif isinstance(value, list):
            for child in value:
                verify_placement(child, bound_key)
    verify_placement(containers)
    for tile in data.values():
        if tile.get('type')=='linked' and tile.get('sourceQueryPresentationKey') in changes:
            check(False, 'shared_query_has_linked_presentation')
    payload = {'queryPresentations':{'data':changes}} if changes else {}
    if containers != state.get('containers',[]):
        payload['containers'] = containers
    return payload, {'profile':PROFILE, 'operations':notes,'requires_semantic_or_behavioral_review':semantic,
                     'native_render_verified':False, 'generated_custom_keys':sorted(generated), 'code_chart_reasons':code_reasons,'renderer_decisions':decisions}


def protected_containers(value, owned, keys):
    """Keep exact content and order except for the compiler's two owned layout edits."""
    if isinstance(value, list):
        return [protected_containers(child, owned, keys) for child in value]
    if not isinstance(value, dict):
        return value
    key = value.get('instanceKey')
    if key is not None:
        check(isinstance(key,str) and key not in keys, 'duplicate_container')
        keys.add(key)
    result = dict(value)
    if key in owned:
        if value.get('type') == 'inline-text' and isinstance(value.get('content'),str):
            result['content'] = None
        query_key = value.get('metadata',{}).get('attachedQueryKey')
        if isinstance(query_key,str) and isinstance(value.get('children'),list):
            children = []
            for child in value['children']:
                if (isinstance(child,dict) and child.get('instanceKey') in owned and child.get('id') == query_key
                        and child.get('as') == 'metadata' and child.get('format') == 'name'
                        and child.get('type','query') == 'query' and set(child) <= {'instanceKey','type','id','as','format'}):
                    check(child['instanceKey'] not in keys, 'duplicate_title')
                    keys.add(child['instanceKey'])
                    continue
                children.append(child)
            result['children'] = children
    return {field:protected_containers(child,owned,keys) for field,child in result.items()}


def published_matches(baseline, payload, observed, ownership):
    """Compare a frozen cosmetic PATCH against complete published v2 states, also for no-op rebuilds."""
    try:
        if not all(isinstance(v,dict) for v in (baseline,payload,observed,ownership)):
            return False
        if set(payload)-{'queryPresentations','containers'} or not isinstance(baseline['queryPresentations']['data'],dict):
            return False
        expected, actual = copy.deepcopy(baseline), copy.deepcopy(observed)
        if 'queryPresentations' in payload:
            section = payload['queryPresentations']
            if not isinstance(section,dict) or set(section) != {'data'} or not isinstance(section['data'],dict):
                return False
            for key,tile in section['data'].items():
                if key not in ownership['query_keys'] or not isinstance(tile,dict) or tile.get('type')!='query':
                    return False
                before_tile = baseline['queryPresentations']['data'][key]
                old, new = write_shape(before_tile), write_shape(tile)
                # The compiler writes only these presentation properties. Preserve other result options
                # and all Topic, query, access, model and future fields byte-for-byte in canonical JSON.
                for t in (old,new):
                    for option in ('visConfig','automaticVis','prefersChart'):
                        t.pop(option,None)
                    if 'resultConfig' in t:
                        result = t.pop('resultConfig')
                        rest = {k:v for k,v in result.items() if k not in ('hiddenColumns','columnOrder')}
                        if rest:
                            t['resultConfig']=rest
                if fingerprint(old)!=fingerprint(new) or 'model_extension_id' in tile:
                    return False
                observed_tile = actual['queryPresentations']['data'][key]
                if (before_tile.get('model_extension_id') is not None and 'model_extension_id' in observed_tile
                        and fingerprint(before_tile['model_extension_id']) != fingerprint(observed_tile['model_extension_id'])):
                    return False
                expected['queryPresentations']['data'][key] = write_shape(tile)
                actual['queryPresentations']['data'][key] = write_shape(observed_tile)
        if 'containers' in payload:
            keys = ownership['container_keys']
            before = protected_containers(baseline['containers'],keys,set())
            after = protected_containers(payload['containers'],keys,set())
            if fingerprint(before) != fingerprint(after):
                return False
            expected['containers'] = payload['containers']
        return fingerprint(expected) == fingerprint(actual)
    except (KeyError, TypeError, AttributeError, ValueError):
        return False
