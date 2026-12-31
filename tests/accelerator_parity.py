"""Run offline checks against two trusted local accelerator checkouts.

No cloning, install, credential discovery or external service is needed.
A portable rehearsal never qualifies Windows. A native run requires clean commits.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


OAA = Path(__file__).resolve().parents[1]
DMA = OAA.parent / 'Data-Model-Accelerator'
PY = [sys.executable, '-I', '-S', '-B']
# Pinned counts catch accidental test loss or discovery changes. The first seven
# suites cover the 88 governance checks, including 9 NTFS cases.
GOVERNANCE = (
    ('oaa', 'test_windows_files', 10),
    ('dma', 'test_windows_handoff_files', 4),
    ('oaa', 'looker_workbook_journey', 3),
    ('oaa', 'test_looker_workbook_audit', 29),
    ('dma', 'test_looker_workbook_plan', 16),
    ('oaa', 'test_looker_row_limits', 14),
    ('dma', 'test_looker_promotion', 12),
)
# First-party, synthetic checks only. Never install readers as part of parity.
DEPENDENCIES = (
    ('oaa', 'test_dependency_review', 12),
    ('dma', 'test_dependency_review', 12),
    ('dma', 'test_document_readers', 11),
    ('dma', 'test_dependency_profiles', 9),
)
NATIVE_FILE_TESTS = frozenset({
    'test_dacl_paths_and_no_clobber_directory_publish',
    'test_shared_and_exclusive_admission_across_processes',
    'test_private_pair_and_journal_commit_preserve_old_state_on_failure',
    'test_validation_snapshot_rereads_and_rejects_hardlinks',
    'test_native_ntfs_rejects_shared_outputs_aliases_and_overwrites',
    'test_directory_reparse_points_are_rejected_on_read_and_write',
    'test_native_separate_process_init_then_resume',
    'test_native_short_parent_init_status_and_record_share_one_journal',
    'test_project_cli_rejects_junction_before_resolving_its_destination',
})
LOCAL = (
    ('oaa', 'test_databricks_aibi_interview', 8),
    ('dma', 'test_databricks_aibi_interview', 8),
    ('oaa', 'test_databricks_aibi_capture', 11),
    ('dma', 'test_databricks_aibi_model', 15),
    ('oaa', 'databricks_aibi_journey', 7),
    ('oaa', 'test_databricks_aibi_content', 4),
    ('oaa', 'test_databricks_aibi_drift', 12),
    ('oaa', 'databricks_aibi_review_journey', 16),
    ('oaa', 'test_databricks_aibi_reader', 11),
    ('oaa', 'test_databricks_aibi_access', 13),
    ('dma', 'test_databricks_aibi_results', 11),
    ('dma', 'test_databricks_aibi_parameters', 6),
    ('oaa', 'test_databricks_aibi_visual', 11),
    ('oaa', 'databricks_aibi_validation_journey', 16),
    ('oaa', 'test_databricks_aibi_readback', 7),
    ('dma', 'test_databricks_aibi_branch', 10),
    ('oaa', 'test_databricks_aibi_candidate', 4),
    ('oaa', 'databricks_aibi_build_journey', 15),
    ('oaa', 'connection_journey', 4),
    ('dma', 'branch_recovery_journey', 4),
    ('oaa', 'test_sigma_chat_review', 20),
    ('dma', 'test_sigma_chat_review', 15),
    ('oaa', 'test_lightdash_capture', 11),
    ('dma', 'test_lightdash_model', 22),
    ('dma', 'test_lightdash_results', 6),
    ('dma', 'test_lightdash_coverage', 10),
    ('oaa', 'test_lightdash_content', 15),
    ('oaa', 'test_lightdash_drift', 15),
    ('oaa', 'test_migration_chat_review', 12),
    ('dma', 'test_migration_chat_review', 12),
    ('oaa', 'lightdash_review_journey', 15),
    ('oaa', 'lightdash_validation_journey', 16),
    ('oaa', 'lightdash_desktop_journey', 20),
    ('oaa', 'lightdash_journey', 8),
    ('oaa', 'test_migration_environment', 9),
    ('dma', 'test_migration_environment', 9),
    ('oaa', 'test_sigma_interview', 12),
    ('dma', 'test_sigma_interview', 12),
    ('oaa', 'test_sigma_destination', 10),
    ('oaa', 'test_sigma_pilot', 11),
    ('dma', 'test_migration_routing', 11),
    ('oaa', 'test_accelerator_start', 39),
    ('dma', 'test_accelerator_start', 39),
    ('oaa', 'test_windows_paths', 15),
    ('dma', 'test_windows_paths', 15),
    ('oaa', 'test_accelerator_workspace', 6),
    ('dma', 'test_accelerator_workspace', 6),
    ('oaa', 'test_accelerator_tour', 12),
    ('dma', 'test_accelerator_tour', 12),
    ('oaa', 'test_accelerator_setup', 16),
    ('dma', 'test_accelerator_setup', 16),
    ('oaa', 'test_accelerator_interview', 23),
    ('dma', 'test_accelerator_interview', 23),
    ('oaa', 'test_interview_draft', 15),
    ('oaa', 'test_interview_recovery', 9),
    ('dma', 'test_interview_draft', 15),
    ('dma', 'test_interview_recovery', 9),
    ('oaa', 'test_interview_decisions', 4),
    ('dma', 'test_interview_decisions', 4),
    ('oaa', 'test_chat_setup', 15),
    ('dma', 'test_chat_setup', 15),
    ('oaa', 'test_api_setup', 21),
    ('dma', 'test_api_setup', 21),
    ('dma', 'test_guided_joint_assessment', 6),
    ('oaa', 'priority_workbook_journey', 1),
    ('oaa', 'test_parity_runner', 12),
    ('oaa', 'test_desktop_matrix', 8),
    ('oaa', 'test_dashboard_timings', 4),
    ('oaa', 'test_windows_translation', 8),
    ('oaa', 'test_windows_offline_preparation', 2),
    ('oaa', 'test_windows_dashboard_replay', 2),
    ('oaa', 'test_windows_release', 13),
    ('oaa', 'test_windows_connected_sources', 7),
    ('oaa', 'test_windows_managed_delivery', 9),
    ('oaa', 'test_omni_draft_open', 7),
    ('oaa', 'test_windows_draft_transport', 16),
    ('oaa', 'test_windows_app_publish', 10),
    ('oaa', 'test_windows_draft_host', 9),
    ('oaa', 'test_windows_draft_updates', 3),
    ('oaa', 'test_windows_draft_consent', 6),
    ('oaa', 'test_windows_draft_api', 6),
    ('oaa', 'test_windows_draft_local', 9),
    ('oaa', 'test_windows_local_update', 6),
    ('dma', 'test_windows_execution', 10),
)
NATIVE = (
    ('oaa', 'test_windows_private_credentials', 11),
    ('dma', 'test_windows_private_credentials', 11),
    ('oaa', 'native_windows_process', 4),
    ('dma', 'native_windows_guided_smoke', 1),
    ('dma', 'native_windows_delivery_smoke', 9),
)
JOURNEYS = ('looker_workbook_journey', 'priority_workbook_journey', 'connection_journey',
            'lightdash_journey', 'lightdash_review_journey', 'lightdash_validation_journey',
            'lightdash_desktop_journey', 'databricks_aibi_journey', 'databricks_aibi_review_journey',
            'databricks_aibi_validation_journey', 'databricks_aibi_build_journey')


def isolated_environment(work):
    allowed = {'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'PATH', 'LANG', 'LC_ALL',
               'SYSTEMDRIVE', 'PROCESSOR_ARCHITECTURE', 'OS'}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for name in ('TEMP', 'TMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA'):
        env[name] = str(work)
    if os.name == 'nt':
        # The workspace guard refuses an app-data root, even in an isolated run.
        for name, leaf in (('LOCALAPPDATA', 'local'), ('APPDATA', 'roaming')):
            (work / leaf).mkdir()
            env[name] = str(work / leaf)
    env.update(GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0', GIT_CONFIG_NOSYSTEM='1')
    return env


def source(root, env):
    def git(*args):
        p = subprocess.run(['git', '-c', 'core.fsmonitor=false', *args], cwd=root, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=True)
        return p.stdout.decode('utf-8').strip()
    head = git('rev-parse', '--verify', 'HEAD')
    if not re.fullmatch('[a-f0-9]{40}|[a-f0-9]{64}', head) or Path(git('rev-parse', '--show-toplevel')).resolve() != root:
        raise ValueError('checkout')
    clean = not git('status', '--porcelain', '--untracked-files=all')
    if clean:
        verify_checkout(root, git('ls-files', '--stage', '-z'))
    return dict(revision=head, clean=clean)


def verify_checkout(root, index):
    """Git can call a normalized checkout clean. Compare each actual file to its indexed blob."""
    if not index or not index.endswith('\0'):
        raise ValueError('missing tracked files')
    for row in index[:-1].split('\0'):
        header, name = row.split('\t', 1)
        mode, oid, stage = header.split()
        parts = name.split('/')
        if (mode not in ('100644', '100755') or stage != '0' or '\\' in name or ':' in name
                or any(part in ('', '.', '..') for part in parts)
                or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', oid)):
            raise ValueError('unsupported index entry')
        path = root
        for part in parts:
            path = path / part
            if path.is_symlink() or (os.name == 'nt' and path.is_junction()):
                raise ValueError('linked checkout entry')
        if not path.is_file():
            raise ValueError('incomplete checkout')
        # Use the repository's Git object format solely for file identity.
        check = hashlib.new('sha1' if len(oid) == 40 else 'sha256', usedforsecurity=False)
        check.update(f'blob {path.stat().st_size}\0'.encode('ascii'))
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                check.update(block)
        if check.hexdigest() != oid:
            raise ValueError('checkout bytes differ')


def summary(name, code, log, expected, native):
    if name == 'priority_workbook_journey':
        passed = code == 0 and log.strip() == 'Priority workbook journey passed'
        return dict(status='PASS' if passed else 'FAIL', tests=int(passed), skipped=0)
    totals = re.findall(r'(?m)^Ran (\d+) tests? in ', log)
    count = int(totals[0]) if len(totals) == 1 else 0
    endings = re.findall(r'(?m)^(?:OK|FAILED)\b[^\r\n]*', log)
    ok = re.fullmatch(r'OK(?: \(skipped=(\d+)\))?', endings[0]) if len(endings) == 1 else None
    skips = int(ok[1]) if ok and ok[1] else 0
    row = dict(tests=count, skipped=skips)
    if skips:
        row['skips'] = re.findall(r'(?m)^(test_\w+).*? \.\.\. skipped', log)
    if code or not ok:
        row['status'] = 'FAIL'
        row['failures'] = re.findall(r'(?m)^(?:ERROR|FAIL): (test_\w+)', log)
    elif not count or (expected is not None and count != expected) or skips:
        row['status'] = 'INCOMPLETE'
    else:
        row['status'] = 'PASS'
    if name == 'test_windows_files':
        checks = dict(re.findall(r'(?m)^(test_\w+) \([^)\n]*NativeWindowsFiles[^)\n]*\) \.\.\. (ok|skipped|FAIL|ERROR)', log))
        row['ntfs'] = checks
        if row['status'] != 'FAIL':
            if set(checks) != NATIVE_FILE_TESTS or native and set(checks.values()) != {'ok'}:
                row['status'] = 'INCOMPLETE'
            elif not native and count == expected == 10 and skips == 9 and set(checks.values()) == {'skipped'}:
                row['status'] = 'EXPECTED_NATIVE_SKIPS'
    return row


def run_suite(roots, env, repo, name, expected, native):
    if (repo, name) == ('dma', 'branch_recovery_journey'):
        args = ['tests/branch_recovery_journey.py', '--oaa-checkout', str(roots['oaa'])]
    elif name in JOURNEYS:
        args = ['tests/' + name + '.py', '--dma-checkout', str(roots['dma'])]
    elif name.startswith('native_'):
        args = ['tests/' + name + '.py', '-v']
    else:
        args = ['-m', 'unittest', 'discover', '-s', 'tests', '-p', name + '.py', '-v']
    try:
        p = subprocess.run(PY + args, cwd=roots[repo], env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=480)
    except subprocess.TimeoutExpired:
        return {'status': 'FAIL', 'reason': 'timeout'}
    return summary(name, p.returncode, p.stdout.decode('utf-8', 'replace'), expected, native)


def entry(roots, env, work):
    # Check the real selected pair from both directions. No synthetic host
    # metadata can establish that an assistant has loaded the selected skills.
    results = {}
    executor = None
    lightdash = aibi = None
    for key, skill in [('oaa', 'omni-artifact-accelerator'), ('dma', 'data-model-accelerator')]:
        peer = roots['dma' if key == 'oaa' else 'oaa']
        script = roots[key] / 'skills' / skill / 'scripts/accelerator_start.py'
        # Check the pilot in the paired rehearsal, keeping ordinary startup independent.
        implementation = tuple(script.with_name(file).read_bytes() for file in
                               ('lightdash_migration.py', 'lightdash_evidence.py', 'migration_chat_review.py',
                                'lightdash_review.py', 'lightdash_validation.py', 'lightdash_results.py',
                                'lightdash_desktop.py', 'lightdash_coverage.py'))
        if lightdash is not None and lightdash != implementation:
            raise ValueError('different Lightdash handoff implementations')
        lightdash = implementation
        pair = tuple(script.with_name(name).read_bytes() for name in
                     ('databricks_aibi_migration.py', 'databricks_aibi_review.py',
                      'databricks_aibi_reader.py', 'databricks_aibi_access.py', 'databricks_aibi_cases.py',
                      'databricks_aibi_results.py', 'databricks_aibi_visual.py', 'databricks_aibi_validation.py',
                      'databricks_aibi_build.py', 'databricks_aibi_readback.py'))
        if aibi is not None and aibi != pair:
            raise ValueError('different Databricks AI/BI handoff implementations')
        aibi = pair
        # Exercise one native Job Object harness only when both packages
        # contain the very same implementation.
        image = script.with_name('windows_process.py').read_bytes()
        if executor is not None and image != executor:
            raise ValueError('different Windows executors')
        executor = image
        for intent, action in [('migration', 'assess_together'), ('pre-migration-refactor', 'assess_together'),
                               ('refactor', 'assess_together'),
                               ('net-new', 'existing_workflow'), ('resume', 'resume_existing')]:
            parent = roots['oaa'].parent if intent in ('migration', 'net-new') else work
            p = subprocess.run(PY + [str(script), '--companion-root', str(peer / 'skills'), '--intent', intent,
                                     '--work-parent', str(parent), '--route', 'offline'],
                               cwd=roots[key], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=120, check=True)
            response = json.loads(p.stdout)
            if (response['next_action'] != action or response['authorizes_write'] or response['created_project']
                    or response['paired_assessment'] != (action == 'assess_together')
                    or response['setup']['pair'] != 'compatible_entry' or response['setup']['task']['work_parent'] != str(parent)
                    or response != results.setdefault(intent, response)):
                raise ValueError('inconsistent entry')
    return {k: results['migration']['setup'][k]['identity_sha256'] for k in roots}


def run(args, report, work):
    roots = {'oaa': OAA, 'dma': args.dma_checkout.resolve(strict=True)}
    native = os.name == 'nt'
    report['checkout_units'] = {k: len(str(path).encode('utf-16-le')) // 2 for k, path in roots.items()}
    env = isolated_environment(work)
    report['sources'] = {k: source(v, env) for k, v in roots.items()}
    if not args.rehearsal and any(not r['clean'] for r in report['sources'].values()):
        raise ValueError('use clean versions')
    report['stage'] = 'paired entry'
    report['skill_digests'] = entry(roots, env, work)
    if args.measure_dashboards:
        report['stage'] = 'dashboard timing'
        spec = importlib.util.spec_from_file_location('dashboard_timings', Path(__file__).with_name('dashboard_timings.py'))
        timing = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(timing)
        report['dashboard_timings'] = timing.measure(roots, env, PY, native)
    suites = cases(native)
    for repo, name, expected in suites:
        key = repo + '/' + name
        report['stage'] = key
        print(key, flush=True)
        started = time.monotonic()
        row = run_suite(roots, env, repo, name, expected, native)
        row['seconds'] = round(time.monotonic() - started, 2)
        report['suites'][key] = row
        print('  ' + row['status'], flush=True)
    report['passed'] = sum(row.get('tests', 0) - row.get('skipped', 0)
                           for row in report['suites'].values() if row['status'] in ('PASS', 'EXPECTED_NATIVE_SKIPS'))
    report['skipped'] = sum(row.get('skipped', 0) for row in report['suites'].values())
    report['stage'] = 'source recheck'
    if (report['sources'] != {k: source(v, env) for k, v in roots.items()}
            or report['skill_digests'] != entry(roots, env, work)):
        raise ValueError('source changed')
    statuses = {r['status'] for r in report['suites'].values()}
    report['stage'] = 'complete'
    if 'FAIL' in statuses:
        return 'FAIL'
    if 'INCOMPLETE' in statuses or native and 'EXPECTED_NATIVE_SKIPS' in statuses:
        return 'INCOMPLETE'
    return 'REHEARSAL' if args.rehearsal else 'PASS'


def cases(native):
    return GOVERNANCE + DEPENDENCIES + LOCAL + (NATIVE if native else (('dma', 'test_windows_delivery', 9),))


def compare(mac, windows):
    """Validate completeness of paired receipts, without claiming their authenticity."""
    for native, result in ((False, mac), (True, windows)):
        if result['stage'] != 'complete' or result['inputs'] != 'synthetic':
            raise ValueError('incomplete run')
        if (result['platform'], result['status']) != (('win32', 'PASS') if native else ('darwin', 'REHEARSAL')):
            raise ValueError('expected a Mac rehearsal and native Windows pass')
        if native and (result['windows_build'] < 22000 or
                       not re.fullmatch(r'(5\.1|7\.\d+)(\.\d+){0,2}', result['powershell'])):
            raise ValueError('unsupported Windows build')
        if set(result['sources']) != {'oaa', 'dma'} or set(result['skill_digests']) != {'oaa', 'dma'}:
            raise ValueError('missing release identity')
        for key, source_info in result['sources'].items():
            if (source_info['clean'] is not True or not re.fullmatch('[a-f0-9]{40}|[a-f0-9]{64}', source_info['revision'])
                    or not re.fullmatch('[a-f0-9]{64}', result['skill_digests'][key])):
                raise ValueError('unidentified or modified checkout')
        version = result.get('python')
        if (not isinstance(version, str) or not re.fullmatch(r'3\.12\.\d+', version)
                or version != mac.get('python')):
            raise ValueError('missing or different Python releases')
        suites = result['suites']
        if set(suites) != {repo + '/' + name for repo, name, _ in cases(native)}:
            raise ValueError('suite coverage differs')
        for repo, name, count in cases(native):
            outcome = suites[repo + '/' + name]
            skip = not native and name == 'test_windows_files'
            if (type(outcome['tests']) is not int or type(outcome['skipped']) is not int
                    or outcome.get('failures') or outcome['status'] != ('EXPECTED_NATIVE_SKIPS' if skip else 'PASS')
                    or outcome['tests'] != count or outcome['skipped'] != (9 if skip else 0)):
                raise ValueError('unexpected skips or case count')
            if name == 'test_windows_files' and (set(outcome['ntfs']) != NATIVE_FILE_TESTS or
                    set(outcome['ntfs'].values()) != ({'skipped'} if skip else {'ok'})):
                raise ValueError('missing native cases')
        skipped = sum(row['skipped'] for row in suites.values())
        passed = sum(row['tests'] for row in suites.values()) - skipped
        if (type(result.get('passed')) is not int or type(result.get('skipped')) is not int
                or (result['passed'], result['skipped']) != (passed, skipped)):
            raise ValueError('inconsistent receipt totals')
    if (mac['sources'] != windows['sources'] or mac['skill_digests'] != windows['skill_digests']
            or mac['suites']['oaa/test_windows_files']['ntfs'].keys()
            != windows['suites']['oaa/test_windows_files']['ntfs'].keys()):
        raise ValueError('different checkouts, package bytes or NTFS cases')


def receipt(path):
    with path.open('rb') as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError('receipt too large')
    def distinct(items):
        values = dict(items)
        if len(items) != len(values):
            raise ValueError('ambiguous receipt')
        return values
    return json.loads(data, object_pairs_hook=distinct)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', type=Path, default=DMA)
    parser.add_argument('--rehearsal', action='store_true', help='Allow local edits and a portable host. Never certify Windows.')
    parser.add_argument('--work-root', type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument('--shell-version', default='')
    parser.add_argument('--measure-dashboards', action='store_true',
                        help='Measure the two desktop cases alone and alongside the isolated DMA smoke tests.')
    parser.add_argument('--compare', type=Path, nargs=2, metavar=('MAC_JSON', 'WINDOWS_JSON'),
                        help='Compare completed offline runs on clean copies without running tests.')
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error('Use the reviewed Python 3.12 interpreter for this paired check.')
    if args.measure_dashboards and args.compare:
        parser.error('Measure dashboard times during a run, then compare saved reports.')
    if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
        parser.error('Run with approved Python -I -S -B.')
    if args.compare:
        try:
            compare(*map(receipt, args.compare))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            print('INCOMPLETE. Check scope, test outcomes and selected versions in both receipts.')
            return 2
        print('MATCH. Same revisions and skills, required offline suites passed on both hosts.')
        return 0
    if os.name != 'nt' and not args.rehearsal:
        parser.error('Use native Windows 11 x64, or explicitly request --rehearsal.')
    start = time.monotonic()
    report = dict(status='BLOCKED', stage='checkouts', suites={}, platform=sys.platform, python=sys.version.split()[0],
                  inputs='synthetic', signed_model_smoke='separate_approval_required', live_verification=False)
    if re.fullmatch(r'\d+(?:\.\d+){1,3}', args.shell_version):
        report['powershell'] = args.shell_version
    parent = args.work_root.absolute()
    if os.name == 'nt':
        if not args.rehearsal and not re.fullmatch(r'(5\.1|7\.\d+)(\.\d+){0,2}', args.shell_version):
            parser.error('Use the paired PowerShell runner to record the native shell version.')
        report['windows_build'] = sys.getwindowsversion().build
        path = OAA / 'skills/omni-artifact-accelerator/scripts/windows_files.py'
        spec = importlib.util.spec_from_file_location('host_files', path)
        win = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(win)
        try:
            win.check_workspace(parent)
            for name in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer', 'Dropbox'):
                if os.environ.get(name) and parent.is_relative_to(Path(os.environ[name])):
                    raise ValueError('synced work folder')
            args.dma_checkout = win.no_links(args.dma_checkout)
            win.check_workspace(OAA)
            win.check_workspace(args.dma_checkout)
        except (OSError, ValueError):
            parser.error('Use direct paths on fixed local NTFS with Windows 11 x64 and native x64 Python 3.12.')

    if not parent.is_dir():
        parser.error('Choose an existing local folder for temporary files.')
    parent = parent.resolve()
    # Connection tests create a synthetic home here. Fail before running
    # any suite when the private profile guard would reject its location.
    for folder in (parent, *parent.parents):
        if any((folder / marker).exists() for marker in ('.git', 'contracts/project.json', 'engagement.json')):
            parser.error('Select a work folder outside Git and project folders for private fixtures.')
    for checkout in (OAA, args.dma_checkout.resolve()):
        if checkout == parent or checkout in parent.parents:
            parser.error('Select a work folder outside both checkouts.')
    try:
        with tempfile.TemporaryDirectory(prefix='q-' if os.name == 'nt' else 'Omni QA ', dir=parent) as tmp:
            report['status'] = run(args, report, Path(tmp).resolve())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, subprocess.SubprocessError) as error:
        report.update(status='BLOCKED', error=type(error).__name__)
    report['seconds'] = round(time.monotonic() - start, 1)
    path = parent / datetime.now(timezone.utc).strftime('Omni-local-%Y%m%d-%H%M%S-%f.json')
    raw = (json.dumps(report, indent=2) + '\n').encode()
    if os.name == 'nt':
        win.private_write(path, raw)
    else:
        with path.open('xb') as f:
            f.write(raw)
    print(report['status'], path, flush=True)
    return {'PASS': 0, 'REHEARSAL': 0, 'INCOMPLETE': 2}.get(report['status'], 1)


if __name__ == '__main__':
    sys.exit(main())
