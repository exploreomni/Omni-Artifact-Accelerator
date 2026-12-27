"""Source-runner fail-closed controls; synthetic native bytes are never executed."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('runner_under_test', ROOT / 'scripts/validate_source.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
T = R._transport()
if R.WINDOWS:
    T.python_digest = hashlib.sha256(T._files().read_path(Path(sys.executable), R.MAX_SOURCE_RUNTIME)).hexdigest()


class SourceRunnerTests(unittest.TestCase):
    def test_parallel_package_check_requires_separate_checkout_and_output(self):
        P = R.load('fixture_parallel_project', 'skills/omni-artifact-accelerator/scripts/analyst_project.py')
        root = self.root / 'engagement'
        P.init(root, 'Synthetic inspection', 'net-new', 'app', 'none')
        project = P.load_project(root)[1]
        record = {'kind': 'analyst_execution_start', 'project_id': project['id'], 'package_root': str(R.ROOT)}
        path = 'evidence/fixture-start.json'
        def bind():
            P.write_json(root / path, record, replace=(root / path).exists())
            project['execution_start'] = {'path': path, 'sha256': P.digest((root / path).read_bytes())}
            P.write_json(root / 'project.json', project, replace=True)
        bind()
        with self.assertRaisesRegex(ValueError, 'separate checkout'):
            R.parallel_engagement(root, None)
        checkout = self.root / 'artifact-checkout'
        checkout.mkdir()
        record['package_root'] = str(checkout)
        bind()
        with self.assertRaisesRegex(ValueError, 'outside the artifact'):
            R.parallel_engagement(root, root / 'report.json')
        self.assertEqual(R.parallel_engagement(root, self.root / 'report.json')['job'], 'package_validation')
        (root / path).write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'startup changed'):
            R.parallel_engagement(root, None)

    def test_unscoped_invocation_never_starts_the_package_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'report.json'
            for args in ([], ['--report', str(report)], ['--case', 'metadata', '--full-package']):
                with self.subTest(args=args), patch.object(sys, 'argv', ['validate_source.py', *args]), \
                        patch.object(R, 'source_pins') as pins, patch.object(R, 'run_case') as run, \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    R.main()
                self.assertEqual(caught.exception.code, 2)
                pins.assert_not_called()
                run.assert_not_called()
                self.assertFalse(report.exists())

    def test_explicit_and_legacy_package_release_select_every_case(self):
        self.assertEqual(R.CASES['text-encoding'],'tests/test_text_encoding.py')
        self.assertEqual(R.CASES['windows-paths'], 'tests/test_windows_paths.py')
        self.assertEqual(R.CASES['parity-runner'], 'tests/test_parity_runner.py')
        self.assertEqual(R.CASES['chat-setup'], 'tests/test_chat_setup.py')
        args_with_pin = ['--node-runtime', str(self.binary), '--node-sha256', self.selection['sha256']]
        for args in (['--full-package', *args_with_pin], args_with_pin, ['--full-package']):
            with self.subTest(args=args), patch.object(sys, 'argv', ['validate_source.py', *args]), \
                    patch.object(sys, 'meta_path', list(sys.meta_path)), patch.dict(os.environ), \
                    patch.object(R, 'source_pins', return_value={}), patch.object(R, '_transport', return_value=T), \
                    patch.object(R, 'run_case', side_effect=lambda name, *_: dict(case=name,passed=True,
                                  status='PASSED',required_coverage=True)) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(R.main(), 0)
            self.assertEqual([call.args[0] for call in run.call_args_list], list(R.CASES))
            self.assertEqual(sum(call.args[0]=='text-encoding' for call in run.call_args_list),1)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.binary = self.root / 'inert-native-fixture.exe'
        self.binary.write_bytes(b'MZ'+bytes(58)+b'\x40\0\0\0PE\0\0\x64\x86' if R.WINDOWS
                                else b'\x7fELFOriginal synthetic bytes, not an executable program')
        self.binary.chmod(0o700)
        self.selection = {'path': str(self.binary),
                          'sha256': hashlib.sha256(self.binary.read_bytes()).hexdigest()}

    def run_case(self, name, node=None, effect=None):
        output = json.dumps(dict(case=name,status='PASSED',tests_passed=1,passed=True,required_coverage=True)).encode()
        if R.WINDOWS and name in R.WINDOWS_EQUIVALENTS:
            packaged, managed = R.WINDOWS_EQUIVALENTS[name]
            output = json.dumps(self.summary(name, [(packaged, R.NO_PACKAGED_CLI)],
                                             [managed, *R.CHART_METHODS.get(name, ())], node)).encode()
        with patch.object(T, 'run', side_effect=effect,
                          return_value=subprocess.CompletedProcess([], 0, output, b'')) as run, \
                contextlib.redirect_stderr(io.StringIO()):
            result = R.run_case(name, T, node)
        return result, run

    def test_exact_existing_native_pin_is_required(self):
        self.assertEqual(R.verify_node_runtime(self.selection), self.selection)
        for value in ({}, {'path': 'relative', 'sha256': self.selection['sha256']},
                      dict(self.selection, sha256='0' * 64),
                      dict(self.selection, sha256='not-a-hash')):
            with self.subTest(value=value), self.assertRaises(R.SourceRuntimeError):
                R.verify_node_runtime(value)

    def test_links_and_ancestor_links_are_rejected(self):
        if R.WINDOWS:
            # Exercise the canonical-path refusal without requesting symlink privileges.
            for target in (self.binary, self.root):
                with patch.object(Path, 'is_symlink', lambda p: p == target), self.assertRaisesRegex(
                        R.SourceRuntimeError, 'without_links'):
                    R.verify_node_runtime(self.selection)
            return
        link = self.root / 'runtime-link'; link.symlink_to(self.binary)
        parent = self.root / 'directory-link'; parent.symlink_to(self.root, target_is_directory=True)
        for path in (link, parent / self.binary.name):
            with self.subTest(path=path), self.assertRaises(R.SourceRuntimeError):
                R.verify_node_runtime(dict(self.selection, path=str(path)))

    def test_scripts_writable_nonexecutables_and_oversized_files_are_rejected(self):
        if R.WINDOWS:
            for bad in (b'#!/usr/bin/env node', b'MZmalformed', b'\x7fELF'):
                self.binary.write_bytes(bad)
                with self.assertRaises(R.SourceRuntimeError):
                    R.verify_node_runtime(dict(self.selection, sha256=hashlib.sha256(bad).hexdigest()))
            return
        for mode in (0o600, 0o722):
            self.binary.chmod(mode)
            with self.subTest(mode=mode), self.assertRaises(R.SourceRuntimeError):
                R.verify_node_runtime(self.selection)
        self.binary.chmod(0o700)
        with patch.object(R, 'MAX_SOURCE_RUNTIME', 4), self.assertRaises(R.SourceRuntimeError):
            R.verify_node_runtime(self.selection)
        self.binary.write_bytes(b'#!/bin/sh\nexit 0\n')
        selection = dict(self.selection, sha256=hashlib.sha256(self.binary.read_bytes()).hexdigest())
        with self.assertRaisesRegex(R.SourceRuntimeError, 'native_executable'):
            R.verify_node_runtime(selection)

    def test_file_changed_during_hash_is_rejected(self):
        if R.WINDOWS:
            # NTFS pins against in-place modification while the image is in use.
            with contextlib.ExitStack() as stack:
                T._image(T._files(), stack, self.binary, self.selection['sha256'])
                with self.assertRaises(PermissionError):
                    self.binary.write_bytes(b'changed')
            return
        read = os.read
        changed = False
        def mutate(fd, size):
            nonlocal changed
            block = read(fd, size)
            if block and not changed:
                changed = True
                self.binary.write_bytes(b'\x7fELFchanged synthetic bytes')
            return block
        with patch.object(R.os, 'read', side_effect=mutate), self.assertRaises(R.SourceRuntimeError):
            R.verify_node_runtime(self.selection)

    def test_missing_node_is_failed_required_coverage_without_process_launch(self):
        result, run = self.run_case(R.NODE_CASE)
        self.assertFalse(result['passed'])
        self.assertEqual(result['detail'], 'existing_node_runtime_not_selected')
        run.assert_not_called()

    def test_wrong_pin_never_launches_a_child(self):
        result, run = self.run_case(R.NODE_CASE, dict(self.selection, sha256='0' * 64))
        self.assertFalse(result['passed'])
        self.assertEqual(result['reason'], 'source_runtime_unavailable')
        run.assert_not_called()

    def test_missing_runtime_file_is_an_explicit_failure(self):
        self.binary.unlink()
        result, run = self.run_case(R.NODE_CASE, self.selection)
        self.assertFalse(result['passed'])
        self.assertEqual(result['detail'], 'source_runtime_pin_mismatch_or_changed' if R.WINDOWS
                         else 'source_runtime_file_unavailable')
        run.assert_not_called()

    def test_case_requires_explicit_paired_selection_and_ignores_ambient_values(self):
        for args in (['--case', R.NODE_CASE], ['--case', R.NODE_CASE, '--node-runtime', str(self.binary)]):
            prior_meta = list(sys.meta_path)
            try:
                with patch.object(sys, 'argv', ['validate_source.py', *args]), \
                        patch.dict(os.environ, {R.NODE_PATH_ENV: str(self.binary),
                                                R.NODE_SHA_ENV: self.selection['sha256']}), \
                        patch.object(R, 'load') as load, contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as caught:
                    R.main()
                self.assertEqual(caught.exception.code, 2)
                load.assert_not_called()
            finally:
                sys.meta_path[:] = prior_meta

    def test_explicit_node_does_not_expand_path_or_other_python_cases(self):
        for name in (R.NODE_CASE, *R.CHART_METHODS, 'metadata'):
            result, run = self.run_case(name, self.selection)
            self.assertTrue(result['passed'])
            argv = run.call_args.args[0]
            options = run.call_args.kwargs
            self.assertEqual(argv[1:4], ['-I', '-S', '-B'])
            if R.WINDOWS:
                self.assertEqual(set(options['env']), {'TEMP','TMP','HOME','USERPROFILE','APPDATA','LOCALAPPDATA'})
            else:
                self.assertEqual(options['env']['PATH'], '/usr/bin:/bin')
                self.assertEqual(set(options['env']), {'PATH', 'LANG', 'LC_ALL', 'HOME', 'XDG_CONFIG_HOME', 'TMPDIR'})
            self.assertEqual(options['max_stdout'], 128 * 1024)
            self.assertEqual(options['max_stderr'], 128 * 1024)
            self.assertEqual('--node-runtime' in argv, name != 'metadata')
            self.assertEqual('runtime' in result, name != 'metadata')
            if name != 'metadata':
                self.assertEqual(argv[-4:], ['--node-runtime', str(self.binary),
                                             '--node-sha256', self.selection['sha256']])
                self.assertTrue(result['runtime']['bytes_verified_before_and_after'])

    def test_runtime_change_during_child_cannot_claim_success(self):
        def mutate(*args, **kwargs):
            self.binary.write_bytes(b'\x7fELFchanged during synthetic child')
            return subprocess.CompletedProcess([], 0, b'synthetic result', b'')
        result, run = self.run_case(R.NODE_CASE, self.selection, mutate)
        run.assert_called_once()
        self.assertFalse(result['passed'])
        self.assertEqual(result['reason'], 'source_runtime_unavailable')
        self.assertNotIn('bytes_verified_before_and_after', result['runtime'])

    def test_child_failure_and_bounds_remain_failures(self):
        for result in (subprocess.CompletedProcess([], 9, b'failed fixture', b''),
                       T.ProcessError('CLI deadline exceeded; reconcile any write intent'),
                       OSError('synthetic private error')):
            def effect(*args, **kwargs):
                if isinstance(result, Exception):
                    raise result
                return result
            row, run = self.run_case('metadata', effect=effect)
            self.assertFalse(row['passed'])
            self.assertGreaterEqual(row['elapsed_seconds'], 0)
            self.assertEqual(row['timeout_seconds'], 30)
            self.assertNotIn('synthetic private error', str(row))

    def test_each_chart_invocation_is_pinned_bounded_and_uses_an_empty_home(self):
        with patch.object(R, '_transport', return_value=T), \
                patch.object(T, 'run', return_value=subprocess.CompletedProcess([], 0, b'chart', b'')) as run, \
                patch.dict(os.environ, {'NODE_OPTIONS':'untrusted', 'NODE_PATH':'untrusted', 'EXAMPLE_SECRET':'secret'}):
            self.assertEqual(R.run_chart_node(self.selection, ['fixture'], 'America/Chicago', b'{}'), b'chart')
            argv = run.call_args.args[0]
            options = run.call_args.kwargs
            self.assertEqual(argv,[str(self.binary),'fixture'])
            self.assertEqual(options['env']['TZ'],'America/Chicago')
            self.assertFalse({'NODE_OPTIONS','NODE_PATH','EXAMPLE_SECRET'} & options['env'].keys())
            self.assertFalse(Path(options['cwd']).exists())
            self.assertEqual(options['timeout'],10)
            self.assertEqual(options['input_bytes' if R.WINDOWS else 'input'], b'{}')
            if R.WINDOWS:
                self.assertTrue(Path(options['cwd']).parent.name.startswith('c-'))
                self.assertEqual(options['expected_sha256'],self.selection['sha256'])
            run.return_value = subprocess.CompletedProcess([], 3, b'', b'')
            with self.assertRaisesRegex(R.SourceRuntimeError, 'nonzero_exit'):
                R.run_chart_node(self.selection, [], 'UTC')
            with self.assertRaises(R.SourceRuntimeError):
                R.run_chart_node(dict(self.selection,sha256='0'*64), [], 'UTC')
            self.assertEqual(run.call_count,2)
            run.side_effect = lambda *a, **kw: self.binary.write_bytes(b'changed')
            with self.assertRaises(R.SourceRuntimeError):
                R.run_chart_node(self.selection, [], 'UTC')

    def summary(self, name, skips=(), completed=('Fixture.test_ok',), node=None):
        result = R.SourceResult(io.StringIO(),False,0)
        result.completed.update(completed)
        result.testsRun = len(skips) + len(completed)
        result.skipped.extend((Mock(id=Mock(return_value='source_case.'+method)), reason)
                              for method,reason in skips)
        return R.summarize(name,result,node)

    def test_missing_chart_runtime_is_pending_only_for_exact_methods_and_reason(self):
        name = 'custom-chart-rules'
        method, = R.CHART_METHODS[name]
        pending = [(method,R.NO_NODE)]
        row = self.summary(name,pending)
        self.assertTrue(row['passed'])
        self.assertEqual(row['status'],'PENDING')
        self.assertFalse(row['required_coverage'])
        self.assertEqual(row['pending_runtime'],[{'method':method,'reason':R.NO_NODE}])
        self.assertTrue(self.summary(name, completed=[method],node=self.selection)['required_coverage'])
        for bad in (self.summary(name, pending, node=self.selection), self.summary('metadata', pending),
                    self.summary(name, [(method, 'other reason')]), self.summary(name, pending*2),
                    self.summary(name, [('Other.test', R.NO_NODE)]), self.summary(name),
                    self.summary(name,pending,completed=()),self.summary('metadata',completed=())):
            self.assertFalse(bad['passed'])

    def test_managed_equivalent_is_required_for_exact_windows_platform_skip(self):
        name = 'dashboard-visual-native'
        packaged, managed = R.WINDOWS_EQUIVALENTS[name]
        skipped = [(packaged,R.NO_PACKAGED_CLI)]
        with patch.object(R,'WINDOWS',True):
            row = self.summary(name,skipped,[managed])
            self.assertEqual((row['status'],row['passed'],row['required_coverage']),('PENDING',True,False))
            self.assertEqual(row['platform_skips'],[dict(method=packaged,reason=R.NO_PACKAGED_CLI,
                                                        managed_method=managed,managed_passed=True)])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                R._print_summary(row)
            self.assertIn(R.NO_PACKAGED_CLI,out.getvalue())
            self.assertNotIn('Node',out.getvalue())
            missing = self.summary(name,skipped)
            self.assertEqual((missing['status'],missing['missing_methods'],missing['unexpected_skips']),
                             ('FAILED',[managed],[]))
            self.assertFalse(missing['platform_skips'][0]['managed_passed'])
            self.assertEqual(self.summary(name,completed=[managed])['missing_methods'],[packaged])
            self.assertFalse(self.summary(name,skipped*2,[managed])['passed'])
            self.assertFalse(self.summary(name,skipped,[managed,packaged])['passed'])
            self.assertFalse(self.summary(name,[(packaged,'broken')],[managed])['passed'])
            self.assertFalse(self.summary(name,[('Other.test',R.NO_PACKAGED_CLI)],[managed])['passed'])
            name2 = 'custom-chart-render'
            adapter, equivalent = R.WINDOWS_EQUIVALENTS[name2]
            render = self.summary(name2, [(adapter,R.NO_PACKAGED_CLI)] +
                                  [(method,R.NO_NODE) for method in R.CHART_METHODS[name2]], [equivalent])
            self.assertEqual((render['status'],len(render['platform_skips']),len(render['pending_runtime'])),
                             ('PENDING',1,2))
            self.assertFalse(render['required_coverage'])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                R._print_summary(render)
            self.assertIn(R.NO_PACKAGED_CLI,out.getvalue())
            self.assertIn(R.NO_NODE,out.getvalue())
            render = self.summary(name2,[(adapter,R.NO_PACKAGED_CLI)],
                                  [equivalent,*R.CHART_METHODS[name2]],node=self.selection)
            self.assertEqual((render['status'],render['pending_runtime']),('PENDING',[]))
        with patch.object(R,'WINDOWS',False):
            self.assertFalse(self.summary(name,skipped,[managed])['passed'])
            self.assertTrue(self.summary(name,completed=[packaged])['required_coverage'])

    def test_managed_failure_does_not_relabel_the_platform_exclusion(self):
        for case, (packaged, managed) in R.WINDOWS_EQUIVALENTS.items():
            result = R.SourceResult(io.StringIO(),False,0)
            result.completed.add('Fixture.test_ok')
            result.testsRun = 3
            result.skipped.append((Mock(id=Mock(return_value='source_case.'+packaged)),R.NO_PACKAGED_CLI))
            result.errors.append((Mock(id=Mock(return_value='source_case.'+managed)), 'fixture error'))
            with self.subTest(case=case), patch.object(R,'WINDOWS',True):
                row = R.summarize(case,result,None)
                self.assertEqual((row['status'],row['errors'],row['unexpected_skips']),('FAILED',1,[]))
                self.assertEqual(row['platform_skips'][0]['managed_method'],managed)
                self.assertFalse(row['platform_skips'][0]['managed_passed'])
                self.assertIn(managed,row['missing_methods'])

    def test_child_platform_skip_requires_a_passing_managed_dashboard_check(self):
        name = 'dashboard-visual-native'
        packaged, managed = R.WINDOWS_EQUIVALENTS[name]
        with patch.object(R, 'WINDOWS', True), contextlib.redirect_stderr(io.StringIO()):
            summary = self.summary(name, [(packaged, R.NO_PACKAGED_CLI)], [managed])
            skipped, = summary['platform_skips']
            for changes in ({'platform_skips': []}, {'platform_skips': [dict(skipped, managed_passed=False)]},
                            {'missing_methods': [managed]}, {'errors': 1}, {'tests_run': 1}, {'skipped': 0}):
                data = json.dumps(dict(summary, **changes)).encode()
                with self.subTest(changes=changes), patch.object(R, '_bounded',
                        return_value=subprocess.CompletedProcess([], 0, data, b'')):
                    check = R.run_case(name, T)
                    self.assertEqual(check['status'], 'FAILED')
                    self.assertEqual(check['reason'], 'missing_or_invalid_test_summary')
                    self.assertFalse(check['passed'] or check['required_coverage'])

    def test_managed_dashboard_long_path_keeps_failure_and_skip_without_exposing_path(self):
        name = 'dashboard-visual-native'
        packaged, managed = R.WINDOWS_EQUIVALENTS[name]

        class Fixture(unittest.TestCase):
            def id(self):
                return 'source_case.' + (packaged if self._testMethodName == 'test_packaged' else managed)

            def test_packaged(self):
                self.skipTest(R.NO_PACKAGED_CLI)

            def test_managed(self):
                error = OSError('private fixture path')
                error.winerror = 206
                raise error

        stream = io.StringIO()
        with patch.object(R, 'WINDOWS', True), contextlib.redirect_stderr(io.StringIO()):
            result = unittest.TextTestRunner(stream=stream, resultclass=R.SourceResult).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(Fixture))
            row = R.summarize(name, result, None)
            self.assertNotIn('private fixture path', stream.getvalue())
            self.assertEqual((row['status'], row['errors'], row['skipped']), ('FAILED', 1, 1))
            self.assertFalse(row['platform_skips'][0]['managed_passed'])
            self.assertIn(managed, row['missing_methods'])
            self.assertEqual(row['diagnostic'], 'windows_path_too_long')
            data = b'private fixture path\n' + json.dumps(dict(row, recovery='private fixture path')).encode()
            with patch.object(R, '_bounded', return_value=subprocess.CompletedProcess([], 1, data, b'')):
                check = R.run_case(name, T)
            self.assertEqual((check['status'], check['exit_code']), ('FAILED', 1))
            self.assertIn('shorter', check['recovery'])
            self.assertNotIn('private fixture path', str(check))
            self.assertEqual(check['coverage']['platform_skips'], row['platform_skips'])

    def test_launcher_requires_windows_path_error_code_without_inferring_from_text(self):
        for native, code, expected in ((True, 206, True), (True, 5, False),
                                       (True, None, False), (False, 206, False)):
            error = OSError('private fixture path [WinError 206]')
            if code is not None:
                error.winerror = code
            with self.subTest(native=native, code=code), patch.object(R, 'WINDOWS', native), \
                    patch.object(R, '_bounded', side_effect=error), contextlib.redirect_stderr(io.StringIO()):
                row = R.run_case('metadata', T)
                self.assertEqual((row['status'], row['reason']), ('FAILED', 'bounded_check_failed'))
                self.assertEqual('diagnostic' in row, expected)
                self.assertNotIn('private fixture path', str(row))

    def test_windows_case_load_failure_reports_only_fixed_long_path_help(self):
        error = OSError('private fixture path')
        error.winerror = 206
        with patch.object(R, 'WINDOWS', True), patch.object(sys, 'argv', ['runner', '--case', 'dashboard-visual-native']), \
                patch.object(sys, 'meta_path', list(sys.meta_path)), patch.dict(os.environ), \
                patch.object(R, 'load', side_effect=error), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(R.main(), 1)
        self.assertNotIn('private fixture path', output.getvalue())
        row = json.loads(output.getvalue())
        self.assertEqual((row['status'], row['diagnostic']), ('FAILED', 'windows_path_too_long'))
        self.assertFalse(row['passed'] or row['required_coverage'])

    def test_intentional_timeout_reaps_a_synthetic_python_child(self):
        with tempfile.TemporaryDirectory() as work, self.assertRaisesRegex(
                T.ProcessError, 'windows_process.timeout|CLI deadline exceeded'):
            R._bounded(T, str(Path(work).resolve()), [sys.executable, '-I', '-S', '-B', '-c',
                       'import time; time.sleep(20)'], .25)

    def test_utf8_child_round_trip_does_not_hide_implicit_file_encodings_from_the_gate(self):
        source = ("from pathlib import Path\nimport sys\n"
                  "path = Path('synthetic.txt')\n"
                  "value = 'R\\xe9sidence \\xb7 Spring \\u201927 \\u2014 \\u6771\\u4eac'\n"
                  "path.write_text(value)\n"
                  "assert path.read_text() == value and path.read_bytes() == value.encode('utf-8')\n"
                  "print(sys.flags.utf8_mode)")
        with tempfile.TemporaryDirectory() as work:
            result = R._bounded(T, str(Path(work).resolve()),
                                [sys.executable, '-I', '-S', '-B', '-X', 'utf8', '-c', source], 10)
        self.assertEqual((result.returncode,result.stdout.strip()),(0,b'1'))
        lint = R.load('synthetic_utf8_review','scripts/check_text_encoding.py')
        self.assertEqual({(row['line'],row['reason']) for row in lint.inspect_source(source, 'fixture.py')},
                         {(5,'missing_encoding'),(6,'missing_encoding')})

    def test_timeout_cleanup_and_other_failures_have_distinct_receipts(self):
        for message,status,reason in (
            ('windows_process.timeout','TIMEOUT','case_timeout'),
            ('CLI deadline exceeded; reconcile any write intent','TIMEOUT','case_timeout'),
            ('windows_process.cleanup_timeout','FAILED','process_cleanup_failed'),
            ('windows_process.cleanup_failed','FAILED','process_cleanup_failed'),
            ('windows_process.pipe_or_output_limit','FAILED','bounded_check_failed')):
            with self.subTest(message=message):
                row, _ = self.run_case('metadata',effect=T.ProcessError(message))
                self.assertEqual((row['status'],row['reason']),(status,reason))
                self.assertIsNone(row['exit_code'])
        row, _ = self.run_case('metadata',effect=lambda *a,**kw: subprocess.CompletedProcess([],7,b'',b''))
        self.assertEqual((row['status'],row['exit_code']),('FAILED',7))
        class IntentionalFailure(unittest.TestCase):
            def runTest(self):
                self.fail('intentional')
        result = unittest.TextTestRunner(stream=io.StringIO(),resultclass=R.SourceResult).run(IntentionalFailure())
        summary = R.summarize('fixture',result,None)
        self.assertEqual((summary['failures'],summary['errors'],summary['status']),(1,0,'FAILED'))

    def test_windows_only_multiplier_deadline_and_write_once_progress(self):
        with patch.object(R, '_bounded', return_value=subprocess.CompletedProcess([],0,b'',b'')) as child, \
                contextlib.redirect_stderr(io.StringIO()):
            for native, timeout in ((False,30),(True,60)):
                with patch.object(R,'WINDOWS',native):
                    self.assertEqual(R.run_case('metadata',T,None,2)['timeout_seconds'],timeout)
                    prefix = 'o-' if native else 'oaa-source-check-'
                    folder = Path(child.call_args.args[1])
                    self.assertTrue(folder.name.startswith(prefix))
                    self.assertGreater(len(folder.name), len(prefix))
                    self.assertFalse(folder.exists())
                    cmd = child.call_args.args[2]
                    self.assertEqual(cmd[1:-3],['-I','-S','-B'] + (['-X','utf8'] if native else []))
            child.side_effect = T.ProcessError('windows_process.timeout')
            row = R.run_case('metadata',T,deadline=time.monotonic()+5)
            self.assertEqual((row['status'],row['reason']),('TIMEOUT','package_deadline'))
            self.assertLessEqual(row['timeout_seconds'],5)
            child.reset_mock()
            output = self.root/'report.json'
            with patch.object(R,'CASES',{'metadata':'test','workflow':'test'}):
                checks = R.package_checks(T,None,output,1,time.monotonic()-1)
                self.assertEqual([c['status'] for c in checks],['UNRUN','UNRUN'])
                for c in checks:
                    self.assertIsNone(c['started_at'])
                    file = self.root/'report.json.progress'/(c['case']+'.json')
                    self.assertEqual(json.loads(file.read_bytes()),c)
                with self.assertRaises(FileExistsError):
                    R.package_checks(T,None,output,1,None)
            child.assert_not_called()

    def test_default_focused_case_runs_in_process_without_a_wrapper(self):
        for native in (False,True):
            with self.subTest(native=native), patch.object(R,'WINDOWS',native), \
                    patch.object(sys,'argv',['validate_source.py','--case','metadata']), \
                    patch.object(sys,'meta_path',list(sys.meta_path)), patch.dict(os.environ), \
                    patch.object(R.runpy,'run_path') as run, patch.object(R,'_case_transport') as transport:
                self.assertEqual(R.main(),0)
                run.assert_called_once_with(str(R.ROOT/R.CASES['metadata']),run_name='__main__')
                transport.assert_not_called()

    def test_dashboard_timings_keep_coverage_and_exclude_skipped_and_unlisted_methods(self):
        for name, (packaged, managed) in R.WINDOWS_EQUIVALENTS.items():
            runtime = R.CHART_METHODS.get(name, ())
            methods = {method.split('.')[1]: method for method in runtime}
            methods.update(test_packaged=packaged, test_managed=managed)

            class Dashboard(unittest.TestCase):
                def id(self):
                    return 'source_case.' + methods.get(self._testMethodName, 'Fixture.test_other')

                def test_packaged(self):
                    self.skipTest(R.NO_PACKAGED_CLI)

                def test_managed(self):
                    pass

                def test_other(self):
                    pass

            for method in runtime:
                setattr(Dashboard, method.split('.')[1], unittest.skip(R.NO_NODE)(lambda self: None))
            module = SimpleNamespace(Dashboard=Dashboard)
            with self.subTest(case=name), patch.object(R, 'WINDOWS', True), \
                    contextlib.redirect_stdout(io.StringIO()):
                row = R._run_suite(name, module, None)
                self.assertEqual((row['run_mode'], row['timeout_seconds']), ('in_process', None))
                self.assertEqual((row['status'], row['tests_passed'], row['skipped']), ('PENDING', 2, 1 + len(runtime)))
                self.assertFalse(row['required_coverage'])
                timing = row['timing']
                self.assertEqual(list(timing['method_seconds']), [managed])
                self.assertGreaterEqual(timing['suite_seconds'], timing['method_seconds'][managed])
                self.assertGreaterEqual(timing['process_cpu_seconds'], 0)

    def test_timed_dashboard_failure_stays_failed(self):
        class Fixture(unittest.TestCase):
            def id(self):
                return 'source_case.' + R.WINDOWS_EQUIVALENTS['dashboard-visual-native'][0]

            def runTest(self):
                self.fail('synthetic assertion')

        with patch.object(R, 'WINDOWS', False), contextlib.redirect_stdout(io.StringIO()):
            row = R._run_suite('dashboard-visual-native', SimpleNamespace(Fixture=Fixture), None)
        self.assertEqual((row['status'], row['failures']), ('FAILED', 1))
        self.assertFalse(row['passed'] or row['required_coverage'])
        self.assertIn(R.WINDOWS_EQUIVALENTS['dashboard-visual-native'][0], row['timing']['method_seconds'])

    def test_managed_preview_budgets_are_windows_only_and_honor_package_deadlines(self):
        with patch.object(R, '_bounded', side_effect=T.ProcessError('windows_process.timeout')) as child, \
                contextlib.redirect_stderr(io.StringIO()):
            for name, seconds in (('custom-chart-render', 450), ('dashboard-visual-native', 780)):
                for native in (True, False):
                    with self.subTest(name=name, native=native), patch.object(R, 'WINDOWS', native):
                        row = R.run_case(name, T)
                        self.assertEqual(row['timeout_seconds'], seconds if native else 120)
                        self.assertEqual(child.call_args.args[3], row['timeout_seconds'])
                        self.assertEqual((row['status'], row['reason']), ('TIMEOUT', 'case_timeout'))
                        self.assertFalse(row['passed'] or row['required_coverage'])
                        limited = R.run_case(name, T, multiplier=4, deadline=time.monotonic()+30)
                        self.assertLessEqual(child.call_args.args[3], 30)
                        self.assertEqual((limited['status'], limited['reason']), ('TIMEOUT', 'package_deadline'))
            with patch.object(R, 'WINDOWS', True):
                self.assertEqual(R.run_case('workflow', T)['timeout_seconds'], 120)

    def test_focused_windows_multiplier_scales_once_and_keeps_flat_summary(self):
        name = 'dashboard-visual-native'
        packaged, managed = R.WINDOWS_EQUIVALENTS[name]
        with patch.object(R,'WINDOWS',True):
            summary = self.summary(name,[(packaged,R.NO_PACKAGED_CLI)],[managed])
        summary['timing'] = dict(suite_seconds=2, process_cpu_seconds=1, method_seconds={managed: 1})
        child_summary = dict(summary, run_mode='in_process', timeout_seconds=None)
        data = b'fixture output\n' + json.dumps(child_summary).encode() + b'\n'
        transport = Mock(ProcessError=T.ProcessError)
        transport._files.return_value.read_path.return_value = b'fixture interpreter'
        for factor in range(1,5):
            argv = ['validate_source.py','--case',name,'--windows-timeout-multiplier',str(factor)]
            with self.subTest(factor=factor), patch.object(sys,'argv',argv), patch.object(R,'WINDOWS',True), \
                    patch.object(sys,'meta_path',list(sys.meta_path)), patch.dict(os.environ), \
                    patch.object(R,'_transport',return_value=transport), \
                    patch.object(R,'_bounded',return_value=subprocess.CompletedProcess([],0,data,b'')) as child, \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(R.main(),0)
                child.assert_called_once()
                tx, folder, cmd, timeout = child.call_args.args
                self.assertEqual(tx.python_digest,hashlib.sha256(b'fixture interpreter').hexdigest())
                self.assertFalse(Path(folder).exists())
                self.assertEqual(cmd,[sys.executable,'-I','-S','-B','-X','utf8',
                                      str(R.ROOT/'scripts/validate_source.py'),'--case',name])
                self.assertEqual(timeout,780*factor)
                log, line = out.getvalue().splitlines()
                self.assertEqual(log,'fixture output')
                row = json.loads(line)
                self.assertEqual(row['timeout_seconds'],timeout)
                self.assertEqual(row['run_mode'],'bounded_child')
                self.assertEqual(row['cleanup'],'complete')
                self.assertEqual({k:row[k] for k in summary},summary)

    def test_focused_multiplier_rejects_invalid_bounds_and_package_budget(self):
        for native, options in ((True,['--windows-timeout-multiplier','0']),
                                (True,['--windows-timeout-multiplier','5']),
                                (False,['--windows-timeout-multiplier','3']),
                                (True,['--package-timeout-seconds','60','--windows-timeout-multiplier','2'])):
            with self.subTest(options=options), patch.object(R,'WINDOWS',native), \
                    patch.object(sys,'argv',['validate_source.py','--case','metadata',*options]), \
                    patch.object(R,'_transport') as transport, contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                R.main()
            self.assertEqual(caught.exception.code,2)
            transport.assert_not_called()

    def test_focused_timeout_cleanup_and_assertion_failure_exit_nonzero(self):
        args = ['validate_source.py','--case','custom-chart-render','--windows-timeout-multiplier','3']
        failed = dict(case='custom-chart-render',status='FAILED',tests_passed=1,passed=False,
                      required_coverage=False,failures=1)
        for result,status,reason in ((T.ProcessError('windows_process.timeout'),'TIMEOUT','case_timeout'),
                (T.ProcessError('windows_process.cleanup_timeout'),'FAILED','process_cleanup_failed'),
                (subprocess.CompletedProcess([],1,json.dumps(failed).encode(),b''),'FAILED',None)):
            with self.subTest(reason=reason), patch.object(sys,'argv',args), patch.object(R,'WINDOWS',True), \
                    patch.object(sys,'meta_path',list(sys.meta_path)), patch.dict(os.environ), \
                    patch.object(R,'_case_transport',return_value=T), patch.object(R,'_bounded',side_effect=[result]), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(R.main(),1)
                row = json.loads(out.getvalue())
                self.assertEqual((row['status'],row.get('reason'),row['timeout_seconds']),(status,reason,1350))
                self.assertEqual(row['run_mode'], 'bounded_child')
                self.assertNotIn('timing', row)
                if reason is None:
                    self.assertEqual(row['failures'],1)

    def test_pending_does_not_pass_the_package_or_increment_failure_count(self):
        args = ['validate_source.py','--full-package']
        row = dict(case='custom-chart-rules',passed=True,status='PENDING',required_coverage=False)
        with patch.object(R,'WINDOWS',True):
            case = 'dashboard-visual-native'
            packaged, managed = R.WINDOWS_EQUIVALENTS[case]
            coverage = self.summary(case,[(packaged,R.NO_PACKAGED_CLI)],[managed])
            platform = dict(row,case=case,coverage=coverage)
        with patch.object(sys,'argv',args), patch.object(sys,'meta_path',list(sys.meta_path)), \
                patch.dict(os.environ), patch.object(R,'source_pins',return_value={}), \
                patch.object(R,'_transport',return_value=T), patch.object(R,'package_checks',return_value=[row,platform]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(R.main(),1)
        report = json.loads(out.getvalue())
        self.assertFalse(report['required_coverage'])
        self.assertEqual(report['checks'][1]['platform_skips'],coverage['platform_skips'])
        self.assertEqual((report['counts']['PENDING'],report['counts']['FAILED']),(2,0))


if __name__ == '__main__':
    unittest.main()
