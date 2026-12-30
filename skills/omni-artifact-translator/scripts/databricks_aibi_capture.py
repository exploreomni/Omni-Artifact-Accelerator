"""Private structural inventory for a supplied Lakeview draft. No I/O or execution.

The caller retains the exact bytes and supplies independently reviewed scope.
All source text, SQL, layout specifications and links remain inert evidence.
An inventory carries no live access, binding or publication authority.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re


SCHEMA = 'databricks-aibi-inventory.v1'
MAX_BYTES = 8 * 1024 * 1024
MAX_INVENTORY_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 48
MAX_ITEMS = 150_000
MAX_ASSETS = 500
_PRIVATE = {'authorization', 'apikey', 'clientsecret', 'password', 'accesstoken',
            'refreshtoken', 'token', 'cookie', 'setcookie', 'privatekey', 'credentials',
            'personalaccesstoken', 'omniapitoken', 'databrickstoken'}


def _need(ok, code):
    if not ok:
        raise ValueError('databricks_aibi.' + code)


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _stamp(value):
    _need(_text(value) and 'T' in value, 'timestamp_required')
    try:
        result = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
        if result.tzinfo:
            return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError('databricks_aibi.invalid_timestamp') from None
    raise ValueError('databricks_aibi.timezone_required')


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError('databricks_aibi.invalid_json') from None


def _digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _bounded(inventory):
    # Account for duplicated display and query metadata in the handoff to DMA.
    stack = [(inventory, 0)]
    remaining, chars = MAX_ITEMS, MAX_INVENTORY_BYTES
    while stack:
        node, depth = stack.pop()
        remaining -= 1
        _need(remaining >= 0 and depth <= MAX_DEPTH, 'structure_limit')
        if type(node) in (dict, list):
            _need(len(node) + len(stack) <= remaining, 'structure_limit')
            if type(node) is dict:
                _need(all(type(k) is str for k in node), 'invalid_key')
                chars -= sum(map(len, node))
                _need(chars >= 0, 'split_oversized_scope')
                _pairs(node.items())
                node = node.values()
            stack.extend((item, depth + 1) for item in node)
        elif type(node) is str:
            chars -= len(node)
            _need(chars >= 0, 'split_oversized_scope')
        else:
            _need(node is None or type(node) in (int, float, bool), 'invalid_json')
    size = len(_json(inventory))
    _need(size <= MAX_INVENTORY_BYTES, 'split_oversized_scope')
    return size


def _pairs(pairs):
    output = {}
    for name, value in pairs:
        _need(name not in output, 'duplicate_key')
        _need(re.sub('[^a-z]', '', name.lower()) not in _PRIVATE, 'private_material')
        output[name] = value
    return output


def _integer(value):
    _need(len(value) <= 128, 'numeric_limit')
    return int(value)


def _decode(text):
    # Bound depth and object count before allocation. Ignore punctuation in strings.
    depth = items = 0
    quoted = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif quoted and char == '\\':
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char in '[{,':
            items += 1
            depth += char != ','
            _need(depth <= MAX_DEPTH and items <= MAX_ITEMS, 'structure_limit')
        elif not quoted and char in ']}':
            depth -= 1
            _need(depth >= 0, 'invalid_json')
    try:
        result = json.loads(text, object_pairs_hook=_pairs, parse_int=_integer)
    except (ValueError, RecursionError) as error:
        if str(error).startswith('databricks_aibi.'):
            raise
        raise ValueError('databricks_aibi.invalid_json') from None
    _need(type(result) is dict, 'object_required')
    _json(result)  # Also reject non-finite numbers and unpaired Unicode surrogates.
    return result


def _rows(parent, name):
    values = parent.get(name, [])
    _need(type(values) is list and all(type(value) is dict for value in values), 'invalid_' + name)
    return values


def _identity(row, seen, kind):
    value = row.get('name')
    _need(_text(value) and value not in seen, 'missing_or_duplicate_' + kind)
    seen.add(value)
    return value


def _compare(expected, observed, issues):
    if expected is None:
        issues.add('independent_listing_required')
        return
    _need(type(expected) is dict and len(expected) <= MAX_ITEMS, 'invalid_listing')
    remaining = MAX_ITEMS - len(expected)
    for page, widgets in expected.items():
        _need(_text(page) and type(widgets) is list and len(widgets) <= remaining
              and all(map(_text, widgets)) and len(set(widgets)) == len(widgets), 'invalid_listing')
        remaining -= len(widgets)
        if page not in observed:
            issues.add('missing_page:' + page)
            continue
        for name in set(widgets) - observed[page]:
            issues.add('missing_widget:' + page + '/' + name)
        for name in observed[page] - set(widgets):
            issues.add('unexpected_widget:' + page + '/' + name)
    for page in observed.keys() - expected.keys():
        issues.add('unexpected_page:' + page)


# A GET response contains the draft definition as JSON text. The published
# metadata endpoint and workspace transfer wrappers are different contracts.
_GET_KEYS = {'dashboard_id', 'display_name', 'path', 'create_time', 'update_time', 'warehouse_id',
             'etag', 'serialized_dashboard', 'lifecycle_state', 'parent_path'}
_ROOT_KEYS = {'pages', 'datasets', 'uiSettings', 'parameters', 'filters', 'displayName', 'settings'}
_CONTROLS = {'filter-single-select', 'filter-multi-select', 'filter-date-picker',
             'filter-date-range-picker', 'filter-text-entry', 'range-slider'}
_WIDGETS = {'counter': 2, 'table': 2, 'bar': 3, 'line': 3, **dict.fromkeys(_CONTROLS, 2)}


def _source(raw):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, 'invalid_size_or_type')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('databricks_aibi.utf8_required') from None
    definition, envelope = _decode(text), {}
    if 'serialized_dashboard' in definition:
        envelope = definition
        _need(envelope.keys() <= _GET_KEYS and _text(envelope.get('dashboard_id'))
              and type(envelope['serialized_dashboard']) is str, 'invalid_dashboard_response')
        _need(envelope.get('lifecycle_state', 'ACTIVE') == 'ACTIVE', 'inaccessible_dashboard')
        for name in ('create_time', 'update_time'):
            if name in envelope:
                _stamp(envelope[name])
        definition = _decode(envelope['serialized_dashboard'])
    _need('pages' in definition, 'missing_pages')
    _need(not {'version', 'schemaVersion', 'dashboardVersion'} & definition.keys(), 'unsupported_version')
    _need(definition.keys() <= _ROOT_KEYS, 'unsupported_envelope')
    return definition, envelope


def _dataset(row, names, issues):
    name = _identity(row, names, 'dataset')
    sql = row.get('query')
    if 'queryLines' in row:
        lines = row['queryLines']
        _need(type(lines) is list and all(type(line) is str for line in lines), 'invalid_query_lines')
        joined = ''.join(lines)
        _need('query' not in row or sql == joined, 'conflicting_queries')
        sql = joined
    _need(sql is None or type(sql) is str, 'invalid_sql')
    source = row.get('source', {})
    _need(type(source) is dict, 'invalid_dataset_source')
    declared = row.get('datasetType', row.get('type', source.get('type')))
    _need(declared is None or _text(declared), 'invalid_dataset_type')
    aliases = {'sql': 'sql', 'query': 'sql', 'table': 'table', 'view': 'view',
               'localmetricview': 'local_metric_view', 'catalogmetricview': 'catalog_metric_view'}
    kind = aliases.get(declared.lower().replace('_', ''), 'unknown') if declared else (
        'sql' if sql and sql.strip() else 'unknown')
    objects = set()
    for obj in (row, source):
        for key in ('tableName', 'viewName', 'metricViewName', 'fullName'):
            if key in obj:
                _need(_text(obj[key]), 'invalid_object_name')
                objects.add(obj[key])
    if source and _text(source.get('name')):
        objects.add(source['name'])
    if kind == 'unknown' or (kind == 'sql' and not (sql and sql.strip())):
        issues.add('unresolved_dataset:' + name)
    elif kind != 'sql' and not objects:
        issues.add('source_object_required:' + name)
    return dict(id=name, sql=sql, kind=kind, source_objects=sorted(objects),
                fields=_rows(row, 'fields') + _rows(row, 'columns'),
                parameters=_rows(row, 'parameters'), definition=row)


def _references(value, key):
    if type(value) is list:
        for item in value:
            yield from _references(item, key)
    elif type(value) is dict:
        for name, child in value.items():
            if name == key:
                _need(_text(child), 'invalid_reference')
                yield child
            else:
                yield from _references(child, key)


def _placement(entry, page, widgets, datasets, issues):
    widget = entry.get('widget')
    _need(type(widget) is dict, 'widget_required')
    name = _identity(widget, widgets, 'widget')
    page_id = page['name']
    location = page_id + '/' + name
    position = entry.get('position')
    if not (type(position) is dict and all(type(position.get(k)) is int and position[k] >= minimum
             for k, minimum in (('x', 0), ('y', 0), ('width', 1), ('height', 1)))):
        issues.add('unverified_position:' + location)

    spec = widget.get('spec', {})
    _need(type(spec) is dict, 'invalid_spec')
    kind = spec.get('widgetType', 'unknown')
    _need(_text(kind), 'invalid_widget_type')
    if 'multilineTextboxSpec' in widget or 'textbox_spec' in widget or 'textboxSpec' in widget:
        _need(not spec, 'conflicting_widget_kind')
        kind = 'text'
    elif 'imageSpec' in widget or kind == 'image':
        kind = 'image'
        issues.add('image_reference_only:' + location)
    elif kind not in _WIDGETS:
        issues.add('unsupported_widget:' + location)
    elif type(spec.get('version')) is not int or spec['version'] != _WIDGETS[kind]:
        issues.add('unsupported_widget_version:' + location)

    queries = _rows(widget, 'queries')
    query_names = set()
    bindings = []
    for item in queries:
        query_id = _identity(item, query_names, 'query')
        query = item.get('query')
        _need(type(query) is dict, 'invalid_query')
        if not _text(query.get('datasetName')):
            issues.add('unresolved_query:' + location + '/' + query_id)
        for key in ('fields', 'parameters'):
            values = _rows(query, key)
            if kind in _CONTROLS and values:
                bindings.append(dict(query_id=query_id, dataset_id=query.get('datasetName'),
                                     type=key, values=values))
    if set(_references(spec, 'queryName')) - query_names:
        issues.add('unresolved_query_binding:' + location)
    refs = set(_references(widget, 'datasetName'))
    if kind in _WIDGETS and not refs:
        issues.add('missing_dataset_reference:' + location)
    for missing in refs - datasets:
        issues.add('missing_dataset:' + location + '/' + missing)
    control = None
    if kind in _CONTROLS:
        scope = 'global' if page.get('pageType') == 'PAGE_TYPE_GLOBAL_FILTERS' else 'page'
        control = dict(scope=scope, bindings=bindings)
        if not bindings:
            issues.add('unresolved_control:' + location)
    return dict(id='placement:' + _digest([page_id, name]), page_id=page_id, widget_id=name,
                kind=kind, dataset_ids=sorted(refs), queries=queries, control=control,
                position=position, definition=entry)


def _layout(definition, dataset_ids, issues):
    pages, placements = [], []
    seen, observed = set(), {}
    for page in _rows(definition, 'pages'):
        page_id = _identity(page, seen, 'page')
        observed[page_id] = set()
        if page.get('pageType', 'PAGE_TYPE_CANVAS') not in ('PAGE_TYPE_CANVAS', 'PAGE_TYPE_GLOBAL_FILTERS'):
            issues.add('unsupported_page_type:' + page_id)
        layout = _rows(page, 'layout')
        if not layout:
            issues.add('empty_layout:' + page_id)
        placement_ids = []
        for entry in layout:
            placement = _placement(entry, page, observed[page_id], dataset_ids, issues)
            placement_ids.append(placement['id'])
            placements.append(placement)
        pages.append(dict(id=page_id, placement_ids=placement_ids, layout_present='layout' in page,
                          metadata={k: v for k, v in page.items() if k != 'layout'}))
    if not pages:
        issues.add('no_pages')
    return pages, placements, observed


def _inventory(instance, assets):
    assets = sorted(assets, key=lambda item: item['asset_id'])
    ids = [asset['asset_id'] for asset in assets]
    _need(len(set(ids)) == len(ids), 'duplicate_dashboard')
    single = len(assets) == 1
    issues = sorted({issue if single else asset['asset_id'] + ':' + issue
                     for asset in assets for issue in asset['issues']})

    def aggregate(key):
        if single:
            return assets[0][key]
        value = _digest([[item['asset_id'], item[key]] for item in assets])
        return 'batch:' + value if key == 'revision' else value

    output = dict(schema=SCHEMA, platform='databricks_aibi', access='approved_export', instance=instance,
                  scope='dashboard:' + ids[0] if single else 'batch:' + _digest(ids),
                  captured_at=max((asset['captured_at'] for asset in assets), key=_stamp),
                  version='draft', revision=aggregate('revision'), source_sha256=aggregate('source_sha256'),
                  normalized_sha256=aggregate('normalized_sha256'), issues=issues,
                  coverage='partial' if issues else 'complete', assets=assets)
    _bounded(output)
    return output


def _project(definition, expected):
    issues, names = set(), set()
    datasets = [_dataset(row, names, issues) for row in _rows(definition, 'datasets')]
    pages, placements, observed = _layout(definition, names, issues)
    _compare(expected, observed, issues)
    dependencies = set(names)
    for placement in placements:
        dependencies.update(placement['dataset_ids'])
    return dict(issues=sorted(issues), dependencies=sorted('dataset:' + name for name in dependencies),
                metadata={k: v for k, v in definition.items() if k not in ('pages', 'datasets')},
                datasets_present='datasets' in definition, expected=deepcopy(expected),
                pages=pages, placements=placements, datasets=datasets)


def capture(raw: bytes, *, instance, captured_at, dashboard_id=None, revision=None, title=None,
            expected=None, version='draft'):
    """Catalog one draft. A supplied ID and revision are assertions by the caller.

    Supply expected={page_name: [widget_name, ...]} from an independent review.
    Coverage describes this structural review only. A provisional ID is local to
    the evidence and must never be used to select a live resource.
    """
    _need(_text(instance) and not any(c in instance for c in '/\\@'), 'workspace_reference_required')
    _stamp(captured_at)
    _need(version == 'draft', 'draft_only')
    _need(all(v is None or _text(v) for v in (dashboard_id, revision, title)), 'invalid_metadata')
    definition, envelope = _source(raw)
    native_id = envelope.get('dashboard_id')
    etag = envelope.get('etag')
    _need('etag' not in envelope or _text(etag), 'invalid_revision')
    _need(not dashboard_id or not native_id or dashboard_id == native_id, 'dashboard_mismatch')
    _need(not revision or not etag or revision == etag, 'revision_mismatch')
    source_sha256 = hashlib.sha256(raw).hexdigest()
    normalized = _digest(definition)
    identity = dashboard_id or native_id or 'local:' + normalized
    label = title or envelope.get('display_name', definition.get('displayName', identity))
    _need(_text(label), 'invalid_title')

    asset = dict(asset_type='dashboard', asset_id=identity, title=label, version=version,
                 revision=revision or etag or 'local:' + source_sha256,
                 provisional=dashboard_id is None or revision is None,
                 source_format='get_dashboard' if envelope else 'lvdash',
                 captured_at=captured_at, source_updated_at=envelope.get('update_time'),
                 source_sha256=source_sha256, normalized_sha256=normalized, **_project(definition, expected))
    return _inventory(instance, [asset])


def _verify_asset(asset):
    _need(asset.get('asset_type') == 'dashboard' and asset.get('version') == 'draft'
          and type(asset.get('provisional')) is bool and asset.get('source_format') in ('lvdash', 'get_dashboard')
          and all(_text(asset.get(k)) for k in ('asset_id', 'title', 'revision', 'captured_at'))
          and all(_text(asset.get(k)) and re.fullmatch('[0-9a-f]{64}', asset[k])
                  for k in ('normalized_sha256', 'source_sha256')), 'invalid_asset')
    _stamp(asset['captured_at'])
    if asset.get('source_updated_at') is not None:
        _stamp(asset['source_updated_at'])
    # Reconstruct the original tree, distinguishing an omitted array from [].
    _need(type(asset['metadata']) is dict, 'invalid_metadata')
    definition = dict(asset['metadata'], pages=[])
    if asset['datasets_present']:
        definition['datasets'] = [row['definition'] for row in _rows(asset, 'datasets')]
    entries = {row['id']: row['definition'] for row in _rows(asset, 'placements')}
    for row in _rows(asset, 'pages'):
        _need(type(row['metadata']) is dict and type(row['placement_ids']) is list, 'invalid_page')
        page = dict(row['metadata'])
        if row['layout_present']:
            page['layout'] = [entries.pop(uid) for uid in row['placement_ids']]
        definition['pages'].append(page)
    _need(not entries and definition.keys() <= _ROOT_KEYS and _digest(definition) == asset['normalized_sha256'],
          'inconsistent_definition')
    projected = _project(definition, asset['expected'])
    header = {'asset_type', 'asset_id', 'title', 'version', 'revision', 'provisional', 'source_format',
              'captured_at', 'source_updated_at', 'source_sha256', 'normalized_sha256'}
    _need(asset.keys() == header | projected.keys()
          and _digest({k: asset[k] for k in projected}) == _digest(projected), 'inconsistent_projection')


def validate_inventory(inventory):
    """Check structural consistency. The host verifies byte and inventory pins separately."""
    _bounded(inventory)
    _need(type(inventory) is dict and _text(inventory.get('instance'))
          and not any(c in inventory['instance'] for c in '/\\@'), 'invalid_inventory')
    assets = _rows(inventory, 'assets')
    _need(0 < len(assets) <= MAX_ASSETS, 'invalid_batch')
    try:
        for asset in assets:
            _verify_asset(asset)
    except (KeyError, TypeError, IndexError):
        raise ValueError('databricks_aibi.invalid_asset') from None
    _need(inventory == _inventory(inventory['instance'], assets), 'inconsistent_inventory')
    return inventory


def combine(inventories):
    """Combine same-workspace single-dashboard captures without expanding scope."""
    _need(type(inventories) in (list, tuple) and 0 < len(inventories) <= MAX_ASSETS, 'invalid_batch')
    instance = None
    assets = []
    total = 0
    for item in inventories:
        validate_inventory(item)
        _need(len(item['assets']) == 1, 'single_inventory_required')
        if instance is None:
            instance = item['instance']
        _need(instance == item['instance'], 'workspace_mismatch')
        total += len(_json(item))
        _need(total <= MAX_INVENTORY_BYTES, 'split_oversized_scope')
        assets.append(deepcopy(item['assets'][0]))
    return _inventory(instance, assets)
