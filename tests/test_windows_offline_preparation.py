"""Portable, synthetic App and Report preparation with no live capabilities."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app_experience_release as app
import test_report_native as report

# Canonical request bytes are independent of platform, staging path and journal IDs.
REQUEST_SHA256 = '5f9855517d2e3553a477e4b99364411f0712bf3fedd0267af22b2a915a998cc4'


class OfflinePreparation(unittest.TestCase):
    def setUp(self):
        read = type(os.environ).__getitem__

        def guarded(env, key):
            if key.upper() in ('OMNI_API_TOKEN', 'OMNI_API_KEY', 'OAA_TEST_TOKEN'):
                self.fail('credential access during offline preparation')
            return read(env, key)

        def offline(argv, *args, **kwargs):
            if argv[0] == 'git' and argv[-2:] == ['rev-parse', '--show-toplevel']:
                raise FileNotFoundError('simulate a local source copy without git')
            self.fail('unexpected external process')

        for guard in (patch.object(type(os.environ), '__getitem__', guarded),
                      patch('socket.socket.connect', side_effect=AssertionError('network access')),
                      patch('subprocess.Popen', side_effect=offline)):
            guard.start()
            self.addCleanup(guard.stop)

    def test_reopen_new_and_preserved_app_with_identical_request_bytes(self):
        api, P = app.A, app.P
        inputs = {'html': 'deliverables/app.html', 'spec': 'contracts/create.json'}
        for mode in ('net-new', 'migration'):
            with self.subTest(mode=mode):
                fixture = app.ReleaseExperience()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                build = fixture.new_app if mode == 'net-new' else fixture.preserved_app
                flow, prepared = build(freeze=True)
                root, metadata = P.load_project(fixture.root)
                self.assertEqual(metadata['mode'], mode)
                frozen = P.read_json(root / 'evidence/candidate-history/release/candidate.json')[0]
                self.assertEqual(frozen['native_create_preflight']['request_sha256'], prepared['request_sha256'])
                request, output = root / 'contracts/prepare.json', root / 'deliverables/request.json'
                P.write_json(request, inputs)
                cli = ['native_authoring.py', 'app-create-prepare', '--project', str(root),
                       '--input', str(request), '--output', str(output)]
                # Only the original fixture host can verify this strict stage journal.
                with P.trusted_stage_provider(flow.host), patch.object(api, 'project_helper', return_value=P), \
                        patch.object(sys, 'argv', cli), redirect_stdout(io.StringIO()):
                    self.assertEqual(api.main(), 0)
                    saved = api.read(output)
                    self.assertEqual(saved['request'], prepared['request'])
                    self.assertFalse(saved['publication_authorized'])
                    self.assertEqual(api.digest(saved['request']['body']), REQUEST_SHA256)
                    with self.assertRaises(ValueError):
                        api.main()
                    self.assertEqual(api.read(output), saved)
                    (root / inputs['html']).write_bytes(b'<main>Changed after review</main>')
                    with self.assertRaises(ValueError):
                        api.prepare_create(project=root, artifact=inputs['html'], spec_artifact=inputs['spec'])

    def test_input_bounds_and_report_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / 'report'
            report.setup(root)
            N = report.N
            candidate = 'deliverables/candidate.json'
            record = N.check_candidate(root, candidate)
            self.assertFalse(record['external_mutations_authorized'])
            self.assertFalse(record['native_authoring_qualified'])
            original = N.raw_file(root, candidate)
            with self.assertRaises((ValueError, OSError)):
                N.write(root, candidate, {'replace': True})
            rooted = (root.parent / 'rooted.json').as_posix().removeprefix(root.drive)
            with self.assertRaises(ValueError):
                N.write(root, rooted, {})
            self.assertFalse((root.parent / 'rooted.json').exists())
            self.assertEqual(N.raw_file(root, candidate), original)
            with self.assertRaises(ValueError):
                N.raw_file(root, '../outside.json')
            path = root / 'inputs/query.json'
            path.write_bytes(b'{}')
            with self.assertRaises(ValueError):
                N.check_candidate(root, candidate)
            for size in (0, N.P.MAX_BYTES + 1):
                with path.open('wb') as stream:
                    stream.truncate(size)
                with self.assertRaises(ValueError):
                    N.raw_file(root, 'inputs/query.json')
                with self.assertRaises(ValueError):
                    app.A.read_bytes(path, app.A.MAX_HTML)


if __name__ == '__main__':
    unittest.main()
