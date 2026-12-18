"""Read-only Lightdash inventory from an approved export or captured API responses.

Input is JSON data. The host binds the source, revision and read scope and supplies
stable IDs for slug-only content-as-code exports. No URLs, files, queries or chart
code are opened or executed here. Retain this inventory as private evidence.
"""
from collections import defaultdict
import hashlib
import json
import re


_KINDS = ('spaces', 'charts', 'sqlCharts', 'dashboards', 'virtualViews')
_IDS = {'spaces': 'spaceUuid', 'charts': 'savedChartUuid', 'sqlCharts': 'savedSqlUuid',
        'dashboards': 'dashboardUuid', 'virtualViews': 'virtualViewUuid'}
_CHARTS = {'saved_chart': 'charts', 'sql_chart': 'sqlCharts'}
_SECRET = {'authorization', 'apikey', 'clientsecret', 'password', 'accesstoken',
           'refreshtoken', 'token', 'cookie', 'setcookie', 'privatekey',
              'credentials', 'lightdashapikey', 'omniapitoken', 'personalaccesstoken'}


def _need(ok, code):
    if not ok:
        raise ValueError('lightdash.' + code)


def _text(value):
    return (type(value) is str and 0 < len(value) <= 512 and value.isprintable()
            and value == value.strip())


def _digest(value):
    body = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _clean(obj):
    # Never include an input or the contents of an API error in diagnostics.
    _need(all(re.sub('[^a-z]', '', k.lower()) not in _SECRET for k in obj), 'credential_material')
    return obj


def _rows(parent, key):
    rows = parent.get(key, [])
    _need(type(rows) is list and all(type(r) is dict for r in rows), 'invalid_' + key)
    return rows


def _project(obj, snapshot):
    for key in ('projectUuid', 'project_id'):
        if key in obj:
            _need(obj[key] == snapshot['project_id'], 'project_mismatch')


def _collect(source, issues):
    """Check page windows per collection. Resolve references only after all pages arrive."""
    records = defaultdict(list)
    windows = defaultdict(list)
    pages = _rows(source, 'pages')
    for index, page in enumerate([source, *pages]):
        _project(page, source)
        if index:
            for key in ('instance', 'revision'):
                _need(key not in page or page[key] == source[key], 'page_scope_mismatch')
        if index and page.get('status') == 'error':
            issues.add('inaccessible_page')
            continue
        if index:
            _need(page.get('status') == 'ok' and type(page.get('results')) is dict, 'invalid_page')
        data = page['results'] if index else source
        _project(data, source)
        if data.get('coverage') == 'partial':
            issues.add('partial_source_scope')
        if any(data.get(k) for k in ('missingIds', 'missingSlugs', 'skipped', 'inaccessibleSpaces')):
            issues.add('incomplete_listing')
        if index and not any(k in data for k in _KINDS):
            issues.add('unrecognized_collection')
        for kind in _KINDS:
            if kind not in data:
                continue
            rows = _rows(data, kind)
            path = f'/pages/{index - 1}/results/{kind}' if index else '/' + kind
            for pos, row in enumerate(rows):
                _project(row, source)
                records[kind].append((row, f'{path}/{pos}'))
            # Spaces in a chart/dashboard response are supporting metadata.
            if (index or 'offset' in data or 'total' in data) and kind in ('charts', 'sqlCharts', 'dashboards'):
                offset, total = data.get('offset'), data.get('total')
                if not all(type(n) is int and n >= 0 for n in (offset, total)):
                    issues.add('unverified_pagination')
                else:
                    windows[kind].append((offset, len(rows), total))
    for kind, chunks in windows.items():
        seen = 0
        total = chunks[0][2]
        for offset, count, declared in sorted(chunks):
            if seen != offset or declared != total or (total and not count):
                issues.add('inconsistent_pages:' + kind)
            seen += count
        if seen != total:
            issues.add('incomplete_pages:' + kind)
    if not any(kind in records for kind in ('dashboards', 'charts', 'sqlCharts')):
        issues.add('missing_content')
    return records


