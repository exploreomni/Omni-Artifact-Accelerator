"""Synthetic first-wave workbook exercise. Use only a trusted local companion checkout."""
import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

XML = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
# Type, text ID, decision, tier, order, owner, expected exclusion reason
CASES = (
    ('dashboard', '0007', 'Migrate', 'Tier 1', '3', 'Team A', None),
    ('look', '0007', 'Migrate', 'Tier 1', '2', 'Team B', None),
    ('dashboard', '0010', 'Defer', 'Tier 1', '1', 'Team A', 'deferred'),
    ('dashboard', '0011', 'Retire', 'Tier 1', '1', 'Team A', 'retired'),
    ('dashboard', '0012', 'Needs review', 'Tier 1', '1', 'Team A', 'needs_review'),
    ('dashboard', '0013', '', 'Tier 1', '1', 'Team A', 'no_decision'),
    ('dashboard', '0014', 'Migrate', 'Tier 2', '1', 'Team A', 'later_tier'),
    ('dashboard', '0015', 'Migrate', 'Tier 1', '1', '', 'missing_owner'),
    ('dashboard', '0016', 'Migrate', 'Tier 1', '', 'Team A', 'invalid_priority'),
    ('dashboard', '0017', 'Migrate', 'Tier 1', '1', 'Team A', 'already_migrated'),
)
EXPECTED = [('look', '0007'), ('dashboard', '0007')]


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*args, error=None):
    proc = subprocess.run([str(x) for x in args], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=150)
    if error:
        check(proc.returncode != 0 and error in (proc.stdout + proc.stderr),
              f'Expected rejection {error!r}, got {proc.returncode}: {proc.stderr[-1200:]}')
        return None
    check(proc.returncode == 0, f'Command failed ({proc.returncode}): {proc.stderr[-1500:]} {proc.stdout[-500:]}')
    return proc.stdout.strip()


def encoded(obj):
    return json.dumps(obj, indent=2, ensure_ascii=True).encode('utf-8')


def read_json(file):
    return json.loads(Path(file).read_bytes())


def keys(rows):
    return [(a['asset_type'], a['asset_id']) for a in rows]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def edit_customer_workbook(raw):
    # Emulate customer edits independently of both importers, preserving other sheets.
    expected_rows = {(r[0], r[1]): r for r in CASES}
    found = set()
    part = 'xl/worksheets/sheet1.xml'
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(buf, 'w') as dst:
        sheet = ET.fromstring(src.read(part))
        rows = sheet.find(XML + 'sheetData').findall(XML + 'row')
        strings = []
        if 'xl/sharedStrings.xml' in src.namelist():
            strings = [''.join(s.itertext()) for s in ET.fromstring(src.read('xl/sharedStrings.xml'))]

        def cell_value(cell):
            if cell.get('t') == 's':
                return strings[int(cell.findtext(XML + 'v'))]
            return ''.join(cell.itertext()).strip()

        def col(cell):
            return re.match('[A-Z]+', cell.attrib['r']).group()

        headers = {col(c): cell_value(c) for c in rows[0]}
        for row in rows[1:]:
            cells = {headers[col(c)]: c for c in row}
            key = (cell_value(cells['Asset type']), cell_value(cells['Source ID']))
            if key == ('', ''):
                continue
            check(key in expected_rows and key not in found, f'Unexpected prefilled asset {key}')
            found.add(key)
            kind, ident, decision, tier, rank, owner, _ = expected_rows[key]
            check(cell_value(cells['Asset title']) == f'Synthetic {kind} {ident}', 'Incorrect prefilled title')
            check(all(not cell_value(cells[k]) for k in ('Scope decision', 'Priority order', 'Business owner')),
                  'Customer selections already populated')
            edits = {'Scope decision': decision, 'Priority tier': tier, 'Priority order': rank, 'Business owner': owner}
            if ident == '0013':
                edits['QA decision'] = 'Approve'
            if ident == '0017':
                edits['Date migrated'] = '2026-01-01'
            for field, value in edits.items():
                if value:
                    cell = cells[field]
                    for child in list(cell):
                        cell.remove(child)
                    cell.set('t', 'inlineStr')
                    ET.SubElement(ET.SubElement(cell, XML + 'is'), XML + 't').text = value
        check(found == set(expected_rows), 'Missing prefilled rows')
        for member in src.infolist():
            dst.writestr(member, ET.tostring(sheet, encoding='utf-8', xml_declaration=True)
                         if member.filename == part else src.read(member))
    return buf.getvalue()


