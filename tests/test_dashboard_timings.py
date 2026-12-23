"""Synthetic measurements for the maintainer review. No desktop session is opened."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('timings', Path(__file__).with_name('dashboard_timings.py'))
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def example(native):
    rows = {}
    for case, count in T.CASES.items():
        pending = len(T.V.CHART_METHODS.get(case, ()))
        row = dict(passed=count - pending, runtime_pending=pending, platform_skipped=int(native),
                   wall_seconds=12, suite_seconds=11, preview_seconds=10, process_cpu_seconds=9)
        rows[case + '/alone'] = row
        rows[case + '/alongside'] = dict(row, overlap_seconds=7,
                                         smoke=dict(passed=287, runtime_pending=15, platform_skipped=0, seconds=8))
    return rows


def fixture(case, native):
    packaged, managed = T.V.WINDOWS_EQUIVALENTS[case]
    pending = [dict(method=m, reason=T.V.NO_NODE) for m in T.V.CHART_METHODS.get(case, ())]
    skipped = len(pending) + int(native)
    return dict(case=case, passed=True, status='PENDING' if skipped else 'PASSED',
                required_coverage=not skipped, tests_run=T.CASES[case] + int(native),
                tests_passed=T.CASES[case] - len(pending), skipped=skipped, pending_runtime=pending,
                platform_skips=[dict(method=packaged, reason=T.V.NO_PACKAGED_CLI, managed_method=managed,
                                     managed_passed=True)] if native else [],
                missing_methods=[], unexpected_skips=[], failures=0, errors=0, expected_failures=0,
                unexpected_successes=0, run_mode='bounded_child' if native else 'in_process',
                timeout_seconds=T.V.WINDOWS_PREVIEW_TIMEOUTS[case] if native else None, cleanup='complete',
                timing=dict(suite_seconds=11, process_cpu_seconds=9, method_seconds={managed if native else packaged: 10}))


class DashboardTimings(unittest.TestCase):
    def test_all_four_modes_use_the_fixed_cases_and_smoke_group(self):
        calls = []

        def run(root, env, command, timeout):
            calls.append((root, command))
            if root == 'dma':
                self.assertEqual(command, ['python', 'tests/run_windows_smoke.py', *T.GROUPS])
                return 5, 13, dict(version='dma_windows_smoke.v1', groups=T.GROUPS, status='PENDING',
                                   passed=287, runtime_pending=15, platform_skipped=0, seconds=8, executed=287,
                                   discovered=302, skipped=15, under_ten_minutes=True, errors=0, failures=0,
                                   incomplete=[], unrun=[])
            self.assertEqual(command[-2:], ['--windows-timeout-multiplier', '1'])
            return 0, 12, fixture(command[3], True)

        with patch.object(T, '_run', run), patch('builtins.print'):
            actual = T.measure(dict(oaa='oaa', dma='dma'), {}, ['python'], True)
        self.assertEqual(actual, example(True))
        self.assertEqual(len(calls), 6)

    def test_skip_cannot_replace_a_passing_managed_preview(self):
        for case in T.CASES:
            row = fixture(case, True)
            row['platform_skips'][0]['managed_passed'] = False
            with self.assertRaises(ValueError):
                T._dashboard(case, True, row)
            self.assertEqual(T._dashboard(case, False, fixture(case, False))['preview_seconds'], 10)
            for change in (dict(cleanup='failed'), dict(status='TIMEOUT'), dict(timeout_seconds=120),
                           dict(run_mode='in_process'), dict(missing_methods=['missing'])):
                with self.assertRaises(ValueError):
                    T._dashboard(case, True, dict(fixture(case, True), **change))

    def test_cannot_count_missing_optional_coverage_as_run(self):
        rows = example(True)
        case = 'custom-chart-render'
        with self.assertRaises(ValueError):
            T._dashboard(case, True, dict(fixture(case, True), pending_runtime=[]))
        rows[case + '/alone']['runtime_pending'] = 0
        with self.assertRaises(ValueError):
            T.validate(rows, True)

    def test_measured_overlap_and_valid_clocks_required(self):
        for native in (False, True):
            T.validate(example(native), native)
            for change in (dict(overlap_seconds=0), dict(overlap_seconds=19), dict(preview_seconds=True),
                           dict(smoke={}), dict(process_cpu_seconds=float('nan')), dict(wall_seconds=1)):
                rows = example(native)
                rows['dashboard-visual-native/alongside'].update(change)
                with self.assertRaises(ValueError):
                    T.validate(rows, native)
            with self.assertRaises(ValueError):
                T.validate({}, native)
