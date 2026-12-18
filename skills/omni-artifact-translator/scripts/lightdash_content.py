"""Lightdash content proposals for a pinned, read-only DMA wave.

This is an intermediate representation, not an Omni write payload. Only the
coordinator can verify the original review receipt and compare analyst edits.
Never copy SQL, custom code, credentials or arbitrary source configurations into
the proposal. Keep their evidence in the original private snapshot.
"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
import math
import re
from urllib.parse import quote, unquote, urlsplit


_CHARTS = {'table': 'table', 'big_number': 'kpi', 'pie': 'pie', 'funnel': 'funnel',
           'treemap': 'treemap', 'gauge': 'gauge', 'sankey': 'sankey',
           'bar': 'bar', 'line': 'line', 'area': 'area', 'scatter': 'scatter'}
_OPERATORS = {'equals', 'notEquals', 'inBetween', 'notInBetween', 'isNull', 'notNull',
              'startsWith', 'endsWith', 'include', 'doesNotInclude', 'greaterThan',
              'greaterThanOrEqual', 'lessThan', 'lessThanOrEqual', 'inThePast', 'notInThePast',
              'inTheNext', 'inTheCurrent', 'notInTheCurrent', 'inPeriodToDate'}
_TEMPLATES = {'running_total', 'difference_from_previous', 'percent_change_from_previous',
              'percent_of_previous_value', 'percent_of_column_total', 'rank_in_column'}
_UNSUPPORTED = {
    'writeback': ('writeback', 'writeBack', 'writebacks', 'actions'),
    'alert': ('alerts', 'alert'),
    'delivery': ('scheduledDeliveries', 'deliveries', 'schedulers', 'schedules'),
    'embed': ('embed', 'embeds', 'embedding'),
}


def _require(ok, code):
    if not ok:
        raise ValueError('lightdash.' + code)


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value == value.strip() and value.isprintable()


def _list(value):
    _require(type(value) is list, 'invalid_content_list')
    return value


def _dict(value):
    _require(type(value) is dict, 'invalid_content_object')
    return value


def _take(obj, *keys):
    return {k: obj[k] for k in keys if k in obj and type(obj[k]) in (int, float, bool, str)}


def _scope(inventory, wave, report):
    _require(inventory.get('schema') == 'lightdash-inventory.v1' and inventory.get('platform') == 'lightdash'
             and wave.get('schema') == 'lightdash-wave.v1' and wave.get('source_platform') == 'lightdash'
             and wave.get('mode') == 'migration' and wave.get('method') == 'accelerator'
             and wave.get('destination') in ('dashboard', 'app', 'multiple')
             and wave.get('coordinator') in ('oaa', 'dma')
             and report.get('schema') == 'lightdash-model-plan.v1'
             and all(obj.get(key) is False for obj in (wave, report)
                     for key in ('migration_accepted', 'target_write_authority'))
             and report.get('execution_performed') is False, 'read_only_migration_required')
    _require(report.get('wave_sha256') == _digest(wave) and wave.get('inventory_sha256') == _digest(inventory)
             and wave.get('source_revision') == inventory.get('revision')
             and all(wave.get(k) == inventory.get(k) for k in ('instance', 'project_id', 'source_sha256'))
             and all(_pin(wave.get(k)) and wave[k] == report.get(k)
                     for k in ('inventory_sha256', 'source_sha256', 'target_sha256', 'semantic_sha256')),
             'stale_content_inputs')
    assets = {}
    for row in _list(inventory['assets']):
        key = row['asset_type'], row['asset_id']
        _require(key[0] in ('dashboard', 'chart') and _text(key[1]) and key not in assets, 'invalid_identity')
        assets[key] = row
    selected = []
    for entry in _list(wave['selected']):
        key = entry['asset_type'], entry['asset_id']
        _require(key in assets and key not in selected and entry.get('decision', 'Migrate') == 'Migrate'
                 and entry.get('confirmed', True) is True and type(entry.get('priority')) is int
                 and entry['priority'] > 0, 'invalid_selection')
        selected.append(key)
    _require(0 < len(selected) <= 512, 'invalid_selection')
    return assets, selected


class _Proposal:
    """One root's mappings and review items. IDs are stable within the reviewed wave."""

    def __init__(self, root, report, exclusions, items):
        self.kind, self.uid = root
        self.key = self.kind + ':' + self.uid
        self.items, self.exclusions = items, exclusions
        self.wave = report['wave_sha256']
        self.fields = defaultdict(list)
        self.sql = {}
        self.access = {}
        for row in _list(report['mappings']):
            if self.key not in _list(row['assets']):
                continue
            if row.get('status') != 'reuse' or not _text(row.get('target_id')) or not _pin(row.get('evidence_sha256')):
                self.hold('model', 'Unverified mapping', row['source_id'])
                continue
            parts = [unquote(s) for s in row['source_id'].split('/')]
            kind = row['kind']
            if kind == 'access' and len(parts) == 2 and parts[1] == kind:
                _require(parts[0] not in self.access, 'duplicate_access_mapping')
                self.access[parts[0]] = row['target_id']
            elif kind == 'sql_chart' and len(parts) == 2 and parts[0] == kind:
                _require(parts[1] not in self.sql, 'duplicate_sql_mapping')
                self.sql[parts[1]] = row
            elif kind in ('dimension', 'metric') and len(parts) == 4 and parts[1] == kind:
                explore, _, table, field = parts
                for sep in ('_', '.'):
                    self.fields[explore, table + sep + field].append(row)
        if not self.access:
            self.hold('access', 'Missing scoped access evidence')
        if report['blockers'] or report['proposals'] or not _text(report.get('model_revision')):
            self.hold('model', 'Resolve DMA model and access holds before proceeding.')

    def note(self, feature, status, reason, path='', *, optional=False, owner='OAA'):
        ident = _digest([self.wave, self.key, path, feature])
        _require(ident not in self.items, 'duplicate_item')
        item = dict(id=ident, asset_type=self.kind, asset_id=self.uid, feature=feature, path=path,
                    status=status, reason=reason, owner=owner, excludable=optional)
        if ident in self.exclusions:
            decision = _dict(self.exclusions.pop(ident))
            _require(optional and set(decision) == {'owner', 'reason'} and all(map(_text, decision.values())),
                     'invalid_exclusion')
            item.update(original_status=status, original_reason=reason, status='excluded', **decision)
        self.items[ident] = item
        return item['status']

    def hold(self, feature, reason, path=''):
        # Repeated references may fail the same check at one location.
        if _digest([self.wave, self.key, path, feature]) not in self.items:
            self.note(feature, 'blocked', reason, path, owner='DMA' if feature in ('access', 'model', 'field') else 'OAA')

    def bind(self, explore, ref, path, kind=None):
        candidates = self.fields.get((explore, ref), []) if _text(ref) and _text(explore) else []
        matches = [m for m in candidates if not kind or m['kind'] == kind]
        if len(matches) != 1 or explore not in self.access:
            self.hold('field', 'Resolve the field and its access scope in DMA.', path)
            return None
        target = matches[0]
        return dict(source=ref, source_id=target['source_id'], target_id=target['target_id'],
                    **_take(target, 'topic_id'))

    def bind_target(self, explore, ref, path):
        """A filter or sort can name its Explore or the mapped table within that Explore."""
        field = self.bind(explore, _dict(ref).get('fieldId'), path)
        table = ref.get('tableName')
        if field and table is not None and table not in (explore, unquote(field['source_id'].split('/')[2])):
            self.hold('field', 'Resolve the conflicting table and field in DMA.', path)
            return None
        return field

    def unsupported(self, obj, path):
        for feature, names in _UNSUPPORTED.items():
            if any(obj.get(k) for k in names):
                self.note(feature, 'blocked', 'Requires a separate owner review before enabling.', path,
                          optional=True, owner='Content owner')

    def check(self, asset):
        _require(asset.get('content_sha256') == _digest(_dict(asset['definition'])), 'changed_definition')
        if asset.get('issues'):
            self.hold('identity', 'Resolve incomplete source dependencies.', asset['asset_type'] + ':' + asset['asset_id'])


