"""Compare paired offline results and retained operator observations for a Windows release.

No network, subprocess, activation, approval or deployment. The operator authenticates
the host and its receipts independently. Only digests and fixed case names leave this check.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


HERE = Path(__file__).resolve().parent
RUN = module('paired', HERE / 'accelerator_parity.py')
FILES = module('setup', RUN.OAA / 'skills/omni-artifact-accelerator/scripts/accelerator_setup.py')
HOSTS = ('claude_code', 'codex', 'cursor')
# Each item needs matched observations. Never mark a missing case as passed.
CASES = {
    'M1': 'fresh_start local_copy duplicate_copy mixed_pair credentials_free_tour undecided_without_parser resume',
    'M2': 'paths lock interrupted_write short_names_enabled short_names_disabled redirected_workspace '
          'incomplete_peer_recovers app_storage_hold shorter_folder_recheck',
    'M3': 'desktop_excel locked_workbook confirmed_wave changed_scope',
    'M4': 'read_only_handoff missing_evidence altered_hash audience_change',
    'M5': 'saved_queries role_access native_kpi native_bar native_map analyst_visual linked_filters '
          'tooltips date timestamp_dst width_1280 width_1440 draft_conflict',
    'M6': 'sigma domo tableau powerbi other_adapters pagination denied_source resume_capture explicit_importer',
    'M7': 'refactor new_model new_dashboard new_app report_preparation signed_review lint package release approved_runtime_coverage',
    'M8': 'cli mcp expired_credentials wrong_role wrong_tenant changed_revision denied_approval '
          'timeout_before_send timeout_after_send cancellation readback retry rollback '
          'signed_branch_check signed_branch_review reconnect_scope_readback no_write_replay',
    'M9': 'pinned_resume new_pair upgrade_drift rollback_new_start diagnostic',
}
LIVE = {'M5', 'M6', 'M7', 'M8'}
HEXDIGEST = re.compile('[0-9a-f]{64}')
VERSION = re.compile(r'[0-9]+(?:\.[0-9]+){1,3}(?:[-+][a-zA-Z0-9.-]+)?')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    path = FILES._root(path.parent) / path.name
    return json.loads(FILES._read(path, FILES._stat(path), 4 * 1024**2), object_pairs_hook=FILES._distinct,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid number')))


def pair(mac, windows):
    RUN.compare(mac, windows)
    return dict(schema='omni-pair.v1', packages={
        key: dict(revision=mac['sources'][key]['revision'], identity_sha256=mac['skill_digests'][key])
        for key in ('oaa', 'dma')})


def template(manifest):
    return dict(schema='omni-sessions.v2', pair=manifest, pair_sha256=digest(manifest), signed_model_smoke=None,
                desktop=dict(mac=None, windows=None),
                sessions=[dict(host=host, case=case, mode='supervised' if case in LIVE else 'offline',
                               mac=None, windows=None, observations={name: None for name in checks.split()})
                          for host in HOSTS for case, checks in CASES.items()])


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def proof(folder, pin, seen):
    """Pin a separate host-produced JSON receipt by digest, never follow supplied paths."""
    require(type(pin) is str and HEXDIGEST.fullmatch(pin) and pin not in seen, 'missing or repeated evidence')
    seen.add(pin)
    path = FILES._root(folder) / (pin + '.json')
    raw = FILES._read(path, FILES._stat(path), 4 * 1024**2)
    require(hashlib.sha256(raw).hexdigest() == pin, 'changed evidence')
    return json.loads(raw, object_pairs_hook=FILES._distinct,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid number')))


def review(mac, windows, sessions, folder):
    require(len(windows) >= 2, 'both PowerShell editions required')
    manifest = pair(mac, windows[0])
    require(all(pair(mac, other) == manifest for other in windows), 'pair changed')
    require({row['powershell'].split('.')[0] for row in windows} == {'5','7'}, 'PowerShell coverage')
    require(sessions['schema'] == 'omni-sessions.v2' and sessions['pair'] == manifest, 'stale matrix')
    seen, completed = set(), set()
    bound = digest(manifest)
    require(sessions['pair_sha256'] == bound, 'wrong pair digest')
    # The two Windows checkouts reproduce both the working length and the former failure.
    for report in windows:
        units = report['checkout_units']
        require(set(units) == {'oaa', 'dma'} and all(type(n) is int and n > 0 for n in units.values()),
                'missing checkout measurements')
    require({105, 125} <= {r['checkout_units']['dma'] for r in windows}, 'missing checkout boundary')
    timing = module('timing', HERE / 'dashboard_timings.py')
    timing.validate(mac.get('dashboard_timings'), False)
    measured = [w for w in windows if 'dashboard_timings' in w]
    require(measured, 'missing native dashboard measurement')
    for report in measured:
        timing.validate(report['dashboard_timings'], True)
    pins = sessions.get('desktop')
    require(type(pins) is dict and set(pins) == {'mac', 'windows'}, 'missing desktop observations')
    left_sheet, right_sheet = (proof(folder, pins[side], seen) for side in ('mac', 'windows'))
    matches = [report for report in windows if digest(report) == right_sheet.get('baseline_sha256')]
    require(len(matches) == 1, 'missing or ambiguous desktop baseline')
    desktop = module('desktop', HERE / 'desktop_matrix.py')
    observation = desktop.compare_sheets(mac, matches[0], left_sheet, right_sheet, folder, folder)
    smoke = proof(folder, sessions['signed_model_smoke'], seen)
    require(smoke.get('pair_sha256') == bound and smoke.get('status') == 'PASS'
            and smoke.get('operation') == 'native_windows_model_smoke'
            and smoke.get('transport') == 'simulation' and smoke.get('platform') == 'win32',
            'missing Windows signed simulation')
    timings = []
    for row in sessions['sessions']:
        host, case = row['host'], row['case']
        require(host in HOSTS and case in CASES and (host, case) not in completed, 'invalid session')
        mode = 'supervised' if case in LIVE else 'offline'
        names = set(CASES[case].split())
        require(row['mode'] == mode and set(row['observations']) == names, 'missing scenarios')
        left, right = (proof(folder, row[side], seen) for side in ('mac', 'windows'))
        for rec, platform in ((left, 'darwin'), (right, 'win32')):
            require(rec['schema'] == 'omni-observation.v1' and rec['pair_sha256'] == bound and
                    rec['platform'] == platform and rec['host'] == host and rec['case'] == case and
                    rec['mode'] == mode and rec['status'] == 'PASS' and rec['skips'] == []
                    and rec['loaded_skills'] == mac['skill_digests'] and rec['python'] == mac['python']
                    and VERSION.fullmatch(rec['host_version']) and VERSION.fullmatch(rec['os_version'])
                    and set(rec['outcomes']) == names, 'missing or stale session')
            if platform == 'win32':
                require(any(rec['windows_build'] == w['windows_build'] and rec['powershell'] == w['powershell']
                            for w in windows), 'unmatched Windows runtime')
            if case in LIVE:
                require(rec['observed_live'] is True and rec['independent_readback'] is True
                        and type(rec['tenant_requests']) is int and rec['tenant_requests'] > 0
                        and HEXDIGEST.fullmatch(rec['approval_sha256']), 'missing supervised observations')
            else:
                require(rec['observed_live'] is False and rec['tenant_requests'] == 0, 'unexpected live activity')
            require(all(type(rec[k]) is int and rec[k] >= 0 for k in
                        ('steps','repeat_confirmations','retries','first_result_ms','elapsed_ms'))
                    and rec['repeat_confirmations'] == 0 and 0 < rec['first_result_ms'] <= rec['elapsed_ms'],
                    'missing interaction measurements')
            for key in ('fixture_sha256','permissions_sha256','decisions_sha256','model_sha256'):
                require(HEXDIGEST.fullmatch(rec[key]) and rec[key] == left[key], 'inputs or decisions differ')
            for name in names:
                expected = row['observations'][name]
                require(HEXDIGEST.fullmatch(expected) and rec['outcomes'][name] == expected,
                        'missing or different outcome')
        require(left['host_version'] == right['host_version'] and right['steps'] <= left['steps']
                and right['retries'] <= left['retries'], 'extra steps or unmatched host')
        completed.add((host, case))
        timings.append(dict(host=host, case=case, mac_ms=left['elapsed_ms'], windows_ms=right['elapsed_ms'],
                            mac_first_ms=left['first_result_ms'], windows_first_ms=right['first_result_ms']))
    require(completed == {(h, c) for h in HOSTS for c in CASES}, 'incomplete matrix')
    return dict(status='READY_FOR_INDEPENDENT_REVIEW', sessions=len(completed), pair_sha256=bound,
                desktop_sessions=observation['sessions'], timings=timings,
                approval_granted=False, production_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mac', type=Path, required=True)
    parser.add_argument('--windows', type=Path, required=True, action='append')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--manifest', action='store_true')
    mode.add_argument('--template', action='store_true')
    mode.add_argument('--sessions', type=Path)
    args = parser.parse_args()
    try:
        mac, reports = load(args.mac), [load(p) for p in args.windows]
        selected = pair(mac, reports[0])
        require(all(pair(mac, item) == selected for item in reports), 'different pairs')
        if args.sessions:
            result = review(mac, reports, load(args.sessions), args.sessions.parent)
        else:
            result = template(selected) if args.template else selected
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, AttributeError, TypeError, KeyError, RecursionError, OverflowError):
        print('HOLD. Check paired revisions, both shells, session coverage, expected outcomes and receipt hashes.',
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