def exercise(oaa_root, dma_root, scratch):
    source = scratch / 'source'
    source.mkdir()
    (source / 'orders.sql').write_text('select 1 as order_id', encoding='utf-8')
    inventory = scratch / 'inventory.json'
    inventory.write_bytes(encoded({'platform': 'Looker', 'instance': 'demo.invalid', 'scope': 'synthetic',
        'captured_at': '2026-01-02T00:00:00Z', 'coverage': 'complete',
        'looker_review': {'schema':'looker-source-status.v1', 'instance':'demo.invalid', 'scope':'synthetic',
            'captured_at':'2026-01-02T00:00:00Z', 'model_id':'synthetic', 'model_revision':'r1',
            'evidence_sha256':'a'*64, 'live_topics':['orders'], 'stale_after_days':30,
            'observations':[{'asset_type':'dashboard', 'asset_id':'0007', 'topics':['orders','fees'],
                'captured_at':'2026-01-02T00:00:00Z', 'source_status':'present', 'last_used':'2025-11-01'}]},
        'assets': [{'asset_type': kind, 'asset_id': ident, 'title': f'Synthetic {kind} {ident}'}
                   for kind, ident, *_ in CASES]}))
    dma_script = dma_root / 'skills/data-model-accelerator/scripts/guided_workflow.py'
    oaa_script = oaa_root / 'skills/omni-artifact-accelerator/scripts/analyst_project.py'
    dma_root, project = scratch / 'dma', scratch / 'oaa'
    python = (sys.executable, '-I', '-S', '-B')

    def dma(action, *args, error=None):
        out = run(*python, dma_script, action, '--run', dma_root, '--no-render', '--json', *args, error=error)
        return json.loads(out) if out else None

    def workbook(action, *args):
        return dma('migration-workbook', '--action', action, *args)['migration_workbook']

    started = dma('start', '--repo', source, '--set', 'engagement_type=migration', '--set',
                  'migration_scope=full_dashboard', '--inventory', inventory, '--source-evidence',
                  'approved_retained_inventory', '--source-ref', 'synthetic retained export')
    check(started['migration_workbook']['status'] == 'offered', 'Workbook offer missing')
    tracker = Path(workbook('create')['tracker'])
    blank = read_json(workbook('preview')['preview']['path'])
    check(not blank['proposed'] and len(blank['held']) == len(CASES), 'Blank workbook proposed assets')
    original = tracker.read_bytes()
    edited = edit_customer_workbook(original)
    # Retain the protected file and its ACL, as an in-place edit would.
    with tracker.open('r+b') as stream:
        stream.write(edited)
        stream.truncate()
    review = read_json(workbook('preview')['preview']['path'])
    check(keys(review['proposed']) == EXPECTED, 'Incorrect first-wave membership or ordering')
    by_asset = {(r['asset_type'],r['asset_id']):r for r in review['source_review']['assets']}
    observed = by_asset['dashboard','0007']
    check(observed['covered_topics']==['orders'] and observed['uncovered_topics']==['fees'] and
          observed['usage']=='stale' and not observed['retirement_authorized'] and
          by_asset['look','0007']['usage']=='unknown', 'Source review lost typed identity or evidence')
    held = {(v['asset_type'], v['asset_id']): v['reason'] for v in review['held']}
    check(held == {(r[0], r[1]): r[-1] for r in CASES if r[-1]}, 'Incorrect hold reasons')

    claim_path = scratch / 'claim.json'
    assignments = [{'asset_type': k, 'asset_id': i} for k, i in EXPECTED]
    claim = {'schema_version': 1, 'work_id': 'read-model', 'attempt_id': 'first-attempt',
             'role': 'source_specialist', 'scope_ids': ['orders'], 'source_paths': ['orders.sql'],
             'migration_assets': assignments}
    claim_path.write_bytes(encoded(claim))
    dma('claim-work', '--document', claim_path, error='confirmed current first batch')
    owner_reply = 'synthetic owner decision 1'
    confirmation = workbook('confirm', '--digest', review['preview_sha256'], '--confirmation-ref', owner_reply)['confirmation']
    receipt_file = Path(confirmation['path'])
    receipt = read_json(receipt_file)
    check(receipt['confirmation_ref'] == owner_reply and keys(receipt['assets']) == EXPECTED, 'Incorrect DMA receipt')
    check(receipt['source_review'] == review['source_review'], 'DMA changed the reviewed inventory')
    check(dma('resume')['migration_workbook']['confirmation'] == confirmation, 'DMA lost confirmation on resume')
    claim_path.write_bytes(encoded(dict(claim, migration_assets=[{'asset_type':'dashboard','asset_id':'0010'}])))
    dma('claim-work', '--document', claim_path, error='outside the confirmed first batch')
    claim_path.write_bytes(encoded(claim))
    reserved = dma('claim-work', '--document', claim_path)['last_work_action']
    dispatch = scratch / 'dispatch.json'
    dispatch.write_bytes(encoded({k: reserved[k] for k in ('attempt_id','fingerprint')}))
    packet = dma('prepare-dispatch', '--document', dispatch)['last_work_action']['migration_first_batch']
    # The wave records priority order. A worker packet canonicalizes its assignment by typed ID.
    check(sorted(keys(packet['assets'])) == sorted(EXPECTED) and packet['confirmation_sha256'] == confirmation['sha256'],
          'DMA dispatch failed to bind the exact approved scope')

    run(*python, oaa_script, 'init', '--output', project, '--name', 'Synthetic migration',
        '--mode', 'migration', '--migration-treatment', 'preserve', '--surface', 'dashboard',
        '--branding', 'none', '--selection-policy', 'conversation-evidence-v1')
    spec = importlib.util.spec_from_file_location('production_project_writer', oaa_script)
    project_io = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(project_io)
    def save(relative, data):
        path = project / relative
        project_io.private_write(path, data, replace=path.exists())

    def oaa(action, error=None, **options):
        request_path = 'requests/workbook-test.json'
        save(request_path, encoded(dict(action=action, **options)))
        out = run(*python, oaa_script, 'migration-workbook', '--project', project, '--request', request_path, error=error)
        return json.loads(out) if out else None

    save('inputs/inventory.json', inventory.read_bytes())
    save('inputs/tracker.xlsx', tracker.read_bytes())
    save('inputs/wave.json', receipt_file.read_bytes())
    oaa('observe', access='approved_export', source='inputs/inventory.json', reference='synthetic retained export')
    oaa('use_existing', tracker='inputs/tracker.xlsx')
    preview = oaa('preview')
    check(preview == review, 'OAA preview did not exactly match DMA')
    check(oaa('status')['status'] == 'preview', 'Unconfirmed OAA state')
    dropped = dict(receipt, assets=receipt['assets'][:1])
    save('inputs/wrong.json', encoded(dropped))
    # The only decision reference and digest available to OAA are from DMA's retained receipt.
    reuse = {'digest': receipt['preview_sha256'], 'confirmation_ref': receipt['confirmation_ref']}
    oaa('confirm', handoff='inputs/wrong.json', error='handoff_confirmation_mismatch', **reuse)
    altered = dict(receipt, source_review=dict(receipt['source_review'], model_revision='other'))
    save('inputs/altered.json', encoded(altered))
    oaa('confirm', handoff='inputs/altered.json', error='handoff_confirmation_mismatch', **reuse)
    check(oaa('status')['status'] == 'preview', 'Changed handoff incorrectly enabled work')
    adopted = oaa('confirm', handoff='inputs/wave.json', **reuse)
    check(read_json(project / adopted['wave']['path']) == receipt, 'OAA retained a different receipt')
    again = oaa('confirm', handoff='inputs/wave.json', **reuse)
    check(again == adopted, 'Replaying the same handoff changed state')
    check(oaa('status')['wave'] == adopted['wave'], 'OAA lost confirmed wave on restart')
    archived_plan = json.loads(run(*python, oaa_script, 'plan', '--project', project))
    check(archived_plan['stage_gates']['migration_workbook']['status'] == 'confirmed', 'OAA plan lost decision')
    check(tracker.read_bytes() == edited and (project / 'inputs/tracker.xlsx').read_bytes() == edited,
          'Approved workbook changed during adoption')
    # Use the released synthetic startup fixture for the worker role. Retain current CLI policies.
    fixture_spec = importlib.util.spec_from_file_location('synthetic_startup', oaa_root / 'tests/stage_gate_fixture.py')
    fixture = importlib.util.module_from_spec(fixture_spec)
    fixture_spec.loader.exec_module(fixture)
    fixture.bootstrap(project, project_io, experience=True, app_release=True, historical_migration=False)
    assignment = {'schema_version':1, 'task_id':'scope-test', 'domain_id':'pilot', 'stage':'discovery',
                  'role':'artifact-translator', 'scope_ids':['inventory'], 'objective':'Inspect the assigned source',
                  'outputs':['deliverables/findings.json'], 'acceptance':['Verify the assigned typed identity'],
                  'dependency_paths':[], 'unknowns':[], 'authoring_mode':'provisional'}
    task_file = 'requests/test-assignment.json'
    packet_path = 'tasks/test-packet.json'
    # Use the normal public packet CLI and a fresh subprocess for every attempt.
    def oaa_packet(assets, error=None):
        save(task_file, encoded({'role':'artifact-translator', 'inputs':['contracts/metrics.json'],
                                 'output':packet_path, 'assignment':dict(assignment, migration_assets=assets)}))
        return run(*python, oaa_script, 'work-prepare', '--project', project,
                   '--request', project / task_file, error=error)
    oaa_packet([{'asset_type':'dashboard','asset_id':'0010'}], error='asset_outside_confirmed_wave')
    check(not (project / packet_path).exists(), 'Held asset received a worker packet')
    oaa_packet(assignments[:1])
    worker_packet = read_json(project / packet_path)
    check(keys(worker_packet['migration_assets']) == EXPECTED[:1] and worker_packet['migration_wave'] == adopted['wave'],
          'OAA worker received assets beyond its assignment or an unexpected wave')
    save('inputs/tracker.xlsx', original)
    stale = oaa('status')
    check(stale['status'] == 'review_required' and 'wave' not in stale, 'Changed input kept original approval active')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='Workbook test ') as directory:
        exercise(Path(__file__).resolve().parents[1], args.dma_checkout.resolve(), Path(directory).resolve())
    print('Priority workbook journey passed')