def _rule(p, source, path):
    op = source.get('operator')
    if not _text(op) or op not in _OPERATORS:
        p.hold('filter_operator', 'Unsupported filter operation.', path)
        return None
    values = _list(source.get('values', []))
    if not all(v is None or type(v) in (str, int, float, bool) for v in values):
        p.hold('filter_values', 'Resolve computed filter values.', path)
        return None
    settings = _dict(source.get('settings') or {})
    mapped = _take(settings, 'unitOfTime', 'includeCurrent', 'completed', 'selectedPeriod')
    if settings.keys() - mapped.keys():
        p.hold('filter_settings', 'Verify additional filter settings before enabling.', path)
    return dict(operator=op, values=values, settings=mapped,
                **_take(source, 'includeNull', 'caseSensitive', 'disabled', 'required', 'singleValue'))


def _tree(p, node, explore, path):
    _dict(node)
    groups = [g for g in ('and', 'or') if g in node]
    if groups:
        _require(len(groups) == 1 and 'target' not in node, 'ambiguous_filter_group')
        key = groups[0]
        return {key: [_tree(p, rule, explore, path + '/' + str(i))
                      for i, rule in enumerate(_list(node[key]))]}
    return dict(field=p.bind_target(explore, node.get('target', {}), path),
                predicate=_rule(p, node, path))


