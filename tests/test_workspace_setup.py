"""Routing and lifecycle checks. Kernel behavior requires a native Windows run."""
import importlib.util
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/omni-artifact-accelerator/scripts/analyst_project.py'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class WorkspaceSetupTests(unittest.TestCase):
    def setUp(self):
        self.ap = load('test_platform_entry', SCRIPT)
        self.setup = self.ap.routing_helper('workspace_setup')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def test_posix_report_requires_no_windows_module_or_host_connection(self):
        with mock.patch.object(sys, 'platform', 'darwin'):
            loader = mock.Mock(wraps=self.ap.routing_helper)
            result = self.setup.inspect(self.folder, 'offline', None, False, loader)
        self.assertEqual(result['workflow'], 'existing_posix_route')
        self.assertFalse(result['native_write_authorized'])
        self.assertEqual(loader.call_args_list, [mock.call('omni_cli_setup')])

    def test_valid_windows_workspace_continues_locally_like_macos(self):
        windows = mock.Mock()
        modules = {'windows_files': windows, 'omni_cli_setup': self.ap.routing_helper('omni_cli_setup')}
        with mock.patch.object(sys, 'platform', 'darwin'):
            mac = self.setup.inspect(self.folder, 'offline', None, False, modules.__getitem__)
        with mock.patch.object(sys, 'platform', 'win32'):
            result = self.setup.inspect(self.folder, 'offline', None, False, modules.__getitem__)
        windows.check_workspace.assert_called_once_with(self.folder)
        self.assertEqual(result['workflow'], 'windows_preview')
        self.assertEqual(result['next_action'], mac['next_action'])
        self.assertIn('existing project', result['next_action'])
        self.assertEqual(result['qualification'], 'local_setup_only')
        self.assertEqual(result['connection']['route'], 'offline')
        self.assertFalse(result['native_write_authorized'])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_blocked_local_workspace_preserves_choices_without_selecting_mcp(self):
        nt_files = mock.Mock()
        nt_files.check_workspace.side_effect = ValueError('fixed_local_ntfs_volume_required')
        modules = {'windows_files': nt_files, 'omni_cli_setup': self.ap.routing_helper('omni_cli_setup')}
        with mock.patch.object(sys, 'platform', 'win32'), mock.patch.object(
                modules['omni_cli_setup'], 'inspect_cli', return_value={'status': 'prepare_install_offer'}):
            result = self.setup.inspect(self.folder, 'auto', 'omni_list_topics', True, modules.__getitem__)
        self.assertEqual(result['workflow'], 'blocked')
        self.assertEqual(result['connection']['route'], 'auto')
        self.assertEqual(result['connection']['status'], 'choose_connection')
        self.assertEqual(result['connection']['tool'], 'omni_list_topics')
        self.assertEqual(result['reason'], 'fixed_local_ntfs_volume_required')
        self.assertFalse(result['native_write_authorized'])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_windows_init_checks_before_mkdir_and_exposes_only_complete_project(self):
        target = self.folder / 'My project'
        opts = (target, 'Local preview', 'net-new', 'app')
        with self.windows_init_route() as native:
            native.check_workspace.side_effect = ValueError('unsupported_test_host')
            with self.assertRaisesRegex(ValueError, 'unsupported_test_host'):
                self.ap.init(*opts)
            self.assertEqual(list(self.folder.iterdir()), [])
            native.check_workspace.side_effect = None
            with mock.patch.object(self.ap, '_populate_project', side_effect=ValueError('interrupted')):
                with self.assertRaisesRegex(ValueError, 'Inspect private staging'):
                    self.ap.init(*opts)
            self.assertFalse(target.exists())
            native.publish_directory.assert_not_called()
            with mock.patch.object(self.ap, '_populate_project', return_value={'status': 'initialized'}):
                self.assertEqual(self.ap.init(*opts)['project'], str(target))
            with self.assertRaisesRegex(ValueError, 'use a new directory'):
                self.ap.init(*opts)
            self.assertEqual(native.publish_directory.call_count, 1)

    @contextmanager
    def windows_init_route(self):
        # Exercise the production Windows control flow and the host's real stage recorder/replayer.
        # On POSIX, substitute only the Windows filesystem primitives used to populate and rename.
        route = self.ap.routing_helper
        native = mock.Mock(wraps=route('windows_files'))
        if os.name != 'nt':
            native.check_workspace.return_value = {'status': 'preview'}
            native.no_links.side_effect = lambda path: Path(path).absolute()
            native.mkdir_private.side_effect = lambda path: path.mkdir(mode=0o700)
            def write(path, data, replace=False):
                with path.open('wb' if replace else 'xb') as stream:
                    stream.write(data)
            native.private_write.side_effect = write
            native.publish_directory.side_effect = lambda stage, final: stage.rename(final)
        def load_helper(name):
            return native if name == 'windows_files' else route(name)
        with mock.patch.object(self.ap, 'os', wraps=os) as env, mock.patch.object(self.ap, 'routing_helper', load_helper):
            env.name = 'nt'
            yield native

    def init_migration(self, output, policy='conversation-evidence-v1'):
        return self.ap.init(output, 'Migration', 'migration', 'dashboard', branding='none',
                            migration_treatment='preserve', selection_policy=policy)

    def test_published_selection_policy_has_one_event_bound_to_the_final_path(self):
        journal_name = self.ap.routing_helper('stage_gates').JOURNAL
        with self.windows_init_route():
            for policy in ('conversation-evidence-v1', 'host-verified-v1'):
                with self.subTest(policy=policy):
                    root = self.folder / policy
                    self.assertEqual(self.init_migration(root, policy)['project'], str(root))
                    status = self.ap.stage_status(root)
                    self.assertEqual(status['next_stage'], 'access', status['findings'])
                    self.assertEqual(status['selection_policy'], policy)
                    self.assertEqual(status['completed_stages'], [])
                    self.assertFalse(status['external_mutations_authorized'])
                    path = root / journal_name
                    if policy == 'host-verified-v1':
                        self.assertFalse(path.exists())
                        continue
                    original = path.read_bytes()
                    journal, _ = self.ap.read_json(path)
                    self.assertEqual(journal['engagement'], str(root))
                    self.assertEqual([e['stage'] for e in journal['events']], ['selection_policy'])
                    self.assertEqual(status['tail_sha256'], journal['events'][0]['sha256'])
                    self.assertEqual(self.ap.stage_status(root)['tail_sha256'], status['tail_sha256'])
                    self.assertEqual(path.read_bytes(), original)
                    moved = self.folder / 'relocated project'
                    root.rename(moved)
                    self.assertEqual(self.ap.stage_status(moved)['next_stage'], 'repair_state')
                    self.assertEqual((moved / journal_name).read_bytes(), original)
            self.assertEqual(list(self.folder.glob('.oaa-init-*')), [])

    def test_failed_no_replace_publish_preserves_existing_destination_and_staging(self):
        root = self.folder / 'concurrent destination'
        journal_name = self.ap.routing_helper('stage_gates').JOURNAL
        def collision(stage, destination):
            destination.mkdir()
            (destination / 'keep').write_text('original')
            raise FileExistsError('occupied')
        with self.windows_init_route() as native:
            native.publish_directory.side_effect = collision
            with self.assertRaisesRegex(ValueError, 'Inspect private staging') as error:
                self.init_migration(root)
            stage, = self.folder.glob('.oaa-init-*')
            self.assertIn(str(stage), str(error.exception))
            self.assertTrue((stage / 'project.json').is_file())
            self.assertFalse((stage / journal_name).exists())
            self.assertEqual([p.name for p in root.iterdir()], ['keep'])
            self.assertEqual((root / 'keep').read_text(), 'original')

    def test_policy_record_failure_after_rename_preserves_recoverable_project(self):
        journal_name = self.ap.routing_helper('stage_gates').JOURNAL
        with self.windows_init_route():
            for committed in (False, True):
                with self.subTest(committed=committed):
                    root = self.folder / ('recorded' if committed else 'unrecorded')
                    record = self.ap.stage_record
                    def interrupt(path, request):
                        if committed:
                            record(path, request)
                        raise OSError('interrupted policy record')
                    with mock.patch.object(self.ap, 'stage_record', side_effect=interrupt):
                        with self.assertRaises(ValueError) as error:
                            self.init_migration(root)
                    self.assertIn(str(root), str(error.exception))
                    self.assertNotIn('.oaa-init-', str(error.exception))
                    self.assertIn('stage-status', str(error.exception))
                    self.assertTrue((root / 'evidence/selection-policy.json').is_file())
                    self.assertEqual(list(self.folder.glob('.oaa-init-*')), [])
                    status = self.ap.stage_status(root)
                    self.assertEqual(status['next_stage'], 'access')
                    if not committed:
                        self.assertFalse((root / journal_name).exists())
                        self.assertEqual(status['selection_policy'], 'host-verified-v1')
                        record(root, {'stage': 'selection_policy', 'selection_policy': 'conversation-evidence-v1',
                                      'expected_tail_sha256': status['tail_sha256'],
                                      'evidence': {'policy_decision': 'evidence/selection-policy.json'}})
                    journal, _ = self.ap.read_json(root / journal_name)
                    self.assertEqual([e['stage'] for e in journal['events']], ['selection_policy'])
                    self.assertEqual(self.ap.stage_status(root)['tail_sha256'], journal['events'][0]['sha256'])

    def test_windows_write_gate_stops_before_consulting_the_host_or_creating_files(self):
        gate = load('preview_write_gate', ROOT / 'skills/omni-app-engineer/scripts/native_write_gate.py')
        host = mock.Mock()
        with mock.patch.object(gate, 'os', wraps=os) as env:
            env.name = 'nt'
            with self.assertRaisesRegex(ValueError, 'await qualification'):
                gate.execute(self.folder, {}, host=host)
        self.assertEqual(host.mock_calls, [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_windows_evidence_paths_and_native_backend_boundary(self):
        native = self.ap.routing_helper('windows_files')
        self.assertEqual(native._parts('inputs/Observed values.json'), ['inputs', 'Observed values.json'])
        for unsafe in ('../data', 'x:y', 'NUL.txt', 'folder\\evidence', 'data. '):
            with self.subTest(path=unsafe), self.assertRaises(ValueError):
                native._parts(unsafe)
        with mock.patch.object(native, 'os', wraps=os) as env:
            env.name = 'posix'
            with self.assertRaisesRegex(ValueError, 'native_windows_api_unavailable'):
                native.WindowsAPI()


if __name__ == '__main__':
    unittest.main()
