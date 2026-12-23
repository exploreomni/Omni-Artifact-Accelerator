"""Offline maintainer measurements. A timing result never grants runtime coverage."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import time


spec = importlib.util.spec_from_file_location('source_runner', Path(__file__).resolve().parents[1]
                                              / 'scripts' / 'validate_source.py')
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)

CASES = {'dashboard-visual-native': 18, 'custom-chart-render': 21}
GROUPS = ['IR', 'SM', 'WB', 'DMA', 'PHASE2', 'EN-2', 'EN-5', 'PATHS']


def _run(root, env, command, timeout):
    start = time.monotonic()
    result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    end = time.monotonic()
    lines = result.stdout.splitlines()
    if result.returncode or not lines:
        raise ValueError('timing run incomplete')
    return start, end, json.loads(lines[-1])


def _dashboard(case, native, data):
    packaged, managed = V.WINDOWS_EQUIVALENTS[case]
    platforms = [dict(method=packaged, reason=V.NO_PACKAGED_CLI, managed_method=managed,
                      managed_passed=True)] if native else []
    holds = V.CHART_METHODS.get(case, set())
    pending = sorted(data['pending_runtime'], key=lambda item: item['method'])
    skipped = len(holds) + int(native)
    if (data['case'] != case or data['passed'] is not True
            or data['status'] != ('PENDING' if skipped else 'PASSED')
            or data['required_coverage'] is not (not skipped)
            or data['tests_run'] != CASES[case] + int(native)
            or data['tests_passed'] != CASES[case] - len(holds) or data['skipped'] != skipped
            or data['platform_skips'] != platforms or native and data['platform_skips'][0]['managed_passed'] is not True
            or pending != [dict(method=m, reason=V.NO_NODE) for m in sorted(holds)]
            or any(data[k] for k in ('missing_methods', 'unexpected_skips', 'failures', 'errors',
                                     'expected_failures', 'unexpected_successes'))
            or data['run_mode'] != ('bounded_child' if native else 'in_process')
            or data['timeout_seconds'] != (V.WINDOWS_PREVIEW_TIMEOUTS[case] if native else None)
            or native and data['cleanup'] != 'complete'):
        raise ValueError('incomplete dashboard coverage')
    timing = data['timing']
    return dict(passed=data['tests_passed'], runtime_pending=len(holds), platform_skipped=len(platforms),
                suite_seconds=timing['suite_seconds'], process_cpu_seconds=timing['process_cpu_seconds'],
                preview_seconds=timing['method_seconds'][managed if native else packaged])


def _smoke(data):
    if (data['version'] != 'dma_windows_smoke.v1' or data['groups'] != GROUPS
            or data['status'] != ('PENDING' if data['runtime_pending'] else 'PASSED')
            or data['under_ten_minutes'] is not True or data['unrun'] or data['incomplete']
            or data['executed'] != data['passed'] or data['failures'] or data['errors']
            or data['discovered'] != data['executed'] + data['skipped']
            or data['skipped'] != data['platform_skipped'] + data['runtime_pending']):
        raise ValueError('incomplete smoke coverage')
    return {key: data[key] for key in ('passed', 'runtime_pending', 'platform_skipped', 'seconds')}


def measure(roots, env, python, native):
    rows = {}
    for alongside in (False, True):
        for case in CASES:
            key = case + ('/alongside' if alongside else '/alone')
            print('Measuring', key, flush=True)
            command = python + ['scripts/validate_source.py', '--case', case]
            if native:
                command += ['--windows-timeout-multiplier', '1']
            with ThreadPoolExecutor(max_workers=1) as worker:
                if alongside:
                    smoke = worker.submit(_run, roots['dma'], env,
                                          python + ['tests/run_windows_smoke.py', *GROUPS], 660)
                start, end, data = _run(roots['oaa'], env, command, V.WINDOWS_PREVIEW_TIMEOUTS[case] + 90)
                row = _dashboard(case, native, data)
                row['wall_seconds'] = round(end - start, 3)
                if alongside:
                    first, last, result = smoke.result()
                    row['overlap_seconds'] = round(min(last, end) - max(first, start), 3)
                    row['smoke'] = _smoke(result)
            rows[key] = row
    validate(rows, native)
    return rows


def validate(rows, native):
    """Require both workloads, actual overlap and a complete measured preview on each."""
    expected = {case + mode for case in CASES for mode in ('/alone', '/alongside')}
    if not isinstance(rows, dict) or set(rows) != expected:
        raise ValueError('missing dashboard measurement')
    for key, row in rows.items():
        case, mode = key.split('/')
        holds = len(V.CHART_METHODS.get(case, ()))
        if mode == 'alongside':
            smoke = row['smoke']
            if (set(smoke) != {'passed', 'runtime_pending', 'platform_skipped', 'seconds'}
                    or any(type(smoke[k]) is not int or smoke[k] < 0
                           for k in ('passed', 'runtime_pending', 'platform_skipped'))
                    or not smoke['passed'] or not _duration(smoke['seconds']) or smoke['seconds'] > 600
                    or not _duration(row['overlap_seconds']) or row['overlap_seconds'] > row['wall_seconds']):
                raise ValueError('incomplete simultaneous measurements')
        keys = {'passed', 'runtime_pending', 'platform_skipped', 'wall_seconds', 'suite_seconds',
                'preview_seconds', 'process_cpu_seconds'}
        if mode == 'alongside':
            keys.update(('smoke', 'overlap_seconds'))
        if (set(row) != keys or any(type(row[k]) is not int for k in ('passed', 'runtime_pending', 'platform_skipped'))
                or (row['passed'], row['runtime_pending'], row['platform_skipped']) != (CASES[case] - holds, holds, int(native))
                or not all(_duration(row[k]) for k in ('wall_seconds', 'suite_seconds', 'preview_seconds'))
                or not _duration(row['process_cpu_seconds'], allow_zero=True)
                or not row['preview_seconds'] <= row['suite_seconds'] <= row['wall_seconds']
                or native and row['suite_seconds'] > V.WINDOWS_PREVIEW_TIMEOUTS[case]):
            raise ValueError('invalid dashboard measurement')


def _duration(value, allow_zero=False):
    return type(value) in (float, int) and math.isfinite(value) and (value >= 0 if allow_zero else value > 0)
