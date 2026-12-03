"""Filesystem qualification. Native NT tests require Windows 11 x64 on local NTFS."""
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'omni-artifact-accelerator' / 'scripts'


def module(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    instance = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(instance)
    return instance


W = module('windows_files')
S = module('stage_gates')
P = S._helpers(None)


class WindowsHandleNamingTests(unittest.TestCase):
    def test_normalizes_only_verified_components_and_preserves_missing_suffix(self):
        held = set()
        visited = []
        @contextmanager
        def handle(name):
            held.add(name)
            try:
                yield name
            finally:
                held.remove(name)

        def open_child(parent, name, access, directory):
            self.assertIn(parent, held)
            visited.append(name)
            if name == 'New folder':
                raise FileNotFoundError(name)
            self.assertIn(name, ('WORKSP~1', 'wORKspace with spaces'))
            return handle('checked workspace')

        def final_name(current, buffer, length, flags):
            self.assertIn(current, held)
            self.assertEqual(current, 'checked workspace')
            self.assertEqual(flags, 0)
            buffer.value = kernel_name
            return len(buffer.value)

        api = Mock()
        api.GetFinalPathNameByHandleW.side_effect = final_name
        def absolute(path):
            return PureWindowsPath(r'C:\fixture').joinpath(path)
        kernel_name = r'\\?\C:\Workspace with spaces'
        with patch.object(W, 'canonical_path', side_effect=absolute), \
                patch.object(W, '_volume', side_effect=lambda _: handle('checked volume')), \
                patch.object(W, '_child', side_effect=open_child), patch.object(W, '_api', return_value=api):
            for requested, suffix in ((r'C:\WORKSP~1', ()), (r'C:\WORKSP~1\New folder\file.json', ('New folder', 'file.json'))):
                with self.subTest(requested=requested):
                    visited.clear()
                    self.assertEqual(W.no_links(requested), PureWindowsPath(r'C:\Workspace with spaces').joinpath(*suffix))
                    self.assertEqual(visited, ['WORKSP~1', *suffix[:1]])
                    self.assertEqual(held, set())
            case_only = r'c:\wORKspace with spaces'
            self.assertEqual(str(W.no_links(case_only)), case_only)  # Journal roots retain exact spelling.
            kernel_name = r'\\?\UNC\example.invalid\share'
            with self.assertRaisesRegex(ValueError, 'direct_local_windows_drive_required'):
                W.no_links(r'C:\WORKSP~1')


@unittest.skipUnless(os.name == 'nt', 'requires native Windows filesystem APIs')
class NativeWindowsFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.root = self.parent / 'private'
        self.assertEqual(W.check_workspace(self.parent)['filesystem'], 'NTFS')
        W.mkdir_private(self.root)

    def project_cli(self, *args, expected=(0,)):
        command = [sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'analyst_project.py')]
        result = subprocess.run(command + list(map(str, args)), capture_output=True, text=True, timeout=30)
        self.assertIn(result.returncode, expected, result.stderr or result.stdout)
        return result

    def init_project(self, root, policy='conversation-evidence-v1', expected=(0,), surface='app'):
        return self.project_cli('init', '--output', root, '--name', 'Windows preview', '--mode',
                                'migration', '--migration-treatment', 'preserve', '--surface', surface,
                                '--branding', 'none', '--selection-policy', policy, expected=expected)

    def status(self, root):
        return json.loads(self.project_cli('stage-status', '--project', root, expected=(0, 1)).stdout)

    def test_dacl_paths_and_no_clobber_directory_publish(self):
        self.assertEqual(W.check_private_project(self.root), self.root)
        with self.assertRaises(ValueError):
            W.check_private_project(self.parent)  # Standard temporary directory inherits its ACL.
        target = self.parent / 'engagement'
        source = self.root / 'facts.json'
        W.private_write(source, b'old')
        with self.assertRaises(FileExistsError):
            W.private_write(source, b'other')
        with self.assertRaises(FileNotFoundError):
            W.private_write(self.root / 'missing', b'other', replace=True)
        W.private_write(source, b'new', replace=True)
        W.publish_directory(self.root, target)
        self.assertFalse(self.root.exists())
        self.assertEqual(W.read_path(target / 'facts.json', 3), b'new')
        W.mkdir_private(self.root)
        with self.assertRaises(OSError):
            W.publish_directory(self.root, target)
        self.assertEqual(W.read_path(target / 'facts.json', 3), b'new')

    def test_shared_and_exclusive_admission_across_processes(self):
        lock = self.root / '.test-lock'
        code = """import importlib.util, sys
spec = importlib.util.spec_from_file_location('winfiles', sys.argv[1])
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
try:
    with backend.locked_path(sys.argv[2], shared=(sys.argv[3] == 'shared')):
        print('acquired')
except BlockingIOError:
    print('busy')
"""
        def probe(mode):
            result = subprocess.run([sys.executable, '-I', '-S', '-c', code, str(SCRIPTS / 'windows_files.py'),
                                     str(lock), mode], check=True, capture_output=True, text=True, timeout=20)
            return result.stdout.strip()
        with W.locked_path(lock, shared=True):
            self.assertEqual(probe('shared'), 'acquired')
            self.assertEqual(probe('exclusive'), 'busy')
        self.assertEqual(probe('exclusive'), 'acquired')

    def test_private_pair_and_journal_commit_preserve_old_state_on_failure(self):
        W.private_write(self.root / 'record', b'exists')
        with self.assertRaises(FileExistsError):
            W.write_pair(self.root, 'new-output', b'first', 'record', b'second')
        self.assertFalse((self.root / 'new-output').exists())
        with S._root_fd(self.root, P) as (_, cap):
            with S._locked(cap):
                S._atomic(cap, {'events': [1]}, P)
                with self.assertRaisesRegex(ValueError, 'stage_gate_busy'):
                    with S._locked(cap):
                        self.fail('second writer admitted')
                with patch.object(S._windows(), '_rename', side_effect=OSError('interruption')):
                    with self.assertRaises(OSError):
                        S._atomic(cap, {'events': [2]}, P)
            self.assertEqual(S._read(cap, S.JOURNAL, 128), b'{"events":[1]}\n')
        self.assertEqual(list(self.root.glob('.oaa-*')), [])

    def test_validation_snapshot_rereads_and_rejects_hardlinks(self):
        path = self.root / 'evidence'
        W.private_write(path, b'before')
        snapshot = P.validation_helper()
        with self.assertRaises(snapshot.Changed):
            with snapshot.operation(self.root):
                self.assertEqual(snapshot.read(path, 6), b'before')
                W.private_write(path, b'after!', replace=True)
        with self.assertRaises(ValueError):
            W.read_path(path, 3)
        os.link(path, self.root / 'second-name')
        with self.assertRaises(ValueError):
            W.read_path(path, 100)

    def test_native_ntfs_rejects_shared_outputs_aliases_and_overwrites(self):
        source = SCRIPTS.parents[1] / "omni-artifact-translator/scripts/looker_capture.py"
        spec = importlib.util.spec_from_file_location("native_looker_capture", source)
        capture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(capture)
        files = capture.F
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            with self.assertRaises(ValueError):
                files.private_directory(parent)
            root = files.private_directory(parent / "private")
            pin = files.write_once(root, "original.sql", b"SELECT 1")
            with self.assertRaises(FileExistsError):
                files.write_once(root, "original.sql", b"changed")
            self.assertEqual(files.read_pin(root, pin), b"SELECT 1")
            for name in ("original.sql:other", "NUL", "original.sql."):
                with self.assertRaises(ValueError):
                    files.read_file(root / name)

    def test_directory_reparse_points_are_rejected_on_read_and_write(self):
        import _winapi
        destination, alias = self.parent / 'outside', self.root / 'junction'
        destination.mkdir()
        (destination / 'proof').write_bytes(b'retain')
        if not hasattr(_winapi, 'CreateJunction'):
            self.skipTest('runtime lacks the standard junction fixture helper')
        _winapi.CreateJunction(str(destination), str(alias))
        try:
            for operation in (lambda: W.no_links(alias / 'proof'), lambda: W.read_path(alias / 'proof', 16),
                              lambda: W.private_write(alias / 'proof', b'wrong', replace=True)):
                with self.assertRaises((ValueError, OSError)):
                    operation()
            self.assertEqual((destination / 'proof').read_bytes(), b'retain')
        finally:
            os.rmdir(alias)


    def test_native_separate_process_init_then_resume(self):
        root = self.parent / 'Analyst preview'
        preflight = self.project_cli('workspace-setup', '--workspace', self.parent, '--route', 'offline')
        self.assertEqual(json.loads(preflight.stdout)['workflow'], 'windows_preview')
        self.init_project(root)
        first = self.status(root)
        self.assertEqual(first['next_stage'], 'access')
        self.assertEqual(first['selection_policy'], 'conversation-evidence-v1')
        self.assertEqual(first['tail_sha256'], self.status(root)['tail_sha256'])
        self.assertFalse(first['release_ready'])
        journal = json.loads(W.read_path(root / S.JOURNAL, S.MAX_JOURNAL_BYTES))
        self.assertEqual(journal['engagement'], str(root.resolve()))
        self.assertEqual([e['sha256'] for e in journal['events']], [first['tail_sha256']])

    def test_native_short_parent_init_status_and_record_share_one_journal(self):
        import ctypes
        from ctypes import wintypes
        parent = self.parent / 'Workspace with a long name'
        parent.mkdir()
        parent = parent.resolve(strict=True)
        short_path = ctypes.WinDLL('kernel32', use_last_error=True).GetShortPathNameW
        short_path.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        short_path.restype = wintypes.DWORD
        length = short_path(str(parent), None, 0)
        if not length:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_unicode_buffer(length)
        self.assertGreater(short_path(str(parent), buffer, length), 0)
        short_parent = Path(buffer.value)
        if short_parent.name.casefold() == parent.name.casefold():
            self.skipTest('NTFS created this directory without a distinct 8.3 name')
        for policy in ('conversation-evidence-v1', 'host-verified-v1'):
            with self.subTest(policy=policy):
                long_root = parent / policy
                short_root = short_parent / policy
                self.init_project(short_root, policy, surface='dashboard')
                first = self.status(long_root)
                self.assertEqual(first['next_stage'], 'access')
                self.assertEqual(first['selection_policy'], policy)
                self.assertEqual(first['tail_sha256'], self.status(short_root)['tail_sha256'])
                if policy == 'host-verified-v1':
                    evidence = 'evidence/policy-decision.json'
                    W.private_write(long_root / evidence, b'{"choice":"chat policy for this synthetic test"}')
                    request = long_root / 'inputs' / 'policy-record.json'
                    W.private_write(request, json.dumps({'stage': 'selection_policy',
                        'selection_policy': 'conversation-evidence-v1', 'expected_tail_sha256': first['tail_sha256'],
                        'evidence': {'policy_decision': evidence}}).encode())
                    self.project_cli('stage-record', '--project', short_root, '--request', request)
                journal = json.loads(W.read_path(long_root / S.JOURNAL, S.MAX_JOURNAL_BYTES))
                self.assertEqual(journal['engagement'], str(long_root.resolve()))
                self.assertEqual(len(journal['events']), 1)
                self.assertEqual(self.status(long_root)['tail_sha256'], journal['events'][0]['sha256'])

    def test_project_cli_rejects_junction_before_resolving_its_destination(self):
        import _winapi
        if not hasattr(_winapi, 'CreateJunction'):
            self.skipTest('runtime lacks the standard junction fixture helper')
        root = self.parent / 'real project'
        self.init_project(root)
        original = W.read_path(root / S.JOURNAL, S.MAX_JOURNAL_BYTES)
        alias = self.parent / 'alternate'
        _winapi.CreateJunction(str(root), str(alias))
        try:
            response = self.project_cli('stage-status', '--project', alias, expected=(1, 2))
            if response.stdout:
                self.assertIsNone(json.loads(response.stdout).get('tail_sha256'))
            self.init_project(alias / 'new project', expected=(2,))
            self.assertFalse((root / 'new project').exists())
            self.assertEqual(W.read_path(root / S.JOURNAL, S.MAX_JOURNAL_BYTES), original)
        finally:
            os.rmdir(alias)


if __name__ == '__main__':
    unittest.main()
