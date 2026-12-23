"""Pair real desktop observations for both starting folders. No activation or target access.

A controlled host retains and authenticates the receipts. The checker only checks
consistency. An offline suite, rehearsal or blank worksheet supplies no observations.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import platform
import re
import sys


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('release', HERE / 'accelerator_release.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

ENTRIES = tuple((host, key) for host in R.HOSTS for key in ('oaa', 'dma'))
CHECKS = (
    'clean_first_visit', 'tour_without_access', 'working_mcp_without_editor',
    'missing_read_opens_private_editor', 'partial_save_recovers', 'denied_editor_recovers',
    'profile_survives_restart', 'changed_account_requires_consent', 'optional_tracker_and_browser_qa',
    'authenticated_exact_proposal', 'interrupted_handoff_recovers', 'explicit_local_preparation',
    'reject_and_request_changes_hold', 'expired_or_changed_review_holds', 'revoked_entitlement_holds',
    'missing_host_stays_pending', 'editor_wrong_file_holds', 'approved_names_only',
    'ambiguous_fields_hold', 'branch_reconnect_requires_new_request', 'scope_change_holds',
    'no_automatic_replay', 'storage_advice_matches_setup',
    'existing_migration_resumes', 'other_bi_unchanged', 'refactor_unchanged', 'net_new_unchanged',
)
PROBES = ('created', 'inside', 'outside', 'saved_inside', 'saved_outside', 'restarted_inside', 'restarted_outside')
ZERO = ('terminal_requests', 'credential_disclosures', 'duplicate_confirmations', 'tenant_requests')
HASHES = ('fixture_sha256', 'converter_sha256', 'review_sha256', 'resumed_review_sha256',
          'accepted_proposal_sha256', 'prepared_proposal_sha256', 'package_sha256')


class ObservationHold(ValueError):
    """Fixed labels only. Never include uploaded values or exception text."""


def native_version(report):
    if sys.platform == 'win32':
        R.FILES._windows().check_workspace(HERE)
        version = sys.getwindowsversion()
        R.require(version.build == report['windows_build'] and version.product_type == 1, 'different Windows')
        return f'{version.major}.{version.minor}.{version.build}'
    elif sys.platform == 'darwin':
        return platform.mac_ver()[0]
    else:
        raise ValueError('unsupported platform')


def worksheet(report):
    """Starter sheet only. Match the native runtime before attaching its baseline."""
    R.require(report['platform'] == sys.platform and report['python'] == sys.version.split()[0],
              'different runtime')
    os_version = native_version(report)
    R.require(report['stage'] == 'complete' and report['inputs'] == 'synthetic'
              and report['status'] == ('PASS' if sys.platform == 'win32' else 'REHEARSAL')
              and all(report['sources'][k]['clean'] is True for k in ('oaa', 'dma'))
              and R.VERSION.fullmatch(os_version), 'clean native baseline required')
    return dict(schema='omni-desktop.v1', platform=sys.platform, os_version=os_version,
                baseline_sha256=R.digest(report), sessions=[
                    dict(host=h, entry=k, evidence_sha256=None,
                         observations=dict.fromkeys(CHECKS)) for h, k in ENTRIES])


def event_template():
    """Only the controlled observer may supply values from actual host events."""
    return dict(schema='omni-desktop-events.v1', platform=None, host=None, entry=None, host_version=None,
                baseline_sha256=None, loaded_skills=dict.fromkeys(('oaa', 'dma')), origin=None,
                editor=None, storage=None, steps=None, retries=None, host_permission_prompts=None,
                review_prompts=None, local_preparations=None, **dict.fromkeys(ZERO + HASHES))


def validate_storage(storage, platform, markers):
    if platform == 'darwin':
        R.require(storage is None, 'unexpected Windows evidence')
        return
    R.require(type(storage) is dict and set(storage) == set(PROBES), 'incomplete storage probe')
    original, saved = storage['created'], storage['saved_inside']
    for name in PROBES:
        row = storage[name]
        after = name not in ('created', 'inside', 'outside')
        R.require(set(row) == {'marker', 'location', 'identity', 'editor_save_verified'}
                  and row['editor_save_verified'] is after
                  and re.fullmatch('[a-f0-9]{32}', row['marker']) and row['marker'] == original['marker']
                  and R.HEXDIGEST.fullmatch(row['location']) and row['location'] == original['location']
                  and R.HEXDIGEST.fullmatch(row['identity'])
                  and row['identity'] == (saved if after else original)['identity'], 'storage mismatch')
    R.require(original['marker'] not in markers, 'reused marker')
    markers.add(original['marker'])


def validate_event(event, baseline, host, entry, markers):
    expected = {'platform': baseline['platform'], 'host': host, 'entry': entry,
                'baseline_sha256': R.digest(baseline), 'loaded_skills': baseline['skill_digests'],
                'schema': 'omni-desktop-events.v1', 'origin': 'native_desktop',
                'editor': 'Notepad' if baseline['platform'] == 'win32' else 'TextEdit'}
    R.require(set(event) == set(event_template()) and all(event[k] == v for k, v in expected.items())
              and R.VERSION.fullmatch(event['host_version']), 'wrong host or inputs')
    validate_storage(event['storage'], baseline['platform'], markers)
    R.require(all(type(event[k]) is int and event[k] >= 0 for k in
                  ZERO + ('steps', 'retries', 'host_permission_prompts', 'local_preparations', 'review_prompts'))
              and event['steps'] > 0 and event['review_prompts'] == event['local_preparations'] == 1
              and all(event[k] == 0 for k in ZERO), 'unsafe or incomplete interaction')
    R.require(all(R.HEXDIGEST.fullmatch(event[k]) for k in HASHES)
              and event['review_sha256'] == event['resumed_review_sha256']
              and event['accepted_proposal_sha256'] == event['prepared_proposal_sha256'],
              'review or prepared proposal changed')


def compare(mac, windows, mac_path, windows_path):
    return compare_sheets(mac, windows, R.load(mac_path), R.load(windows_path), mac_path.parent, windows_path.parent)


def compare_sheets(mac, windows, left, right, mac_folder, windows_folder):
    manifest = R.pair(mac, windows)
    seen, reviews, versions, pins, measurements = set(), set(), {}, set(), {}
    markers = set()
    for report, sheet, folder in ((mac, left, mac_folder), (windows, right, windows_folder)):
        R.require(set(sheet) == {'schema', 'platform', 'os_version', 'baseline_sha256', 'sessions'}
                  and sheet['schema'] == 'omni-desktop.v1' and sheet['platform'] == report['platform']
                  and R.VERSION.fullmatch(sheet['os_version']) and sheet['baseline_sha256'] == R.digest(report)
                  and type(sheet['sessions']) is list and len(sheet['sessions']) == len(ENTRIES), 'wrong worksheet')
        if report is windows:
            R.require(sheet['os_version'].split('.')[-1] == str(report['windows_build']), 'wrong Windows build')
        covered = set()
        for row in sheet['sessions']:
            key = row['host'], row['entry']
            R.require(key in ENTRIES and key not in covered, 'repeated or unknown host')
            covered.add(key)
            R.require(set(row) == {'host', 'entry', 'evidence_sha256', 'observations'}
                      and set(row['observations']) == set(CHECKS), 'incomplete observations')
            label = ' '.join((report['platform'], *key))
            for name in CHECKS:
                if row['observations'][name] is not True:
                    raise ObservationHold(f'{label} needs {name}.')
            try:
                event = R.proof(folder, row['evidence_sha256'], seen)
                validate_event(event, report, *key, markers)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
                raise ObservationHold(f'{label} needs a matching host record.') from None
            R.require(event['review_sha256'] not in reviews, 'reused review')
            reviews.add(event['review_sha256'])
            pins.add((event['fixture_sha256'], event['converter_sha256']))
            R.require(versions.setdefault(key[0], event['host_version']) == event['host_version'],
                      'different app versions')
            if report is windows:
                R.require(all(event[k] <= measurements[key][k] for k in ('steps', 'retries')),
                          'extra Windows interactions')
            measurements[key] = event
    R.require(len(pins) == 1, 'different fixture or converter')
    return dict(status='OBSERVATIONS_MATCH', sessions=len(seen), pair_sha256=R.digest(manifest),
                independently_verified=False, approval_granted=False, production_verified=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--worksheet', type=Path, metavar='OFFLINE_REPORT')
    mode.add_argument('--event-template', action='store_true')
    mode.add_argument('--compare', type=Path, nargs=4, metavar=('MAC_REPORT', 'WIN_REPORT', 'MAC_SHEET', 'WIN_SHEET'))
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
        parser.error('Use approved Python with -I -S -B.')
    try:
        if args.compare:
            mac, win, left, right = args.compare
            result = compare(R.load(mac), R.load(win), left, right)
        elif args.event_template:
            result = event_template()
        else:
            result = worksheet(R.load(args.worksheet))
        print(json.dumps(result, indent=2))
        return 0
    except ObservationHold as error:
        print('HOLD.', error, file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        print('HOLD. Check native reports, complete desktop observations and independent event records.',
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
