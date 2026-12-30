"""Private Databricks AI/BI drift report. Never authorize a write.

The coordinator authenticates a fresh read and the latest publication ledger
independently, scoped to the confirmed wave and Omni account. These records
contain only opaque references and digests. A digest establishes continuity,
not freshness. The host includes all item properties in content, every position
and parent in placement, and remaining document details in structure.
"""
import importlib.util
from pathlib import Path
import re


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                             Path(__file__).with_name('databricks_aibi_migration.py'))
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)

_WAVE = {'schema', 'mode', 'method', 'treatment', 'selection', 'source_version', 'scope_sha256',
         'source_platform', 'engagement_id', 'coordinator', 'instance', 'destination', 'model_id',
         'selected', 'source_revision', 'model_revision', 'coverage', 'source_sha256', 'inventory_sha256',
         'semantic_sha256', 'target_sha256', 'receipt_sha256', *flow.OFFLINE}
_ENVELOPE = {'schema', 'wave_sha256', 'account_id', 'origin', 'coverage', 'documents'}
_BINDING = {'asset_type', 'asset_id', 'destination', 'document_id', 'folder_id', 'owner_id'}
_DOCUMENT = _BINDING | {'revision', 'items', 'structure_sha256'}
_ITEM = {'target_id', 'content_sha256', 'placement_sha256'}
_CHANGES = ('added', 'edited', 'removed', 'moved', 'external')


class _Invalid(ValueError):
    pass


def _need(ok, reason):
    if not ok:
        raise _Invalid(reason)


def _selection(wave):
    _need(type(wave) is dict and wave.keys() == _WAVE and wave.get('schema') == 'databricks-aibi-wave.v1'
          and wave.get('mode') == 'migration' and wave.get('method') == 'accelerator'
          and wave.get('source_platform') == 'databricks_aibi' and wave.get('treatment') == 'preserve'
          and wave.get('source_version') == 'draft' and wave.get('coordinator') in ('oaa', 'dma')
          and wave.get('destination') in ('app', 'dashboard', 'multiple')
          and wave.get('selection') in ('selected', 'batch')
          and all(flow._text(wave.get(k)) for k in ('engagement_id', 'instance', 'source_revision',
                                                    'model_id', 'model_revision'))
          and all(flow._pin(wave.get(k + '_sha256')) for k in ('inventory', 'source', 'semantic', 'target', 'receipt'))
          and wave.get('scope_sha256') == wave['inventory_sha256'] and wave['target_sha256'] != flow.digest(None)
          and all(wave.get(k) is False for k in flow.OFFLINE), 'confirmed_wave_required')
    _need(wave.get('coverage') == 'complete' and not wave['source_revision'].startswith('local:'),
          'incomplete_wave')
    rows = wave.get('selected')
    _need(type(rows) is list and 0 < len(rows) <= 500 and (wave['selection'] == 'batch' or len(rows) == 1),
          'selection_required')
    selected = []
    for row in rows:
        _need(type(row) is dict and row.keys() == {'asset_type', 'asset_id', 'priority'}
              and row['asset_type'] == 'dashboard' and flow._text(row['asset_id'])
              and not row['asset_id'].startswith('local:') and type(row['priority']) is int
              and row['priority'] > 0 and row['asset_id'] not in selected, 'ambiguous_selection')
        selected.append(row['asset_id'])
    return selected


def _items(rows, publication):
    _need(type(rows) is list and (rows or not publication), 'item_coverage_required')
    expected = _ITEM | {'origin'} if publication else _ITEM
    result = {}
    for row in rows:
        _need(type(row) is dict and row.keys() == expected and flow._text(row['target_id'])
              and flow._pin(row['content_sha256']) and flow._pin(row['placement_sha256']), 'invalid_item')
        _need(not publication or row['origin'] in ('generated', 'external'), 'unknown_ownership')
        _need(row['target_id'] not in result, 'ambiguous_item')
        result[row['target_id']] = row
    return result


