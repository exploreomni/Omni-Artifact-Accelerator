"""Read-only Lightdash proposal comparison. There is no overwrite or approval path.

The host authenticates the latest publication ledger and independently reads the
current target, including ownership, destination and every item. It binds a fresh
negative lookup to a typed source and target before reporting an absent document.
Content covers the entire item (query, code, configuration and metadata). Placement
includes every instance, container, position and order. Structure covers everything
outside items. Digests protect continuity, never authenticity or write permission.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit


_SCOPE = ('engagement_id', 'instance', 'project_id', 'model_id')
_ENVELOPE = {'schema', *_SCOPE, 'origin', 'coverage', 'documents'}
_BINDING = {'asset_type', 'asset_id', 'destination', 'folder_id', 'owner_id', 'document_id'}
_DOCUMENT = _BINDING | {'revision', 'structure_sha256', 'items'}
_ITEM = {'target_id', 'content_sha256', 'placement_sha256'}
_CHANGES = ('added', 'edited', 'removed', 'moved', 'external')


class _Invalid(ValueError):
    pass


def _need(condition, reason):
    if not condition:
        raise _Invalid(reason)


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value == value.strip()


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    _need(len(raw) <= 16 * 1024 * 1024, 'split_oversized_scope')
    return hashlib.sha256(raw).hexdigest()


def _asset(row):
    _need(type(row) is dict and row.get('asset_type') in ('chart', 'dashboard')
          and _text(row.get('asset_id')), 'typed_source_required')
    return row['asset_type'], row['asset_id']


def _selection(wave):
    _need(type(wave) is dict and wave.get('schema') == 'lightdash-wave.v1'
          and wave.get('mode') == 'migration' and wave.get('method') == 'accelerator'
          and wave.get('source_platform') == 'lightdash' and wave.get('coordinator') in ('dma', 'oaa')
          and wave.get('destination') in ('app', 'dashboard', 'multiple')
          and all(_text(wave.get(k)) for k in (*_SCOPE, 'source_revision'))
          and re.fullmatch('lightdash:[a-f0-9]{64}', wave['instance'])
          and all(_pin(wave.get(k + '_sha256')) for k in ('inventory', 'source', 'semantic', 'target', 'receipt'))
          and wave.get('target_write_authority') is False and wave.get('migration_accepted') is False,
          'confirmed_lightdash_wave_required')
    _need(wave.get('coverage') == 'complete' and wave.get('issues') == [], 'incomplete_wave')
    rows = wave.get('selected')
    _need(type(rows) is list and 0 < len(rows) <= 512, 'selection_required')
    keys = [_asset(row) for row in rows]
    _need(len(set(keys)) == len(rows) and all(type(r.get('priority')) is int and r['priority'] > 0
          and r.get('confirmed', True) is True and r.get('decision', 'Migrate') == 'Migrate' for r in rows),
          'ambiguous_selection')
    return keys


def _items(document, publication):
    rows = document['items']
    _need(type(rows) is list and (rows or not publication), 'item_coverage_required')
    expected = _ITEM | {'origin'} if publication else _ITEM
    result = {}
    for row in rows:
        _need(type(row) is dict and row.keys() == expected and _text(row['target_id'])
              and _pin(row['content_sha256']) and _pin(row['placement_sha256']), 'invalid_item')
        _need(not publication or row['origin'] in ('generated', 'external'), 'unknown_ownership')
        _need(row['target_id'] not in result, 'ambiguous_item')
        result[row['target_id']] = row
    return result


def _index(snapshot, wave, selected, *, publication):
    name = 'publication' if publication else 'live'
    _need(type(snapshot) is dict and snapshot.keys() == _ENVELOPE
          and snapshot['schema'] == 'lightdash-' + name + '.v1', name + '_evidence_required')
    _need(all(snapshot[k] == wave[k] for k in _SCOPE), name + '_scope_mismatch')
    origin = snapshot['origin']
    _need(_text(origin) and re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::443)?', origin)
          and all(re.fullmatch('[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?', part)
                  for part in urlsplit(origin).hostname.split('.')), 'invalid_omni_origin')
    rows = snapshot['documents']
    _need(snapshot['coverage'] == 'complete' and type(rows) is list and len(rows) <= len(selected),
          name + '_coverage_required')
    indexed, seen, absences = {}, set(), set()
    for row in rows:
        key = _asset(row)
        _need(key in selected and key not in indexed, 'ambiguous_source_binding')
        _need(_BINDING <= row.keys() and _text(row['folder_id']) and _text(row['owner_id'])
              and row['destination'] in ('app', 'dashboard')
              and wave['destination'] in ('multiple', row['destination']), 'destination_mismatch')
        doc = row['document_id']
        if doc is None:
            _need(not publication and row.keys() == _BINDING | {'absence_sha256'}
                  and _pin(row['absence_sha256']) and row['absence_sha256'] not in absences,
                  'fresh_absence_required')
            absences.add(row['absence_sha256'])
            indexed[key] = row, {}
        else:
            _need(row.keys() == _DOCUMENT and _text(doc) and _text(row['revision'])
                  and _pin(row['structure_sha256']), 'incomplete_document')
            _need(doc not in seen, 'ambiguous_target_document')
            seen.add(doc)
            indexed[key] = row, _items(row, publication)
    _need(publication or len(indexed) == len(selected), 'live_coverage_required')
    return indexed


def _compare_document(wave, origin, live, previous, counts):
    current, items = live
    source = _digest([wave['instance'], wave['project_id'], *_asset(current)])
    target = _digest([origin, wave['model_id'], current['destination'], current['folder_id'],
                      current['owner_id'], current['document_id']])
    issues, affected = set(), []
    if current['document_id'] is None:
        if previous is not None:
            issues.add('document_removed')
    elif previous is None:
        issues.add('missing_publication_receipt')
    else:
        prior, saved = previous
        if any(current[k] != prior[k] for k in _BINDING):
            issues.add('document_binding_changed')
        else:
            if prior['revision'] != current['revision']:
                issues.add('document_revision_changed')
            if prior['structure_sha256'] != current['structure_sha256']:
                issues.add('document_structure_changed')
            for tid in sorted(items.keys() | saved.keys()):
                changes = []
                if tid not in saved:
                    changes.append('added')
                else:
                    if saved[tid]['origin'] == 'external':
                        changes.append('external')
                    if tid not in items:
                        changes.append('removed')
                    else:
                        if items[tid]['content_sha256'] != saved[tid]['content_sha256']:
                            changes.append('edited')
                        if items[tid]['placement_sha256'] != saved[tid]['placement_sha256']:
                            changes.append('moved')
                if changes:
                    affected.append(dict(item_sha256=_digest([target, tid]), issues=changes))
                    for code in changes:
                        counts[code] += 1
                        issues.add('item_' + code)
    status = 'blocked' if issues else ('initial' if previous is None else 'unchanged')
    counts[status] += 1
    return dict(source_sha256=source, target_sha256=target, status=status, issues=sorted(issues), items=affected)


def compare(wave, live, receipt):
    """Compare every selected source. Even a first create needs a complete ledger and fresh absence proof."""
    summary = dict.fromkeys(('selected', 'initial', 'unchanged', 'blocked', *_CHANGES), 0)
    result = dict(schema='lightdash-drift.v1', wave_sha256=None, live_sha256=None, receipt_sha256=None,
                  blockers=[], summary=summary, documents=[], target_write_authority=False,
                  migration_accepted=False)
    try:
        selected = _selection(wave)
        summary['selected'] = len(selected)
        result['wave_sha256'] = _digest(wave)
        now = _index(live, wave, selected, publication=False)
        result['live_sha256'] = _digest(live)
        old = _index(receipt, wave, selected, publication=True)
        result['receipt_sha256'] = _digest(receipt)
        _need(live['origin'] == receipt['origin'], 'omni_origin_changed')
        result['documents'] = [_compare_document(wave, live['origin'], now[k], old.get(k), summary)
                               for k in selected]
        issues = {issue for doc in result['documents'] for issue in doc['issues']}
    except _Invalid as error:
        issues = {str(error)}
    except (ValueError, TypeError, RecursionError, OverflowError):
        issues = {'invalid_evidence'}
    if not result['documents']:
        summary['blocked'] = summary['selected']
    result['blockers'] = ['lightdash.drift.' + code for code in sorted(issues)]
    return result
