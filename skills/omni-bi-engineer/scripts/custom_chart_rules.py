"""Typed date handling, code-chart selection and source-only checks. Never executes chart input."""
import copy
import hashlib
import importlib.util
from functools import lru_cache
import json
import re
from pathlib import Path

HELPER_VERSION = '1.0.0'
RENDERERS = {'vegalite', 'omni-custom-vis'}
JS_HELPERS = Path(__file__).with_name('custom_chart_dates.js').read_text(encoding='utf-8')
NEEDS = {'additional_axes', 'stacked_panes', 'gauge', 'progress', 'specialized_scatter'}


@lru_cache(maxsize=1)
def looker_rules():
    spec = importlib.util.spec_from_file_location('oaa_looker_chart_rules', Path(__file__).with_name('custom_chart_looker.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def stamp_config(config):
    result = copy.deepcopy(config)
    metadata = result.setdefault('usermeta', {})
    if not isinstance(metadata,dict):
        raise ValueError('custom_chart.invalid_usermeta')
    marker = {'generator': 'omni-artifact-accelerator', 'helper_version': HELPER_VERSION}
    metadata['oaa'] = marker
    marker['sha256'] = fingerprint(result)
    return result


def verified_marker(renderer, definition):
    if renderer not in RENDERERS or not isinstance(definition, dict):
        return None
    meta = definition.get('usermeta')
    marker = meta.get('oaa') if isinstance(meta, dict) else None
    if not isinstance(marker, dict) or marker.get('generator') != 'omni-artifact-accelerator':
        return None
    if not isinstance(marker.get('helper_version'), str) or not marker['helper_version']:
        return None
    value = copy.deepcopy(definition)
    expected = value['usermeta']['oaa'].pop('sha256', None)
    return dict(marker) if expected == fingerprint(value) else None


def field_type(value):
    if isinstance(value, dict):
        if str(value.get('timeframe', '')).lower().strip('[]') == 'date':
            return 'date'
        value = value.get('column_type') or value.get('datatype') or value.get('type')
    value = str(value or '').lower().strip()
    if value in ('date', 'calendar_date'):
        return 'date'
    if value in ('timestamp', 'datetime', 'timestamptz') or value.startswith(('timestamp_', 'timestamp ')):
        return 'timestamp'
    if value in ('string','text','varchar','character varying','number','integer','bigint','int','float','double',
                 'float64','int64','decimal','numeric','boolean','bool','yesno','duration','time','geography'):
        return value
    return 'unknown'


def datum(field):
    return 'datum[' + json.dumps(field) + ']'


def vega_local_date(expr):
    """An expression returning a typed local Date; guard missing, rolled, and non-midnight inputs."""
    iso = f'toDate({expr} + "T00:00:00Z")'
    valid_iso = (f'isString({expr}) && test(regexp("^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$"), {expr})'
                 f' && isValid(toNumber({iso})) && utcFormat({iso}, "%Y-%m-%d") === {expr}')
    day = f'(isString({expr}) ? {iso} : toDate({expr}))'
    valid_numeric = (f'(isDate({expr}) || isNumber({expr})) && isValid(toNumber({expr}))'
                     f' && toNumber({expr}) % 86400000 === 0')
    # ECMAScript local datetime constructors give years 0..99 a 1900 offset.
    # Shift by a full Gregorian cycle before restoring those years.
    year = f'utcyear({day})'
    local = f'datetime({year}, utcmonth({day}), utcdate({day}))'
    early = f'timeOffset("year", datetime({year} + 400, utcmonth({day}), utcdate({day})), -400)'
    return f'(({valid_iso}) || ({valid_numeric})) ? ({year} >= 0 && {year} < 100 ? {early} : {local}) : null'


def vega_timestamp(expr):
    prefix = f'substring({expr}, 0, 10)'
    qualified = (f'isString({expr}) && test(regexp("^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T[0-9]{{2}}:[0-9]{{2}}'
                 f'(:[0-9]{{2}}([.][0-9]+)?)?(Z|[+-][0-9]{{2}}:[0-9]{{2}})$"), {expr})'
                 f' && utcFormat(toDate({prefix} + "T00:00:00Z"), "%Y-%m-%d") === {prefix}')
    return f'(({qualified}) || isDate({expr}) || isNumber({expr})) && isValid(toNumber(toDate({expr}))) ? toDate({expr}) : null'


def fold_fields(fields, occupied=()):
    """Vega's fold interprets dots as object paths. Alias physical names without collisions first."""
    used = set(fields) | set(occupied)
    transforms, aliases = [], {}
    i = 0
    for field in fields:
        while f's{i}' in used:
            i += 1
        alias = f's{i}'
        aliases[field] = alias
        used.add(alias)
        transforms.append({'calculate': datum(field), 'as': alias})
    return transforms, aliases


def rotated_title(text, angle):
    if not isinstance(text, str) or type(angle) not in (int, float):
        raise ValueError('custom_chart.invalid_axis_title')
    return {'mark': {'type': 'text', 'angle': angle}, 'encoding': {'text': {'value': text}}}


def currency_label(symbol, number_format=',.2f'):
    if not isinstance(symbol, str) or not isinstance(number_format, str):
        raise ValueError('custom_chart.invalid_currency_label')
    return {'labelExpr': json.dumps(symbol) + ' + format(datum.value, ' + json.dumps(number_format) + ')'}


def prepare_axes(node):
    """Translate explicit currency and title rotation in the unit spec that owns those axes."""
    if not isinstance(node, dict):
        return
    for key in ('layer','concat','vconcat','hconcat'):
        for child in node.get(key, []):
            prepare_axes(child)
    if 'spec' in node:
        prepare_axes(node['spec'])
    if 'mark' not in node:
        return
    titles = []
    for channel in ('x','y'):
        encoding = node.get('encoding', {}).get(channel)
        axis = encoding.get('axis') if isinstance(encoding, dict) else None
        if not isinstance(axis, dict):
            continue
        fmt = axis.get('format')
        if isinstance(fmt, str) and fmt.startswith('$') and 'labelExpr' not in axis:
            axis.update(currency_label('$', fmt[1:]))
            del axis['format']
        angle = axis.pop('titleAngle', None)
        if angle in (None,0):
            continue
        title = axis.get('title', encoding.get('title', encoding.get('field')))
        if title is None:
            continue
        if any(k in node for k in ('selection','params','projection')):
            raise ValueError('custom_chart.rotated_axis_needs_review')
        layer = rotated_title(title, angle)
        # A constant datum draws the title once. Relative positioning survives view resizing.
        layer['data'] = {'values':[{}]}
        layer['encoding'].update(x={'value':{'expr':'width / 2' if channel == 'x' else '-36'}},
                                 y={'value':{'expr':'height + 36' if channel == 'x' else 'height / 2'}})
        axis['title'] = None
        titles.append(layer)
    if titles:
        unit = {k:node.pop(k) for k in ('mark','encoding','name') if k in node}
        node['layer'] = [unit, *titles]


def walk(obj, path=()):
    yield path, obj
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from walk(value, (*path, str(key)))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from walk(value, (*path, str(i)))


def select_chart(source_type, request):
    """Use a native renderer unless the reviewed source calls for a specific unmet capability."""
    if not isinstance(source_type, str) or not isinstance(request, dict):
        raise ValueError('custom_chart.source_and_binding_required')
    if not request or request.get('native_sufficient') is True:
        return None
    need = request.get('need')
    if need == 'scatter' or need == 'additional_axes' and type(request.get('axis_count')) is int and request['axis_count'] <= 2:
        return None
    if (need not in NEEDS or request.get('native_sufficient') is not False or
        not all(isinstance(request.get(k), str) and request[k].strip()
                for k in ('reason', 'native_capability', 'interaction_tradeoff'))):
        raise ValueError('custom_chart.unqualified_native_exception')
    if need == 'additional_axes' and (type(request.get('axis_count')) is not int or request['axis_count'] < 3):
        raise ValueError('custom_chart.additional_axis_count_required')
    if need == 'specialized_scatter' and source_type.removeprefix('looker_') not in ('scatter', 'scatterplot'):
        raise ValueError('custom_chart.scatter_source_required')
    return {k: request[k] for k in ('need', 'reason', 'native_capability', 'interaction_tradeoff')}


def field_refs(field):
    """Literal row reads (JavaScript or Vega); unsupported dynamic addressing stays unverified."""
    raw = re.escape(field)
    quoted = r"\[\s*(?:" + re.escape(json.dumps(field)) + "|" + re.escape("'" + field.replace("'", "\\'") + "'") + r")\s*\]"
    attr = r'\.' + raw + r'(?![\w$])' if re.fullmatch(r'[a-zA-Z_$][\w$]*', field) else r'(?!)'
    return re.compile(r'\b[A-Za-z_$][\w$]*(?:' + quoted + '|' + attr + ')')


def js_lint(module, typed, path, flag, *, looker_fields=None, generated=False):
    """Check direct reads and simple variable aliases. Arbitrary programs cannot be certified statically."""
    trusted = JS_HELPERS.strip() in module
    text = module.replace(JS_HELPERS.strip(), '\n' * JS_HELPERS.strip().count('\n'))
    profile = looker_rules() if looker_fields is not None else None
    declarations = set()
    if profile:
        profile.check_js(text, typed, looker_fields, path, flag)
    for field, kind in typed.items():
        if kind not in ('date', 'timestamp'):
            continue
        refs = profile.references(field) if profile else field_refs(field)
        safe = profile.local_parses(text,refs,declarations) if profile and kind == 'date' and not generated else set()
        tokens = [(m.start(), m.end()) for m in refs.finditer(text)]
        aliases = set()
        for start, end in tokens:
            definition = re.search(r'\b(?:let|const|var)\s+(\w+)\s*=\s*$', text[:start])
            if definition and re.match(r'\s*[;\n]', text[end:]):
                aliases.add(definition[1])
        for alias in aliases:
            for m in re.finditer(r'\b' + re.escape(alias) + r'\b', text):
                if not re.match(r'\s*=', text[m.end():]):
                    tokens.append((m.start(), m.end()))
        for start, end in tokens:
            if (start,end) in safe:
                continue
            before, after = text[:start], text[end:]
            line = before.count('\n') + 1
            if re.search(r'\b(?:const|let|var)\s+\w+\s*=\s*$', before) and re.match(r'\s*[;\n]', after):
                continue
            if kind == 'date':
                if profile and re.search(r'\bDate\s*\.\s*parse\s*\(\s*$',before):
                    flag('date.unsafe_cast', path, field, 'Date.parse interprets an ISO day as an instant.', line)
                elif re.search(r'\b(?:new\s+Date|toDate|String)\s*\(\s*$', before) or re.match(
                        r'\s*\.(?:getDate|getMonth|getFullYear|toLocaleDateString|toISOString|toString)\(', after):
                    flag('date.unsafe_cast', path, field, 'Raw calendar value parsed, formatted or read locally.', line)
                elif not trusted or not re.search(r'\boaaCalendarDate\s*\(\s*$', before) or not re.match(r'\s*\)', after):
                    flag('date.unverified', path, field, 'Calendar read does not go directly through the shared helper.', line)
            elif re.search(r'\boaaCalendarDate\s*\(\s*$', before):
                flag('timestamp.truncated', path, field, 'Calendar helper would discard time of day.', line)
        if not tokens:
            flag('date.unverified', path, field, 'No statically traceable read for this temporal field.')
    for start,end in sorted(declarations,reverse=True):
        text = text[:start] + ' ' + text[end:]
    if re.search(r'\b(?:eval|Function)\s*\(|\[\s*[a-zA-Z_$][\w$]*\s*\]|\b(?:let|var|const)\s*[{\[]|'
                 r'\bObject\.(?:values|entries)\(|\bReflect\.get\(|\b(?:function|const|let|var)\s+oaa(?:CalendarDate|Timestamp)', text):
        flag('date.unverified', path, None, 'Dynamic dispatch or field lookup requires review.')
    return trusted


def vega_lint(spec, typed, path, flag, parent_aliases=None, *, looker=False):
    """Walk transform order and nested view scope; a derived alias is safe only after normalization."""
    states = dict(parent_aliases or typed)
    for i, trans in enumerate(spec.get('transform', [])):
        loc = (*path, 'transform', str(i))
        if not isinstance(trans, dict):
            flag('date.unverified', loc, None, 'Unsupported transform.')
            continue
        expr, alias = trans.get('calculate'), trans.get('as')
        if isinstance(expr, str) and isinstance(alias, str):
            source = next((f for f,t in states.items() if t == 'date' and expr == vega_local_date(datum(f))), None)
            if source:
                states[alias] = 'normalized'
                continue
            instant = next((f for f,t in states.items() if t == 'timestamp' and expr == vega_timestamp(datum(f))), None)
            if instant:
                states[alias] = 'instant'
                continue
            referenced = [f for f, t in states.items() if t in ('date', 'timestamp', 'instant', 'normalized', 'text_date')
                          and field_refs(f).search(expr)]
            if looker and any(states[f] in ('date','normalized') for f in referenced):
                offset = looker_rules().DAY_SHIFT.search(expr)
                if offset:
                    flag('date.label_offset', (*loc,'calculate'), None, 'Remove the calendar-day adjustment.',
                         expr.count('\n',0,offset.start())+1)
            if re.search(r'\bdatum\s*\[\s*[^"\'\s]',expr):
                flag('date.unverified', loc, None, 'Computed field access has unresolved lineage.')
            if len(referenced) == 1 and expr == datum(referenced[0]):
                states[alias] = states[referenced[0]]
                continue
            if referenced and re.search(r'\b(?:timeFormat|utcFormat|toString|format)\s*\(', expr):
                states[alias] = 'text_date'
            elif referenced:
                states[alias] = 'unverified'
            for field in referenced:
                if states[field] == 'date':
                    unsafe = re.search(r'\btoDate\s*\(', expr)
                    line = expr.count('\n', 0, unsafe.start() if unsafe else field_refs(field).search(expr).start())+1
                    flag('date.unsafe_cast' if unsafe else 'date.unverified',
                         (*loc,'calculate') if looker else loc, field,
                         'A raw calendar field is used before normalization.', line if looker else None)
            continue
        for inner, val in walk(trans):
            if isinstance(val, str):
                for field, kind in states.items():
                    matches = field_refs(field).search(val) or val.replace('\\.', '.') == field
                    if kind in ('date','text_date') and matches:
                        flag('date.text_axis' if kind == 'text_date' else 'date.unsafe_transform',
                             (*loc, *inner), field, 'Transform uses a textual or unnormalized calendar field.')
    for key, value in spec.items():
        here = (*path, key)
        if key == 'data' and isinstance(value,dict):
            fmt = value.get('format')
            parse = fmt.get('parse') if isinstance(fmt,dict) else None
            if isinstance(parse,dict):
                for field in parse:
                    if states.get(field) == 'date':
                        flag('date.unsafe_transform', (*here,'format','parse',field),field,
                             'Calendar data must enter the shared normalizer in its original shape.')
        elif key in ('layer','vconcat','hconcat','concat') and isinstance(value, list):
            for i, child in enumerate(value):
                if isinstance(child, dict):
                    vega_lint(child, typed, (*here, str(i)), flag, states, looker=looker)
        elif key == 'spec' and isinstance(value, dict):
            vega_lint(value, typed, here, flag, states, looker=looker)
        elif key in ('encoding','facet','repeat','params','selection'):
            for inner, node in walk(value):
                if isinstance(node,str) and inner and inner[-1] in ('expr','test','labelExpr'):
                    for field, kind in states.items():
                        read = field_refs(field).search(node) if kind == 'date' else None
                        if read:
                            flag('date.unsafe_cast' if re.search(r'\btoDate\s*\(',node) else 'date.unverified',
                                 (*here,*inner), field, 'A display or predicate expression reads a raw calendar field.',
                                 node.count('\n',0,read.start())+1 if looker else None)
                if not isinstance(node, dict):
                    continue
                raw = node.get('field')
                field = raw.replace('\\.', '.') if isinstance(raw, str) else None
                kind = states.get(field)
                channel = inner[0] if inner else key
                loc = (*here, *inner)
                if looker:
                    looker_rules().check_axis(node,states,loc,flag)
                if kind == 'date':
                    flag('date.unsafe_timeunit' if 'timeUnit' in node else 'date.unnormalized',
                         loc, field, 'Normalize the calendar field before using it in a channel.')
                elif kind == 'text_date' and channel not in ('tooltip','text'):
                    flag('date.text_axis', loc, field, 'A display string replaces a sortable/filterable temporal field.')
                elif kind == 'unverified' or field and kind in (None, 'unknown') and node.get('type') == 'temporal':
                    flag('date.unverified', loc, field, 'Temporal operand has unresolved model lineage.')
                elif kind == 'normalized' and node.get('type') in ('ordinal','nominal') and channel not in ('tooltip','text'):
                    flag('date.text_axis', loc, field, 'The data-bearing channel must retain temporal semantics.')
                elif kind in ('timestamp','instant') and channel in ('x','y'):
                    if node.get('scale',{}).get('type') != 'utc' or node.get('timeUnit') is not None:
                        flag('timestamp.unverified', loc, field, 'Timestamp axis needs a qualified explicit display zone.')
                elif kind in ('timestamp','instant') and channel in ('tooltip','text'):
                    flag('timestamp.unverified', loc, field, 'Timestamp label must explicitly format the display zone.')


def lint_chart(renderer, definition, fields, *, source='chart', looker=False, generated=False):
    fields = fields if isinstance(fields, dict) else {}
    if looker:
        fields = looker_rules().typed_fields(fields,field_type)
    typed = {key: field_type(value) for key, value in fields.items()}
    findings = []

    def flag(code, path, field, detail, line=None):
        finding = {'code': code, 'source': source, 'path': '/' + '/'.join(path),
                   'field': field, 'detail': detail, 'line': line}
        if finding not in findings:
            findings.append(finding)

    if looker:
        for name, meta in fields.items():
            if meta.get('lost_calendar_type'):
                flag('date.text_axis', (), name, 'Source calendar field has been converted to text.')
    if not typed or any(v == 'unknown' for v in typed.values()):
        flag('date.unverified', (), None, 'Missing model field type.')
    if renderer == 'vegalite':
        def find_spec(obj, path=()):
            if isinstance(obj, str):
                try:
                    parsed = json.loads(obj)
                except ValueError:
                    return
                yield from find_spec(parsed, path)
            if isinstance(obj, dict):
                if any(k in obj for k in ('mark','layer','facet','hconcat','vconcat','concat','repeat')):
                    yield path, obj
                else:
                    for k,v in obj.items():
                        if k != 'usermeta' and isinstance(v, (str,dict)):
                            yield from find_spec(v, (*path, k))
        specs = list(find_spec(definition))
        if len(specs) != 1:
            flag('date.unverified', (), None, 'Expected a unique Vega-Lite specification.')
        else:
            path, spec = specs[0]
            vega_lint(spec, typed, path, flag, looker=looker)
            if any(kind == 'timestamp' for kind in typed.values()) and not (isinstance(spec.get('usermeta'),dict) and
                    isinstance(spec['usermeta'].get('timestamp_zones'),dict)):
                flag('timestamp.unverified', path, None, 'No bound timestamp display-zone declaration.')
            elif looker:
                for name, kind in typed.items():
                    if kind == 'timestamp' and (spec['usermeta']['timestamp_zones'].get(name) != 'UTC'
                            or fields[name].get('display_zone','UTC') != 'UTC'):
                        flag('timestamp.unverified', path, name, 'Vega timestamp scale and labels must agree on UTC.')
    elif renderer == 'omni-custom-vis':
        modules = [(p, v) for p, v in walk(definition) if p and p[-1] in ('module','moduleText','moduleCode','code')
                   and isinstance(v, str)] if isinstance(definition, dict) else [((), definition)]
        if len(modules) != 1 or not isinstance(modules[0][1], str):
            flag('date.unverified', (), None, 'Unknown or ambiguous module envelope.')
        else:
            path, code = modules[0]
            js_lint(code, typed, path, flag, looker_fields=fields if looker else None, generated=generated)
            for field, kind in typed.items():
                if kind == 'timestamp':
                    zone = fields[field].get('display_zone') if isinstance(fields[field], dict) else None
                    if not isinstance(zone, str) or not zone or json.dumps(zone) not in code or 'oaaTimestampLabel(' not in code.replace(JS_HELPERS.strip(), ''):
                        flag('timestamp.unverified', path, field, 'Timestamp label needs a qualified explicit display zone.')
    else:
        flag('date.unverified', (), None, 'Unknown custom renderer.')
    known_unsafe = any(not f['code'].endswith('unverified') for f in findings)
    return {'status': 'unsafe' if known_unsafe else 'unknown' if findings else 'safe',
            'date_fields': sorted(f for f,v in typed.items() if v == 'date'),
            'timestamp_fields': sorted(f for f,v in typed.items() if v == 'timestamp'), 'findings': findings}


def normalize_spec(spec, fields):
    """Prepare a bound Vega-Lite spec, retaining query order, chronological values, and source expressions."""
    spec = copy.deepcopy(spec)
    if any(isinstance(obj, dict) and ('url' in obj or 'values' in obj and path[-1:] == ('data',) and obj['values'] != [{}])
           for path,obj in walk(spec)):
        raise ValueError('custom_chart.use_bound_query_data')
    reserved = set(fields)
    for _, obj in walk(spec):
        if isinstance(obj, dict) and isinstance(obj.get('as'), str):
            reserved.add(obj['as'])
    transforms, aliases, instants, labels = [], {}, {}, {}
    zones = {}
    for field, meta in fields.items():
        kind = field_type(meta)
        if kind not in ('date','timestamp'):
            continue
        n = len(aliases)
        stem = 'oaa_date_' if kind == 'date' else 'oaa_instant_'
        while stem + str(n) in reserved or f'oaa_time_label_{n}' in reserved:
            n += 1
        name = stem + str(n)
        reserved.add(name)
        aliases[field] = name
        if kind == 'date':
            transforms.append({'calculate': vega_local_date(datum(field)), 'as': name})
        else:
            zone = meta.get('display_zone') if isinstance(meta,dict) else None
            if zone != 'UTC':
                raise ValueError('custom_chart.vega_timestamp_requires_qualified_zone')
            zones[field] = zone
            label = f'oaa_time_label_{n}'
            instants[field], labels[field] = name, label
            reserved.add(label)
            transforms.extend([{'calculate':vega_timestamp(datum(field)),'as':name},
                               {'calculate':f'isValid({datum(name)}) ? utcFormat({datum(name)}, "%Y-%m-%d %H:%M:%S UTC") : null',
                                'as':label}])
    if zones:
        spec.setdefault('usermeta',{})['timestamp_zones'] = zones
    for loc, obj in walk(spec):
        if not isinstance(obj, dict):
            continue
        field = obj.get('field')
        if isinstance(field, str):
            field = field.replace('\\.', '.')
            if field in aliases:
                obj['field'] = aliases[field]
                if 'encoding' in loc and field not in instants:
                    metadata = fields[field]
                    label = metadata.get('label') if isinstance(metadata,dict) else None
                    obj.setdefault('title', label or field)
                if field in instants and 'encoding' in loc:
                    channel = loc[loc.index('encoding') + 1]
                    if channel in ('tooltip','text'):
                        obj.update(field=labels[field],type='nominal')
                        obj.setdefault('title', field + ' (UTC)')
                    elif channel in ('x','y'):
                        obj.setdefault('scale',{})['type']='utc'
                        obj.setdefault('title', field + ' (UTC)')
            elif field in fields and 'encoding' in loc:
                obj['field'] = re.sub(r'([.\[\]\\])', r'\\\1', field)
    # Alias any fields used by a fold. This preserves the meaning of literal dotted query column names.
    # Fold outputs enumerate alias keys; the caller supplies reviewed labels when those keys are displayed.
    for _, node in list(walk(spec)):
        if not isinstance(node, dict) or not isinstance(node.get('transform'),list):
            continue
        steps = []
        for step in node['transform']:
            if isinstance(step,dict) and isinstance(step.get('fold'),list):
                inputs = [aliases.get(f.replace('\\.', '.'), f.replace('\\.', '.')) for f in step['fold']]
                renamed, names = fold_fields(inputs, reserved)
                reserved.update(names.values())
                steps.extend(renamed)
                step = {**step, 'fold':[names[f] for f in inputs]}
                # Restore source field labels in the fold key for legend, facet and tooltip fidelity.
                key, _ = step.get('as', ['key','value'])
                if key in reserved:
                    raise ValueError('custom_chart.fold_key_collision')
                restore = datum(key)
                for old, new in names.items():
                    original = next((f for f, normalized in aliases.items() if normalized == old), old)
                    restore = f'{datum(key)} === {json.dumps(new)} ? {json.dumps(original)} : ({restore})'
                steps.extend([step, {'calculate':restore, 'as':key}])
            else:
                steps.append(step)
        node['transform'] = steps
    if transforms:
        spec['transform'] = transforms + spec.get('transform', [])
    prepare_axes(spec)
    return spec


def prepare_config(renderer, config, fields, source, *, looker=False):
    """Compile the reviewed renderer envelope; retain unknown renderer keys and detect ambiguous payloads."""
    if renderer not in RENDERERS or not isinstance(config, dict) or not config:
        raise ValueError('custom_chart.renderer_envelope_required')
    value = copy.deepcopy(config)
    helper_lines = 0
    if renderer == 'vegalite':
        # Keep the inspected property name and its serialization when returning the v2 envelope.
        candidates = []
        for path, obj in walk(value):
            if isinstance(obj, str) and obj.lstrip().startswith('{'):
                try:
                    parsed = json.loads(obj)
                except ValueError:
                    continue
            else:
                parsed = obj
            if isinstance(parsed, dict) and any(k in parsed for k in ('mark','layer','facet','hconcat','vconcat','concat','repeat')):
                if not any(path[:len(p)] == p for p, _, _ in candidates):
                    candidates.append((path, parsed, isinstance(obj,str)))
        if len(candidates) != 1:
            raise ValueError('custom_chart.ambiguous_vega_spec')
        path, spec, was_json = candidates[0]
        resolved = looker_rules().typed_fields(fields,field_type) if looker else fields
        spec = normalize_spec(spec, resolved)
        if not path:
            value = spec
        else:
            parent = value
            for component in path[:-1]:
                parent = parent[component]
            parent[path[-1]] = json.dumps(spec, separators=(',', ':')) if was_json else spec
    else:
        modules = [(p,obj) for p,obj in walk(value) if p and p[-1] in ('module','moduleText','moduleCode','code') and isinstance(obj,str)]
        if len(modules) != 1:
            raise ValueError('custom_chart.ambiguous_module')
        path, code = modules[0]
        if JS_HELPERS.strip() not in code:
            if re.search(r'(?:function|const|let|var|class)\s+oaa(?:CalendarDate|Timestamp|TimestampLabel)\b',code):
                raise ValueError('custom_chart.helper_collision')
            parent = value
            for component in path[:-1]:
                parent = parent[component]
            parent[path[-1]] = JS_HELPERS + '\n' + code
            helper_lines = JS_HELPERS.count('\n') + 1
    result = lint_chart(renderer, value, fields, source=source, looker=looker, generated=True)
    if result['status'] != 'safe':
        if looker and helper_lines:
            for finding in result['findings']:
                if finding['line'] and finding['line'] > helper_lines:
                    finding['line'] -= helper_lines
        raise ValueError('custom_chart.lint_failed ' + json.dumps(result['findings'],separators=(',',':')))
    return stamp_config(value)


def validate_dashboard_candidate(state, reviewed_bindings, *, looker=False):
    """Check a dashboard create payload before its operator requests publication. Pure and offline."""
    if not isinstance(state,dict) or not isinstance(reviewed_bindings,dict):
        raise ValueError('custom_chart.invalid_dashboard_candidate')
    data = state.get('queryPresentations',{}).get('data')
    if not isinstance(data,dict):
        raise ValueError('custom_chart.missing_query_presentations')
    reasons, findings, checks = {}, [], {}
    for key, tile in data.items():
        outer = tile.get('visConfig') or {}
        inner = outer.get('visConfig',outer)
        renderer = inner.get('visType') or outer.get('chartType')
        if renderer not in RENDERERS:
            continue
        config = inner.get('config',{k:v for k,v in inner.items() if k != 'visType'})
        binding = reviewed_bindings.get(key) or {}
        try:
            if not isinstance(binding,dict) or not binding.get('model_reference'):
                raise ValueError('custom_chart.model_reference_required')
            fields = binding['model_fields']
            query_fields = tile['query']['fields']
            if not isinstance(fields,dict) or not isinstance(query_fields,list) or not set(query_fields)<=fields.keys():
                raise ValueError('custom_chart.model_fields_required')
            selection = select_chart(binding['source_type'], binding['code_chart'])
            if not selection:
                raise ValueError('custom_chart.native_renderer_sufficient')
            reasons[key] = selection
            check = lint_chart(renderer,config,{f:fields[f] for f in query_fields},source=key,
                               looker=looker,generated=True)
            checks[key] = check
            if check['status'] != 'safe':
                raise ValueError('custom_chart.lint_failed')
            marker = verified_marker(renderer,config)
            if not marker or marker['helper_version'] != HELPER_VERSION:
                raise ValueError('custom_chart.helper_version_unverified')
        except (ValueError,KeyError,TypeError) as exc:
            findings.append({'key':key,'reason':str(exc)})
    for key in sorted(reviewed_bindings.keys()-reasons.keys()-{r['key'] for r in findings}):
        findings.append({'key':key,'reason':'custom_chart.unmatched_binding'})
    return {'status':'blocked' if findings else 'ready_for_render_check', 'checks':checks,
            'reasons':reasons,'findings':findings,'dashboard_sha256':fingerprint(state),
            'model_bindings_sha256':fingerprint(reviewed_bindings),'publication_authorized':False}
