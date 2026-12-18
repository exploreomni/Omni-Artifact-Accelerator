"""Synthetic contract checks. Nothing in this file is native desktop evidence."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('matrix', HERE / 'desktop_matrix.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
F = M.R.module('fixtures', HERE / 'test_parity_runner.py')


class DesktopMatrix(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.mac, self.win = [dict(F.example(native), python=M.sys.version.split()[0]) for native in (False, True)]
        self.sheets = []
        for report in (self.mac, self.win):
            system = report['platform']
            with patch.object(M.sys, 'platform', system), patch.object(
                    M, 'native_version', return_value='10.0.22000' if system == 'win32' else '15.3'):
                sheet = M.worksheet(report)
            self.sheets.append(sheet)
            for row in sheet['sessions']:
                host, entry = row['host'], row['entry']
                review = M.R.digest([system, host, entry])
                event = dict(M.event_template(), host=host, entry=entry, platform=system,
                             origin='native_desktop', baseline_sha256=sheet['baseline_sha256'],
                             editor='Notepad' if system == 'win32' else 'TextEdit', host_version='2.0.1',
                             loaded_skills=report['skill_digests'], steps=8, retries=1, host_permission_prompts=2,
                             local_preparations=1, review_prompts=1, review_sha256=review,
                             resumed_review_sha256=review, fixture_sha256='1'*64, converter_sha256='2'*64,
                             accepted_proposal_sha256='3'*64, prepared_proposal_sha256='3'*64,
                             package_sha256='4'*64, **dict.fromkeys(M.ZERO, 0))
                row['observations'] = dict.fromkeys(M.CHECKS, True)
                row['evidence_sha256'] = self.pin(event)

    def pin(self, event):
        raw = json.dumps(event).encode()
        pin = hashlib.sha256(raw).hexdigest()
        (self.root / (pin + '.json')).write_bytes(raw)
        return pin

    def run_matrix(self):
        left, right = self.root/'mac.json', self.root/'windows.json'
        for path, sheet in zip((left, right), self.sheets):
            path.write_text(json.dumps(sheet))
        return M.compare(self.mac, self.win, left, right)

    def test_both_native_starts_for_each_assistant_never_grant_approval(self):
        self.assertEqual(set(M.ENTRIES), {(h, e) for h in ('claude_code', 'codex', 'cursor')
                                         for e in ('oaa', 'dma')})
        result = self.run_matrix()
        self.assertEqual((result['status'], result['sessions']), ('OBSERVATIONS_MATCH', 12))
        self.assertFalse(result['independently_verified'] or result['approval_granted'] or result['production_verified'])

    def test_worksheet_is_blank_and_cannot_turn_rehearsals_into_observations(self):
        with patch.object(M.sys, 'platform', 'darwin'), patch.object(M, 'native_version', return_value='15.3'):
            sheet = M.worksheet(self.mac)
            self.assertTrue(all(row['evidence_sha256'] is None and
                                all(v is None for v in row['observations'].values()) for row in sheet['sessions']))
            with self.assertRaises(ValueError):
                M.worksheet(self.win)
        with patch.object(M.sys, 'platform', 'win32'), patch.object(M, 'native_version', return_value='10.0.22000'):
            with self.assertRaises(ValueError):
                M.worksheet(dict(self.win, status='REHEARSAL'))
        self.sheets[0] = self.mac
        with self.assertRaises(ValueError):
            self.run_matrix()

    def test_each_entry_and_every_observation_are_required(self):
        rows = self.sheets[1]['sessions']
        last = rows.pop()
        with self.assertRaises(ValueError):
            self.run_matrix()
        rows.append(rows[0])
        with self.assertRaises(ValueError):
            self.run_matrix()
        rows[-1] = last
        for name in M.CHECKS:
            with self.subTest(name=name), self.assertRaisesRegex(M.ObservationHold, 'win32 cursor dma needs ' + name):
                last['observations'][name] = 1  # Not an observed boolean.
                self.run_matrix()
            last['observations'][name] = True

    def test_rejects_wrong_scope_receipt_replay_and_unsafe_interactions(self):
        row = self.sheets[1]['sessions'][0]
        event = M.R.proof(self.root, row['evidence_sha256'], set())
        reused = M.R.proof(self.root, self.sheets[0]['sessions'][0]['evidence_sha256'], set())['review_sha256']
        for change in [dict(steps=9), dict(retries=2), dict(review_prompts=2), dict(local_preparations=0),
                       dict(loaded_skills={}), dict(origin='rehearsal'), dict(host_version='1.1'),
                       dict(entry='dma'), dict(editor='TextEdit'), dict(resumed_review_sha256='f'*64),
                       dict(review_sha256=reused, resumed_review_sha256=reused),
                       dict(prepared_proposal_sha256='e'*64), dict(converter_sha256='c'*64),
                       dict(fixture_sha256='9'*64), dict(host_permission_prompts=False),
                       *(dict.fromkeys([k], 1) for k in M.ZERO)]:
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                row['evidence_sha256'] = self.pin(dict(event, **change))
                self.run_matrix()

    def test_requires_the_exact_offline_pair_and_runtime(self):
        for key, value in [('stage', 'partial'), ('status', 'REHEARSAL'), ('python', '3.8.4'),
                           ('suites', {}), ('elapsed_ms', 1234)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                with patch.dict(self.win, {key: value}):
                    self.run_matrix()

    def test_modified_or_missing_evidence_cannot_be_substituted(self):
        row = self.sheets[0]['sessions'][0]
        (self.root / (row['evidence_sha256'] + '.json')).write_bytes(b'{}')
        with self.assertRaisesRegex(M.ObservationHold, 'darwin claude_code oaa needs a matching host record'):
            self.run_matrix()
        row['evidence_sha256'] = '../other'
        with self.assertRaises(ValueError):
            self.run_matrix()

    def test_cli_holds_without_echoing_sensitive_input(self):
        path = self.root/'input.json'
        path.write_text('{"duplicate":"private-value","duplicate":2}')
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(HERE/'desktop_matrix.py'),
                                 '--worksheet', str(path)], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'HOLD', result.stderr)
        self.assertNotIn(b'private-value', result.stdout + result.stderr)
        self.assertNotIn(str(path).encode(), result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
