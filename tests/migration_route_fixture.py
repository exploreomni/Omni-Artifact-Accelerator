"""Synthetic, cross-host observation pins. No tenant access."""
from hashlib import sha256
import json


def save(directory, source, target):
    index = {'schema_version': 1}
    for key, data in [('source', source), ('target', target)]:
        raw = json.dumps(data, sort_keys=True).encode()
        path = directory / (key + '.json')
        path.write_bytes(raw)
        index[key] = {'path': path.name, 'sha256': sha256(raw).hexdigest()}
    path = directory / 'assessment.json'
    path.write_text(json.dumps(index), encoding='utf-8')
    return path


def with_cases(source):
    rows = [{'orders.day': '2026-01-12', 'orders.amount': 17}]
    cases = {}
    for action in (('default', 'changed', 'reset') if source['controls'] else ('default',)):
        key = action if action == 'default' else action + '-orders.day'
        cases[key] = dict(complete=True, evidence_ref='observed-' + key, rows=[] if action == 'changed' else rows,
                          state={c['id']: c[action] for c in source['controls']},
                          context=dict(timezone='UTC', data_watermark='v5', population='regional'))
    return dict(source, persona='analyst', cases=cases, original_sha256='a' * 64)


def capture(directory):
    semantics = dict(fields=['orders.day', 'orders.amount'], formulas=['sum(amount)'], joins=[],
                     grain='day', nulls='preserve', dates='UTC', filters=['orders.day'], access='regional')
    source = dict(platform='sigma', asset_type='workbook', source_ids=['orders-book'], revision='v5',
                  via='export', authorization_ref='source-read', kind='definition', audience='analysts',
                  page='summary', tile='sales', query_id='orders-query', lineage_ref='orders.source',
                  queries=1, visible_tiles=1, placements=1, semantics=semantics,
                  behavior=dict(writeback=False, actions=False, embeds=False, hidden_dependencies=False,
                                pivots=False, custom_workflow=False, shared_controls=False, layout_required=False,
                                role_dependent=False, unresolved_calculations=False),
                  controls=[dict(id='orders.day', label='Order date', kind='date_range', target='sales',
                                 default=['2026-01-01', '2026-01-31'], changed=['2026-01-01', '2026-01-10'],
                                 reset=['2026-01-01', '2026-01-31'])])
    target = dict(tenant='https://test.example', model='orders-model', topic='orders', connection='warehouse',
                  revision='v8', via='mcp', authorization_ref='topic-read', semantics=json.loads(json.dumps(semantics)),
                  capabilities=dict(transport='mcp', verification_ref='host-check', dashboard=True,
                                    editable_workbook=True, tab_filters=True))
    return save(directory, source, target), source, target