def _control_error(rule):
    """Apply the same cardinality constraints to the saved state, reset and edits."""
    if rule.get('disabled'):
        return None
    values = _list(rule['values'])
    if rule.get('singleValue') and len(values) > 1:
        return 'single_value_required'
    if rule.get('required') and not values and rule['operator'] not in ('isNull', 'notNull'):
        return 'control_value_required'
    return None


def _controls(p, raw, tiles, aliases):
    output = []
    used = set()
    for group, rules in _dict(raw).items():
        if group not in ('dimensions', 'metrics', 'tableCalculations'):
            if rules:
                p.hold('filter_group', 'Unsupported control group.')
            continue
        for i, control in enumerate(_list(rules)):
            path = 'filters/' + group + '/' + str(i)
            before = len(p.items)
            ident = control.get('id') or control.get('slug')
            _require(_text(ident) and ident not in used, 'ambiguous_control')
            used.add(ident)
            target = _dict(control['target'])
            default = _rule(p, control, path)
            if default and (error := _control_error(default)):
                reason = ('Choose only one default value.' if error == 'single_value_required'
                          else 'Supply the required default value.')
                p.hold(error, reason, path)
            explicit = {}
            for key, override in _dict(control.get('tileTargets', {})).items():
                if key not in aliases or aliases[key] in explicit:
                    p.hold('control_scope', 'Unknown or duplicate tile override.', path)
                    continue
                explicit[aliases[key]] = override
            targets = {}
            for tile in tiles:
                uid = tile['tile_id']
                if not tile.get('chart_id'):
                    continue
                ref = explicit.get(uid, target)
                if ref is False:
                    targets[uid] = False
                    continue
                if _dict(ref).get('sources') or ref.get('isSqlColumn'):
                    p.hold('control_scope', 'Merged source or SQL-column filter needs verification.', path)
                    continue
                field = p.bind_target(tile.get('explore'), ref, path + '/' + uid)
                if field:
                    targets[uid] = field
            if not any(targets.values()):
                p.hold('control_scope', 'No eligible target tile.', path)
            if control.get('requiredGroupId') or control.get('lockedTabUuids'):
                p.hold('control_lock', 'Verify tab and grouped control restrictions.', path)
            output.append(dict(id=ident, group=group, source_field=target.get('fieldId'),
                               label=control.get('label'), default=default, reset=default, targets=targets))
            if len(p.items) == before:
                p.note('dashboard_filter', 'equivalent', 'Mapped defaults, reset and tile targets.', path)
    return output


