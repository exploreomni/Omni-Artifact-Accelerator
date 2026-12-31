"""Coverage, sanitization and read-only installation verification for the offline runner."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


runner = load(HERE / 'accelerator_parity.py')
install = load(HERE.parent / 'scripts/install_skills.py')


def example(native):
    suites = {}
    for repo, name, count in runner.cases(native):
        row = dict(tests=count, skipped=0, status='PASS')
        if name == 'test_windows_files':
            row['ntfs'] = {name: 'ok' if native else 'skipped' for name in runner.NATIVE_FILE_TESTS}
            if not native:
                row.update(status='EXPECTED_NATIVE_SKIPS', skipped=9)
        suites[repo + '/' + name] = row
    skipped = sum(s['skipped'] for s in suites.values())
    return dict(suites=suites, python='3.12.10', skipped=skipped,
                passed=sum(s['tests'] for s in suites.values()) - skipped, stage='complete', inputs='synthetic', windows_build=22000, powershell='7.4.0',
                sources={k: dict(clean=True, revision='a' * 40) for k in ['oaa', 'dma']},
                skill_digests={k: 'f' * 64 for k in ['oaa', 'dma']},
                platform='win32' if native else 'darwin', status='PASS' if native else 'REHEARSAL')


class RunnerTests(unittest.TestCase):
    def test_paired_setup_counts_and_private_file_platform_gate(self):
        for repo in ('dma', 'oaa'):
            for native in (False, True):
                suites = runner.cases(native)
                self.assertEqual(suites.count((repo, 'test_accelerator_start', 39)), 1)
                self.assertEqual(suites.count((repo, 'test_accelerator_setup', 16)), 1)
                self.assertEqual(suites.count((repo, 'test_dependency_review', 12)), 1)
                self.assertEqual(suites.count((repo, 'test_accelerator_workspace', 6)), 1)
                self.assertEqual(suites.count((repo, 'test_accelerator_tour', 12)), 1)
                self.assertEqual(suites.count((repo, 'test_accelerator_interview', 23)), 1)
                self.assertEqual(suites.count((repo, 'test_interview_draft', 15)), 1)
                self.assertEqual(suites.count((repo, 'test_interview_recovery', 9)), 1)
                self.assertEqual(suites.count((repo, 'test_interview_decisions', 4)), 1)
                self.assertEqual(suites.count((repo, 'test_api_setup', 21)), 1)
                self.assertEqual(suites.count((repo, 'test_chat_setup', 15)), 1)
                self.assertEqual(suites.count((repo, 'test_migration_environment', 9)), 1)
                self.assertEqual(suites.count((repo, 'test_sigma_interview', 12)), 1)
                reviews = 20 if repo == 'oaa' else 15
                self.assertEqual(suites.count((repo, 'test_sigma_chat_review', reviews)), 1)
                self.assertEqual(suites.count(('oaa', 'test_lightdash_capture', 11)), 1)
                self.assertEqual(suites.count(('dma', 'test_lightdash_model', 22)), 1)
                self.assertEqual(suites.count(('dma', 'test_lightdash_results', 6)), 1)
                self.assertEqual(suites.count(('dma', 'test_lightdash_coverage', 10)), 1)
                self.assertEqual(suites.count(('oaa', 'test_lightdash_content', 15)), 1)
                self.assertEqual(suites.count(('oaa', 'test_lightdash_drift', 15)), 1)
                self.assertEqual(suites.count((repo, 'test_migration_chat_review', 12)), 1)
                self.assertEqual(suites.count(('oaa', 'lightdash_review_journey', 15)), 1)
                self.assertEqual(suites.count(('oaa', 'lightdash_validation_journey', 16)), 1)
                self.assertEqual(suites.count(('oaa', 'lightdash_desktop_journey', 20)), 1)
                self.assertEqual(suites.count(('oaa', 'lightdash_journey', 8)), 1)
                self.assertEqual(suites.count(('oaa', 'test_sigma_pilot', 11)), 1)
                self.assertEqual(suites.count((repo, 'test_databricks_aibi_interview', 8)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_capture', 11)), 1)
                self.assertEqual(suites.count(('dma', 'test_databricks_aibi_model', 15)), 1)
                self.assertEqual(suites.count(('oaa', 'databricks_aibi_journey', 7)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_content', 4)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_drift', 12)), 1)
                self.assertEqual(suites.count(('oaa', 'databricks_aibi_review_journey', 16)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_reader', 11)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_access', 13)), 1)
                self.assertEqual(suites.count(('dma', 'test_databricks_aibi_results', 11)), 1)
                self.assertEqual(suites.count(('dma', 'test_databricks_aibi_parameters', 6)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_visual', 11)), 1)
                self.assertEqual(suites.count(('oaa', 'databricks_aibi_validation_journey', 16)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_readback', 7)), 1)
                self.assertEqual(suites.count(('dma', 'test_databricks_aibi_branch', 10)), 1)
                self.assertEqual(suites.count(('oaa', 'test_databricks_aibi_candidate', 4)), 1)
                self.assertEqual(suites.count(('oaa', 'databricks_aibi_build_journey', 15)), 1)
                private = [count for package, name, count in suites
                           if package == repo and name == 'test_windows_private_credentials']
                self.assertEqual(private, [11] if native else [])

    def test_synthetic_workspace_and_app_storage_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with patch.object(runner.os, 'name', 'nt'):
                environment = runner.isolated_environment(work)
            for key in ('LOCALAPPDATA', 'APPDATA'):
                child = Path(environment[key])
                self.assertEqual(child.parent, work)
                self.assertTrue(child.is_dir())
            self.assertEqual(environment['TEMP'], str(work))

    def test_checkout_requires_original_file_bytes_even_if_git_normalizes_line_endings(self):
        raw = b'synthetic\n'
        oid = hashlib.sha256(b'blob 10\0' + raw).hexdigest()
        index = '100644 ' + oid + ' 0\texample.txt\0'
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'example.txt'
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                runner.verify_checkout(root, index)
            path.write_bytes(raw)
            runner.verify_checkout(root, index)
            path.write_bytes(raw.replace(b'\n', b'\r\n'))
            with self.assertRaisesRegex(ValueError, 'bytes differ'):
                runner.verify_checkout(root, index)
            for bad in ('', index.replace('example.txt', '../other'), index.replace('100644', '120000')):
                with self.assertRaises(ValueError):
                    runner.verify_checkout(root, bad)

    def test_partial_setup_evidence_never_matches(self):
        log = 'Ran 11 tests in 0.01s\n\nOK (skipped=5)\n'
        row = runner.summary('test_windows_private_credentials', 0, log, 11, True)
        self.assertEqual(row['status'], 'INCOMPLETE')
        for repo in ('dma', 'oaa'):
            for native in (False, True):
                for name in ('test_api_setup', 'test_accelerator_interview',
                             'test_accelerator_start', 'test_chat_setup'):
                    mac, windows = example(False), example(True)
                    target = windows if native else mac
                    target['suites'][repo + '/' + name]['tests'] -= 1
                    target['passed'] -= 1
                    with self.subTest(repo=repo, native=native, suite=name), self.assertRaisesRegex(
                            ValueError, 'unexpected skips or case count'):
                        runner.compare(mac, windows)
            windows = example(True)
            windows['suites'][repo + '/test_windows_private_credentials'] = row
            with self.assertRaises(ValueError):
                runner.compare(example(False), windows)

    def test_install_plan_verify_and_drift_use_the_real_host_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            source = base / 'release'
            target = base / 'private skills'
            target.mkdir()
            name = 'omni-artifact-accelerator'
            folder = source / 'skills' / name
            folder.mkdir(parents=True)
            (source / 'package.json').write_bytes(json.dumps(dict(name=name, skills=[name], version='1')).encode())
            (folder / 'SKILL.md').write_bytes(b'example\n')
            plan = install.install(target, source=source)
            self.assertFalse(plan['applied'] or list(target.iterdir()))
            (target / name).mkdir()
            copy = target / name / 'SKILL.md'
            copy.write_bytes(b'example\n')
            self.assertEqual(install.verify(target, source)['status'], 'matching')
            copy.write_bytes(b'example\r\n')
            self.assertEqual(install.verify(target, source)['status'], 'drift')
            with self.assertRaises(ValueError):
                install.install(target, source=source)
            self.assertEqual(copy.read_bytes(), b'example\r\n')

    def test_never_qualify_skips_or_missing_tests(self):
        partial = 'Ran 2 tests in 0.008s\n\nOK (skipped=1)\n'
        self.assertEqual(runner.summary('example', 0, partial, 2, True)['status'], 'INCOMPLETE')
        self.assertEqual(runner.summary('example', 0, partial.split(' (')[0], 3, True)['status'], 'INCOMPLETE')
        self.assertEqual(runner.summary('example', 0, '', 1, True)['status'], 'FAIL')

    def test_current_entry_manifest_matches_real_checked_in_tests(self):
        # Independent discovery without importing or executing any test module.
        # These shared suites use explicit methods and the same counts in DMA.
        local_only = ('test_parity_runner', 'test_dashboard_timings', 'test_desktop_matrix',
                      'test_windows_release', 'test_windows_files', 'test_omni_draft_open',
                      'test_windows_draft_transport', 'test_windows_draft_host', 'test_windows_draft_updates',
                      'test_windows_draft_consent', 'test_windows_draft_api', 'test_windows_draft_local',
                      'test_windows_local_update', 'test_windows_app_publish')
        for name in ('test_accelerator_start', 'test_accelerator_setup', 'test_accelerator_interview', 'test_windows_paths',
                     'test_chat_setup', 'test_api_setup', 'test_windows_private_credentials', 'test_dependency_review',
                     *local_only):
            source = ast.parse((HERE / (name + '.py')).read_bytes())
            tests = {(cls.name, m.name) for cls in source.body if isinstance(cls, ast.ClassDef)
                     for m in cls.body if isinstance(m, ast.FunctionDef) and m.name.startswith('test_')}
            with self.subTest(module=name):
                for repo in (('oaa',) if name in local_only else ('oaa', 'dma')):
                    self.assertIn((repo, name, len(tests)), runner.cases(True))
                if name == 'test_windows_files':
                    self.assertEqual({m for cls, m in tests if cls == 'NativeWindowsFiles'}, runner.NATIVE_FILE_TESTS)

    def test_ambiguous_or_unexpected_outcomes_never_pass(self):
        success = 'Ran 1 test in 0.01s\n\nOK\n'
        for log in (success + success, success.replace('OK', 'OK (expected failures=1)'),
                    success.replace('OK', 'OK (unexpected successes=1)')):
            self.assertNotEqual(runner.summary('example', 0, log, 1, True)['status'], 'PASS')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'receipt.json'
            path.write_bytes(b'{"status":"FAIL","status":"PASS"}')
            with self.assertRaises(ValueError):
                runner.receipt(path)

    def test_totals_runtime_and_native_case_identities_must_match(self):
        for field, wrong in (('passed', 0), ('skipped', 1), ('python', '3.12.9')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                runner.compare(example(False), dict(example(True), **{field: wrong}))
        # Equal but unrelated names on both sides cannot certify native coverage.
        pair = example(False), example(True)
        for report in pair:
            ids = report['suites']['oaa/test_windows_files']['ntfs']
            ids['test_placeholder'] = ids.pop(min(ids))
        with self.assertRaises(ValueError):
            runner.compare(*pair)

    def test_no_external_values_in_failure_receipt(self):
        log = 'FAIL: test_case (module.Sample)\nuser input omitted in report\nRan 1 test in 0.01s\nFAILED\n'
        row = runner.summary('example', 1, log, 1, True)
        self.assertEqual(row['failures'], ['test_case'])
        self.assertNotIn('user input', json.dumps(row))

    def test_match_only_clean_identical_pairs(self):
        mac, windows = example(False), example(True)
        runner.compare(mac, windows)
        for key in ('oaa', 'dma'):
            for prop, value in (('revision', '9' * 40), ('clean', False)):
                data = example(True)
                data['sources'][key][prop] = value
                with self.assertRaises(ValueError):
                    runner.compare(mac, data)
            windows['skill_digests'][key] = '0' * 64
            with self.assertRaises(ValueError):
                runner.compare(mac, windows)
            windows = example(True)

    def test_native_only_missing_case_never_matches(self):
        mac, windows = example(False), example(True)
        windows['suites']['oaa/test_windows_files']['ntfs'][min(runner.NATIVE_FILE_TESTS)] = 'skipped'
        with self.assertRaises(ValueError):
            runner.compare(mac, windows)
        windows = example(True)
        del windows['suites']['dma/native_windows_delivery_smoke']
        with self.assertRaises(ValueError):
            runner.compare(mac, windows)


if __name__ == '__main__':
    unittest.main()