def _catalog(records, bindings, issues):
    objects = {}
    aliases = defaultdict(set)
    conflicts = set()
    for kind, rows in records.items():
        ids = bindings.get(kind, {})
        _need(type(ids) is dict and all(_text(k) and _text(v) for k, v in ids.items()), 'invalid_identities')
        for row, path in rows:
            slug = row.get('slug')
            _need(slug is None or _text(slug), 'invalid_slug')
            refs = [v for v in (row.get('uuid'), row.get(_IDS[kind]), ids.get(slug)) if v is not None]
            _need(all(map(_text, refs)), 'invalid_resource_id')
            if len(set(refs)) != 1:
                issues.add('unresolved_identity:' + path)
                conflicts.update((kind, v) for v in refs)
                continue
            uid = refs[0]
            key = kind, uid
            if slug:
                aliases[kind, slug].add(uid)
            if key in objects:
                if objects[key][0] != row:
                    conflicts.add(key)
                elif kind != 'spaces':
                    issues.add('duplicate_resource:' + path)
                continue
            objects[key] = row, path
    for key in conflicts:
        objects.pop(key, None)
        issues.add('conflicting_identity:' + key[0])
    for key, refs in aliases.items():
        if len(refs) > 1:
            issues.add('ambiguous_slug:' + key[0])
    return objects, aliases


def _resolve(aliases, kind, uid, slug):
    if uid is not None and not _text(uid):
        return None
    if slug is None:
        return uid
    if not _text(slug):
        return None
    options = aliases.get((kind, slug), set())
    if len(options) != 1 or (uid and uid not in options):
        return None
    return next(iter(options))


def _tables(value):
    """Keep explicit table/explore references, including filter targets and merged queries."""
    if type(value) is dict:
        for key, child in value.items():
            if key in ('tableName', 'exploreName') and _text(child):
                yield child
            elif type(child) in (dict, list):
                yield from _tables(child)
    elif type(value) is list:
        for item in value:
            yield from _tables(item)


def _placement_id(dashboard_id, kind, uid, slug):
    # Portable tiles and tabs can be slug-only. The key is local to this dashboard
    # and cannot become an independent workbook identity.
    if uid is None and _text(slug):
        return 'slug:' + _digest([dashboard_id, kind, slug])
    return uid if _text(uid) else None


def _placements(dashboard_id, dashboard, charts, aliases, issues, tables, dependencies):
    tabs = set()
    tab_slugs = defaultdict(set)
    for tab in _rows(dashboard, 'tabs'):
        slug = tab.get('slug')
        uid = _placement_id(dashboard_id, 'tab', tab.get('uuid'), slug)
        if not uid or uid in tabs:
            issues.add('invalid_tab_id')
            continue
        tabs.add(uid)
        if _text(slug):
            if ('tabs', slug) in tab_slugs:
                issues.add('ambiguous_tab_slug')
            tab_slugs['tabs', slug].add(uid)
    tiles = set()
    tile_slugs = set()
    placements = []
    if 'tiles' not in dashboard:
        issues.add('missing_tiles')
    for tile in _rows(dashboard, 'tiles'):
        slug, kind = tile.get('tileSlug'), tile.get('type')
        uid = _placement_id(dashboard_id, 'tile', tile.get('uuid'), slug)
        if not uid or uid in tiles:
            issues.add('invalid_tile_id')
        else:
            tiles.add(uid)
        if _text(slug):
            if slug in tile_slugs:
                issues.add('ambiguous_tile_slug')
            tile_slugs.add(slug)
        tab = _resolve(tab_slugs, 'tabs', tile.get('tabUuid'), tile.get('tabSlug'))
        if (tile.get('tabUuid') is not None or tile.get('tabSlug') is not None) and tab not in tabs:
            issues.add('unresolved_tab')
        chart_id = None
        _need(_text(kind), 'invalid_tile_type')
        if kind in _CHARTS:
            bucket = _CHARTS[kind]
            props = tile.get('properties', {})
            _need(type(props) is dict, 'invalid_tile_properties')
            chart_id = _resolve(aliases, bucket, props.get(_IDS[bucket]), props.get('chartSlug'))
            chart = charts.get((bucket, chart_id))
            if chart_id:
                dependencies.add('chart:' + chart_id)
            if not chart:
                issues.add('unresolved_chart')
            else:
                tables.update(chart['tables'])
                if chart['issues']:
                    issues.add('incomplete_chart:' + chart_id)
        elif kind not in ('heading', 'markdown', 'loom'):
            issues.add('unsupported_tile_dependency')
        placements.append(dict(tile_id=uid, tab_id=tab, chart_id=chart_id, tile_type=kind))
    return placements