def filter_state(asset, changes=None, *, reset=False):
    """Replay control values without changing the independent saved query filters."""
    changes = {} if changes is None else _dict(changes)
    _require(changes.keys() <= {c['id'] for c in asset['filters']}, 'unknown_control')
    states = {t['tile_id']: {} for t in asset['tiles'] if t.get('chart_id')}
    for control in asset['filters']:
        ident = control['id']
        rule = _dict(control['reset' if reset else 'default']).copy()
        if not reset and ident in changes:
            rule['values'] = _list(changes[ident])
        if error := _control_error(rule):
            raise ValueError('lightdash.' + error)
        if rule.get('disabled'):
            continue
        for tile_id, target in control['targets'].items():
            if target is not False:
                states[tile_id][ident] = dict(deepcopy(rule), target_id=_dict(target)['target_id'])
    return states


def _calculations(p, query, bind, path):
    out = []
    for i, calc in enumerate(_list(query.get('tableCalculations', []))):
        at = path + '/calculation/' + str(i)
        template = _dict(calc.get('template', {}))
        operation = template.get('type')
        if operation not in _TEMPLATES or calc.get('sql') or calc.get('formula'):
            p.hold('calculation', 'Review the original calculation in the private snapshot.', at)
            continue
        record = dict(operation=operation, field=bind(template.get('fieldId')),
                      partition=[bind(f) for f in _list(template.get('partitionBy', []))],
                      **_take(calc, 'name', 'displayName', 'totalMode'))
        if 'orderBy' in template:
            record['order'] = [dict(field=bind(v['fieldId']), direction=v['order'])
                               for v in _list(template['orderBy'])]
        out.append(record)
        p.note('calculation', 'approximate', 'Verify window ordering, partitions and total behavior.', at)
    for i, metric in enumerate(_list(query.get('additionalMetrics', []))):
        at = path + '/additional/' + str(i)
        offset = metric.get('periodOffset')
        if (metric.get('generationType') != 'periodOverPeriod' or type(offset) is not int or offset < 1
                or not _text(metric.get('granularity'))):
            p.hold('additional_metric', 'Map the original additional metric in DMA.', at)
            continue
        out.append(dict(operation='period_over_period', metric=bind(metric.get('baseMetricId')),
                        date=bind(metric.get('timeDimensionId')), period=metric['granularity'], offset=offset,
                        **_take(metric, 'name', 'label')))
        p.note('date_comparison', 'approximate', 'Verify the source calendar, time zone and period boundaries.', at)
    return out