def _index(snapshot, wave_pin, destination, selected, *, publication):
    name = 'publication' if publication else 'live'
    _need(type(snapshot) is dict and snapshot.keys() == _ENVELOPE
          and snapshot['schema'] == 'databricks-aibi-' + name + '.v1', name + '_evidence_required')
    _need(snapshot['wave_sha256'] == wave_pin, name + '_scope_mismatch')
    _need(flow._text(snapshot['account_id']), 'omni_account_required')
    origin = snapshot['origin']
    _need(flow._text(origin) and re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::443)?', origin)
          and all(re.fullmatch('[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?', part)
                  for part in origin[8:].removesuffix(':443').split('.')), 'invalid_omni_origin')
    rows = snapshot['documents']
    _need(snapshot['coverage'] == 'complete' and type(rows) is list and len(rows) <= len(selected),
          name + '_coverage_required')
    indexed, seen, absences = {}, set(), set()
    for row in rows:
        _need(type(row) is dict and _BINDING <= row.keys() and row['asset_type'] == 'dashboard'
              and flow._text(row['asset_id']) and row['asset_id'] in selected
              and row['asset_id'] not in indexed, 'ambiguous_source_binding')
        _need(flow._text(row['folder_id']) and flow._text(row['owner_id'])
              and row['destination'] in ('app', 'dashboard')
              and destination in ('multiple', row['destination']), 'destination_mismatch')
        if not publication:
            _need('draft_id' in row and (row['draft_id'] is None or flow._text(row['draft_id'])),
                  'draft_state_required')
        doc = row['document_id']
        if doc is None:
            _need(not publication and row.keys() == _BINDING | {'absence_sha256', 'draft_id'}
                  and flow._pin(row['absence_sha256']) and row['absence_sha256'] not in absences,
                  'fresh_absence_required')
            absences.add(row['absence_sha256'])
            indexed[row['asset_id']] = row, {}
        else:
            _need(row.keys() == (_DOCUMENT if publication else _DOCUMENT | {'draft_id'})
                  and flow._text(doc) and flow._text(row['revision']) and flow._pin(row['structure_sha256']),
                  'incomplete_document')
            _need(doc not in seen, 'ambiguous_target_document')
            seen.add(doc)
            indexed[row['asset_id']] = row, _items(row['items'], publication)
    _need(publication or len(indexed) == len(selected), 'live_coverage_required')
    return indexed


def _changes(items, saved):
    for key in sorted(items.keys() | saved.keys()):
        changes = []
        if key not in saved:
            changes.append('added')
        else:
            if saved[key]['origin'] == 'external':
                changes.append('external')
            if key not in items:
                changes.append('removed')
            else:
                if items[key]['content_sha256'] != saved[key]['content_sha256']:
                    changes.append('edited')
                if items[key]['placement_sha256'] != saved[key]['placement_sha256']:
                    changes.append('moved')
        if changes:
            yield key, changes


def _compare_document(wave, live, now, previous, counts):
    current, items = now
    target = flow.digest([live['origin'], live['account_id'], wave['model_id'], current['destination'],
                          current['folder_id'], current['owner_id'], current['document_id'],
                          current.get('absence_sha256')])
    issues, affected = set(), []
    if current['draft_id'] is not None:
        issues.add('open_draft')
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
            for key, changes in _changes(items, saved):
                affected.append(dict(item_sha256=flow.digest([target, key]), issues=changes))
                for code in changes:
                    counts[code] += 1
                    issues.add('item_' + code)
    status = 'blocked' if issues else ('initial' if previous is None else 'unchanged')
    counts[status] += 1
    return dict(asset_id=current['asset_id'], destination=current['destination'], target_sha256=target,
                status=status, issues=sorted(issues), items=affected)


def compare(wave, live, receipt):
    """Return a bounded comparison only. An absent document still needs a complete ledger."""
    summary = dict.fromkeys(('selected', 'initial', 'unchanged', 'blocked', *_CHANGES), 0)
    result = dict(schema='databricks-aibi-drift.v1', wave_sha256=None, live_sha256=None, receipt_sha256=None,
                  account_id=None, blockers=[], summary=summary, documents=[], **flow.OFFLINE)
    try:
        result['wave_sha256'] = flow.digest(wave)
        selected = _selection(wave)
        summary['selected'] = len(selected)
        result['live_sha256'] = flow.digest(live)
        result['receipt_sha256'] = flow.digest(receipt)
        args = result['wave_sha256'], wave['destination'], set(selected)
        now = _index(live, *args, publication=False)
        old = _index(receipt, *args, publication=True)
        _need(live['origin'] == receipt['origin'], 'omni_origin_changed')
        _need(live['account_id'] == receipt['account_id'], 'omni_account_changed')
        result['account_id'] = live['account_id']
        result['documents'] = [_compare_document(wave, live, now[k], old.get(k), summary) for k in selected]
        issues = {issue for doc in result['documents'] for issue in doc['issues']}
    except _Invalid as error:
        issues = {str(error)}
    except (ValueError, TypeError, RecursionError, OverflowError):
        issues = {'invalid_evidence'}
    if not result['documents']:
        summary['blocked'] = summary['selected']
    result['blockers'] = ['databricks_aibi.drift.' + code for code in sorted(issues)]
    return result
