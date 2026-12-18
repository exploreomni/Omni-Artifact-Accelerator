"""OAA read-only Lightdash capture boundary. The trusted host owns identity and transport."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re


def _load():
    path = Path(__file__).resolve().parents[2] / 'omni-artifact-translator/scripts/lightdash_capture.py'
    spec = importlib.util.spec_from_file_location('lightdash_capture', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


capture = _load().capture
_CODE = {'dashboards': 'dashboardUuid', 'charts': 'savedChartUuid', 'sqlCharts': 'savedSqlUuid'}
_ID = re.compile(r'[A-Za-z0-9_-]{1,256}')


def _require(condition, code):
    if not condition:
        raise ValueError('lightdash.' + code)


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.strip() == value and value.isprintable()


def _read(host, selection, resource, ids, offset):
    # Map to a read-only MCP or CLI operation only when its scope is equivalent.
    # No arbitrary origin, URL, HTTP verb, response-provided next link or command.
    path = '/api/v1/projects/' + selection['project_id'] + '/code/' + resource
    params = {'offset': offset}
    if ids:
        params['ids'] = list(ids)
    try:
        reply = host.read_lightdash_get(deepcopy(selection), path, params)
    except Exception:
        raise ValueError('lightdash.scoped_read_unavailable') from None
    _require(type(reply) is dict and all(reply.get(k) == selection[k] for k in
                                         ('account_id', 'instance', 'project_id', 'revision')),
             'source_identity_changed')
    page = reply.get('page')
    _require(type(page) is dict, 'invalid_page')
    if page.get('status') == 'error':
        return {'status': 'error'}
    result = page.get('results')
    _require(page.get('status') == 'ok' and type(result) is dict and type(result.get(resource)) is list
             and not (set(_CODE).intersection(result) - {resource}), 'unexpected_collection')
    _require(type(result.get('offset')) is int and result['offset'] == offset
             and type(result.get('total')) is int and result['total'] >= 0, 'invalid_offset')
    return deepcopy(page)


def acquire(host, selection, *, identities=None):
    """Fetch only the confirmed project or named ID sets. Return a private snapshot and inventory."""
    keys = {'mode', 'method', 'source_platform', 'account_id', 'instance', 'project_id', 'revision',
            'route', 'scope', 'captured_at', 'resources', 'authorization_ref', 'coverage'}
    _require(type(selection) is dict and set(selection) == keys
             and all(_text(selection[k]) for k in keys - {'resources'})
             and selection['mode'] == 'migration' and selection['method'] == 'accelerator'
             and selection['source_platform'] == 'lightdash' and selection['route'] in ('api', 'mcp', 'cli')
             and selection['coverage'] in ('complete', 'partial')
             and _ID.fullmatch(selection['project_id']), 'invalid_read_scope')
    selection = deepcopy(selection)
    resources = selection['resources']
    _require(type(resources) is dict and resources and resources.keys() <= _CODE.keys(), 'invalid_collection')
    if identities is not None:
        _require(type(identities) is dict and all(type(items) is dict and all(
            _text(slug) and _text(uid) for slug, uid in items.items()) for items in identities.values()),
            'invalid_identities')
    for ids in resources.values():
        _require((ids is None and selection['scope'] == 'project') or
                 (type(ids) is list and 0 < len(ids) <= 512 and all(_text(i) for i in ids)
                  and len(ids) == len(set(ids))), 'explicit_id_scope_required')
    try:
        authorized = host.authorize_lightdash_read(deepcopy(selection))
    except Exception:
        authorized = False
    _require(authorized is True, 'confirm_account_and_scope')
    snapshot = {k: selection[k] for k in ('instance', 'project_id', 'revision', 'scope', 'captured_at', 'coverage')}
    selection_hash = hashlib.sha256(json.dumps(selection, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    snapshot.update(schema='lightdash-snapshot.v1', access='read_only_listing', read_scope_sha256=selection_hash,
                    identities=deepcopy(identities) if identities is not None else {}, pages=[])
    size = 0
    for resource, ids in resources.items():
        offset, seen = 0, set()
        while True:
            _require(len(snapshot['pages']) < 512, 'split_inventory')
            page = _read(host, selection, resource, ids, offset)
            size += len(json.dumps(page, allow_nan=False).encode())
            _require(size <= 16 * 1024 * 1024, 'split_inventory')
            snapshot['pages'].append(page)
            if page['status'] == 'error':
                break
            data = page['results']
            rows = data[resource]
            if ids:
                bindings = snapshot['identities'].get(resource, {})
                for row in rows:
                    _require(type(row) is dict, 'invalid_row')
                    slug = row.get('slug')
                    _require(slug is None or _text(slug), 'invalid_slug')
                    refs = [uid for uid in (row.get('uuid'), row.get(_CODE[resource]), bindings.get(slug))
                            if uid is not None]
                    _require(refs and all(uid == refs[0] and uid in ids for uid in refs), 'outside_requested_ids')
                    seen.add(refs[0])
            offset += len(rows)
            if not rows or offset >= data['total']:
                break
        if ids and seen != set(ids):
            snapshot['coverage'] = 'partial'
    return snapshot, capture(snapshot)