def capture(snapshot):
    """Return a migration-register inventory. Unverified identity is never replaced by a title."""
    _need(type(snapshot) is dict and snapshot.get('schema') == 'lightdash-snapshot.v1', 'snapshot_required')
    _need(snapshot.get('access', 'approved_export') in ('approved_export', 'read_only_listing'), 'invalid_access')
    _need(all(_text(snapshot.get(k)) for k in ('instance', 'project_id', 'revision', 'captured_at', 'scope')),
          'capture_identity_required')
    _need(snapshot.get('coverage') in ('complete', 'partial'), 'coverage_required')
    try:
        # Detach from caller-owned mutable values and reject non-JSON values.
        data = json.loads(json.dumps(snapshot, allow_nan=False), object_hook=_clean)
        digest = _digest(data)
    except (ValueError, TypeError, RecursionError) as error:
        if str(error) == 'lightdash.credential_material':
            raise
        raise ValueError('lightdash.invalid_snapshot') from None
    issues = set()
    ids = data.get('identities', {})
    _need(type(ids) is dict and set(ids) <= set(_KINDS), 'invalid_identities')
    records = _collect(data, issues)
    catalog, aliases = _catalog(records, ids, issues)
    instance = 'lightdash:' + _digest([data['instance'], data['project_id']])
    assets = []
    charts = {}
    # Build both chart indexes first. A dashboard can refer to a later response page.
    ordered = sorted(catalog, key=lambda key: (key[0] == 'dashboards', key))
    for kind, uid in ordered:
        row, path = catalog[kind, uid]
        if kind in ('spaces', 'virtualViews'):
            continue
        if kind in ('charts', 'sqlCharts') and ('charts', uid) in catalog and ('sqlCharts', uid) in catalog:
            issues.add('ambiguous_chart_identity')
            continue
        missing = set()
        name = row.get('name')
        if not _text(name):
            issues.add('missing_title:' + path)
            continue
        space = _resolve(aliases, 'spaces', row.get('spaceUuid'), row.get('spaceSlug'))
        if ('spaces', space) not in catalog:
            missing.add('unresolved_space')
        tables = set(_tables(row))
        dependencies = set()
        placements = []
        if kind == 'dashboards':
            placements = _placements(uid, row, charts, aliases, missing, tables, dependencies)
        elif kind == 'charts':
            config = row.get('chartConfig')
            query = row.get('metricQuery')
            if (type(query) is not dict or not (_text(row.get('tableName')) or _text(query.get('exploreName')))
                    or not all(type(query.get(k, [])) is list for k in ('metrics', 'dimensions'))):
                missing.add('incomplete_metric_query')
            if type(config) is not dict or not _text(config.get('type')):
                missing.add('missing_chart_config')
            elif config['type'] == 'data_app_viz':
                missing.add('custom_chart_type_review')
        elif not isinstance(row.get('sql'), str) or not row['sql'].strip():
            missing.add('missing_sql')
        dependencies.update('table:' + table for table in tables)
        asset = dict(asset_type='dashboard' if kind == 'dashboards' else 'chart',
                     asset_id=uid, title=name, slug=row.get('slug'), space_id=space,
                     source_type=kind, revision=data['revision'], content_sha256=_digest(row),
                     evidence=path, definition=row, placements=placements, tables=sorted(tables),
                     dependencies=sorted(dependencies), issues=sorted(missing))
        if kind != 'dashboards':
            charts[kind, uid] = asset
        assets.append(asset)
        issues.update(f'{problem}:{path}' for problem in missing)
    _need(len(assets) <= 100000, 'inventory_too_large')
    auxiliary = {group: {key: obj for (kind, key), (obj, _) in catalog.items() if kind == group}
                 for group in ('spaces', 'virtualViews')}
    return dict(schema='lightdash-inventory.v1', platform='lightdash', instance=instance,
                project_id=data['project_id'], revision=data['revision'], scope=data['scope'],
                captured_at=data['captured_at'], source_sha256=digest,
                access=data.get('access', 'approved_export'), issues=sorted(issues),
                coverage='partial' if issues else 'complete', assets=assets, **auxiliary)