def _query(p, row, bind, explore, path):
    source = _dict(row['metricQuery'])
    result = dict(dimensions=[bind(f, 'dimension') for f in _list(source.get('dimensions', []))],
                  metrics=[bind(f, 'metric') for f in _list(source.get('metrics', []))],
                  calculations=_calculations(p, source, bind, path),
                  filters={}, sorts=[], formats=[], **_take(source, 'timezone'))
    for group, node in _dict(source.get('filters', {})).items():
        if group in ('dimensions', 'metrics', 'tableCalculations'):
            result['filters'][group] = _tree(p, node, explore, path + '/filters/' + group)
        else:
            p.hold('query_filter', 'Unknown chart filter group.', path)
    for sort in _list(source.get('sorts', [])):
        if type(sort.get('descending')) is not bool or sort.get('pivotValues'):
            p.hold('sort', 'Verify the sort and pivot member order.', path)
        result['sorts'].append(dict(field=p.bind_target(explore, sort, path),
                                    **_take(sort, 'descending', 'nullsFirst')))
    if 'limit' in source:
        _require(type(source['limit']) is int and source['limit'] > 0, 'invalid_limit')
        result['limit'] = source['limit']
    pivot = _dict(row.get('pivotConfig') or {})
    result['pivots'] = [bind(f) for f in _list(pivot.get('columns', source.get('pivotDimensions', [])))]
    result['rows'] = [bind(f) for f in _list(pivot.get('rows', []))]
    result['column_order'] = [bind(f) for f in _list(_dict(row.get('tableConfig', {})).get('columnOrder', []))]
    for section in ('dimensionOverrides', 'metricOverrides'):
        for field, options in _dict(source.get(section, {})).items():
            fmt = _dict(options.get('formatOptions') or {})
            result['formats'].append(dict(field=bind(field), **_take(options, 'label', 'format'),
                                          options=_take(fmt, 'type', 'currency', 'round', 'compact',
                                                        'separator', 'prefix', 'suffix', 'custom')))
    if row.get('merge') or source.get('customDimensions') or row.get('parameters') or source.get('parameters'):
        p.hold('query_scope', 'Confirm merged, parameterized or custom dimensions with DMA.', path)
    if not result['metrics'] and not result['dimensions']:
        p.hold('query_scope', 'Resolve the saved query fields in DMA.', path)
    return result


def _visual(p, row, bind, path):
    raw = _dict(row.get('chartConfig', {}))
    config = _dict(raw.get('config') or {})
    kind = raw.get('type')
    visual = {'chart_type': _CHARTS.get(kind)}
    if kind == 'cartesian':
        layout = _dict(config.get('layout', {}))
        visual.update(x=bind(layout['xField']) if layout.get('xField') else None,
                      y=[bind(f) for f in _list(layout.get('yField', []))],
                      **_take(layout, 'flipAxes', 'stack', 'connectNulls', 'showXAxis', 'showYAxis'))
        series = []
        for mark in _list(_dict(config.get('eChartsConfig', {})).get('series', [])):
            if mark.get('type') not in ('line', 'bar', 'scatter', 'area'):
                p.hold('series', 'Unsupported series mark.', path)
                continue
            item = _take(mark, 'type', 'color', 'name', 'stack', 'yAxisIndex')
            for axis in ('xRef', 'yRef'):
                ref = _dict(mark.get('encode', {})).get(axis)
                if ref:
                    item[axis] = bind(ref.get('field'))
                    if ref.get('pivotValues'):
                        p.hold('pivot_member', 'Verify explicit pivot series selection.', path)
            series.append(item)
        marks = {s['type'] for s in series}
        visual.update(chart_type=series[0]['type'] if len(marks) == 1 else 'combo' if marks else None,
                      series=series)
    elif kind == 'table':
        visual.update(_take(config, 'showColumnCalculation', 'showRowCalculation', 'showResultsTotal',
                            'showSubtotals', 'showSubtotalsExpanded', 'metricsAsRows', 'showRowGrouping'))
        visual['columns'] = [dict(field=bind(ref), **_take(options, 'name', 'visible', 'hidden', 'color',
                                                           'width', 'displayStyle', 'frozen'))
                             for ref, options in _dict(config.get('columns', {})).items()]
        if config.get('rowLimit'):
            visual['row_limit'] = _take(config['rowLimit'], 'mode', 'direction', 'count')
    elif kind == 'big_number':
        visual.update(_take(config, 'label', 'style', 'showComparison', 'comparisonLabel', 'comparisonFormat'))
        for key in ('selectedField', 'comparisonField'):
            if config.get(key):
                visual[key] = bind(config[key])
    if not visual['chart_type']:
        p.note('visual', 'blocked', 'No verified visual mapping. Preserve source for owner review.', path,
               optional=True, owner='Content owner')
        return None
    if config.get('conditionalFormattings'):
        p.note('conditional_format', 'approximate', 'Verify source formatting rules in rendered output.', path)
    status = 'equivalent' if kind == 'table' and not config else 'approximate'
    p.note('visual', status, 'Mapped chart intent. Compare rendered labels, axes, colors and defaults.', path)
    return visual


def _chart(p, asset, path):
    p.check(asset)
    row, uid = asset['definition'], asset['asset_id']
    p.unsupported(row, path)
    result = dict(chart_id=uid, source_sha256=asset['content_sha256'], title=asset['title'])
    if asset.get('source_type') == 'sqlCharts':
        approved = p.sql.get(uid, {})
        native = approved.get('definition', {}).get('native', {})
        explore = native.get('explore')
        if (explore not in p.access or not row.get('sql') or native.get('sql_sha256') != _digest(row['sql'])
                or native.get('content_sha256') != asset['content_sha256']):
            p.hold('sql_mapping', 'DMA must verify the exact SQL chart and its access rules.', path)
            return result
        result.update(explore=explore, access_id=p.access[explore],
                      query=dict(target_id=approved['target_id'], **_take(row, 'limit')))
        chart_type = _CHARTS.get(row.get('chartKind'))
        if chart_type:
            result['visual'] = dict(chart_type=chart_type)
            p.note('sql_chart', 'approximate', 'Verify the approved query output columns and chart layout.', path)
        else:
            p.hold('sql_chart', 'Verify the SQL chart type.', path)
        return result
    explore = _dict(row.get('metricQuery', {})).get('exploreName') or row.get('tableName')
    if not _text(explore) or explore not in p.access or 'metricQuery' not in row:
        p.hold('access', 'Verify the chart Explore and access scope in DMA.', path)
        return result

    def bind(field, kind=None):
        return p.bind(explore, field, path, kind)

    before = len(p.items)
    result.update(explore=explore, access_id=p.access[explore], query=_query(p, row, bind, explore, path))
    if len(p.items) == before:
        p.note('query', 'equivalent', 'Mapped visible fields, filters, order, limit and pivot fields.', path)
    result['visual'] = _visual(p, row, bind, path)
    drills = row.get('drillFields') or row.get('drillDown')
    if drills:
        if type(drills) is list and all(map(_text, drills)):
            result['drill_fields'] = [bind(f) for f in drills]
            p.note('drill', 'approximate', 'Verify drill targets and access under the selected filters.', path)
        else:
            p.note('drill', 'blocked', 'Review dynamic drill behavior.', path, optional=True)
    if row.get('urls') or row.get('links'):
        p.note('links', 'blocked', 'Review dynamic chart link behavior.', path, optional=True)
    return result


def _text_tile(p, props, path):
    body = props.get('content', props.get('text', ''))
    _require(type(body) is str, 'invalid_text')
    links = []
    # Only keep explicit links to absolute HTTPS destinations, as inert descriptors.
    def extract(match):
        label, url = match.groups()
        try:
            parts = urlsplit(url)
            if (parts.scheme == 'https' and parts.hostname and not parts.username and not parts.password
                    and not parts.query and '\\' not in url and url.isprintable()):
                links.append(dict(label=label, url=url))
            else:
                p.hold('link', 'Resolve a dynamic, private or unsafe link before enabling.', path)
        except ValueError:
            p.hold('link', 'Invalid destination.', path)
        return label
    content = re.sub(r'\[([^\]\n]+)\]\(([^)\n]*)\)', extract, body)
    if re.search(r'<[!/?a-z]|\]\(|\x60{3}|\{\{|javascript:|data:', content, re.I):
        p.hold('text', 'Review embedded content in the source. No markup was imported.', path)
        return {}
    p.note('text', 'approximate', 'Preserve text and link labels. Verify appearance and destinations.', path)
    return dict(text=content, links=links)


def _dashboard(p, root, assets, out):
    row = root['definition']
    p.unsupported(row, 'dashboard')
    aliases = {}
    for tab in _list(row.get('tabs', [])):
        uid = tab.get('uuid') or 'slug:' + _digest([root['asset_id'], 'tab', tab.get('slug')])
        out['tabs'].append(dict(tab_id=uid, **_take(tab, 'name', 'slug', 'order', 'hidden')))
    tiles, placements = _list(row.get('tiles', [])), _list(root['placements'])
    _require(len(tiles) == len(placements), 'placement_count')
    for tile, place in zip(tiles, placements):
        uid, kind = place['tile_id'], place['tile_type']
        _require(_text(uid) and uid not in aliases and kind == tile['type']
                 and uid == (tile.get('uuid') or 'slug:' + _digest([root['asset_id'], 'tile', tile.get('tileSlug')])),
                 'invalid_placement')
        aliases[uid] = uid
        if tile.get('tileSlug'):
            _require(tile['tileSlug'] not in aliases or aliases[tile['tileSlug']] == uid, 'ambiguous_tile_slug')
            aliases[tile['tileSlug']] = uid
        path = 'tile/' + quote(uid, safe='')
        props = _dict(tile.get('properties', {}))
        layout = _take(tile, 'x', 'y', 'w', 'h')
        positioned = len(layout) == 4 and all(type(v) in (float, int) and math.isfinite(v)
                                              and (v > 0 if k in ('w', 'h') else v >= 0)
                                              for k, v in layout.items())
        p.note('layout', 'equivalent' if positioned else 'approximate',
               'Preserved source grid.' if positioned else 'Confirm missing tile dimensions.', path)
        plan = dict(tile_id=uid, tab_id=place['tab_id'], tile_type=kind, layout=layout if positioned else {},
                    presentation=_take(props, 'title', 'hideTitle', 'hideFrame', 'size', 'textAlign'))
        if kind in ('saved_chart', 'sql_chart'):
            chart = assets.get(('chart', place['chart_id']))
            if not chart or ('chart:' + chart['asset_id']) not in root['dependencies']:
                p.hold('identity', 'Resolve the saved chart identity.', path)
            else:
                plan.update(_chart(p, chart, path))
        elif kind in ('heading', 'markdown'):
            plan.update(_text_tile(p, props, path))
        else:
            p.note('embed', 'blocked', 'Review unsupported embedded tile.', path, optional=True, owner='Content owner')
        out['tiles'].append(plan)
    out['filters'] = _controls(p, row.get('filters', {}), out['tiles'], aliases)


def translate(inventory, wave, model_report, *, exclusions=None):
    """Build private proposals only for confirmed roots. A new wave requires fresh exclusions."""
    assets, roots = _scope(inventory, wave, model_report)
    remaining = {} if exclusions is None else _dict(exclusions).copy()
    items, output = {}, []
    for key in roots:
        p = _Proposal(key, model_report, remaining, items)
        root = assets[key]
        p.check(root)
        if inventory['coverage'] != 'complete' or inventory['issues']:
            p.hold('identity', 'Reconcile partial inventory and unresolved dependencies.')
        out = dict(asset_type=p.kind, asset_id=p.uid, title=root['title'], destination=wave['destination'],
                   source_sha256=root['content_sha256'], tiles=[], tabs=[], filters=[])
        if p.kind == 'dashboard':
            _dashboard(p, root, assets, out)
        else:
            out['tiles'].append(dict(tile_id=p.uid, **_chart(p, root, 'standalone')))
        if not out['tiles']:
            p.hold('empty', 'No source tiles to translate.')
        output.append(out)
    _require(not remaining, 'unknown_or_stale_exclusion')
    proposal = dict(schema='lightdash-content.v1', assets=output, items=list(items.values()),
                    blockers=[key for key, item in items.items() if item['status'] == 'blocked'],
                    wave_sha256=model_report['wave_sha256'], model_report_sha256=_digest(model_report),
                    target_write_authority=False, migration_accepted=False, execution_performed=False,
                    native_validation='not_run')
    return json.loads(json.dumps(proposal, allow_nan=False))
