"""Offline paired interview and private profile round trip. No live host or credentials."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


OAA = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts'


class ConnectionJourney(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / 'Local User'
        self.home.mkdir(mode=0o700)
        self.env = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'WINDIR', 'PATH', 'LANG')}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), LOCALAPPDATA=str(self.home))

    def invoke(self, script, *args, stdin=b'', status=0):
        reply = subprocess.run([sys.executable, '-I', '-S', '-B', str(script), *map(str, args)],
                               input=stdin, capture_output=True, env=self.env, timeout=90)
        self.assertNotIn(b'synthetic-fixture-value', reply.stdout + reply.stderr)
        self.assertEqual(reply.returncode, status)
        return json.loads(reply.stdout)

    def test_profile_ready_across_checkouts_without_verifying_remote_access(self):
        parent = self.home
        if sys.platform == 'darwin':
            parent = self.home / 'Library/Application Support'
            parent.mkdir(parents=True, mode=0o700)
        for left, right, provider in ((OAA, self.dma, 'sigma'), (self.dma, OAA, 'omni')):
            args = ['--provider', provider, '--profile', 'shop', '--origin', 'https://shop.example.invalid']
            path = parent / '.omni-accelerator-credentials' / (provider + '-shop.env')
            plan = self.invoke(left / 'api_setup.py', 'plan', *args)
            self.assertFalse(path.exists())
            self.invoke(left / 'api_setup.py', 'prepare', *args)
            self.invoke(right / 'api_setup.py', 'check', *args, status=2)
            template = path.read_text(encoding='utf-8')
            for key in plan['fields']:
                template = template.replace(key + '=', key + '=synthetic-fixture-value')
            data = template.replace('\n', '\r\n').encode('utf-8-sig')
            path.write_bytes(data)
            status = self.invoke(right / 'api_setup.py', 'check', *args)
            self.assertTrue(status['credentials_checked'])
            self.assertFalse(status['access_verified'] or status['query_authorized'] or status['write_authorized'])
            self.invoke(right / 'api_setup.py', 'prepare', *args)
            self.assertEqual(path.read_bytes(), data)

    def test_only_add_source_sql_on_explicit_request(self):
        observations = {
            'source': {'accounts': [dict(id='s1', platform='sigma', label='Retail analyst',
                                        route='mcp', operations=['source-read'])], 'api_available': ['source-sql']},
            'omni': {'accounts': [dict(id='o1', platform='omni', label='Shop demo',
                                      route='mcp', operations=['omni-read'])]}}
        for entry, expected in [(OAA, 'confirm_read'), (self.dma, 'verify_identity'),
                                (OAA, 'offer_api'), (self.dma, 'prepare_api')]:
            peer = self.dma if entry == OAA else OAA
            args = ['--host', 'codex', '--companion-root', peer.parents[1], '--work-parent', self.home,
                    '--intent', 'migration', '--source', 'Sigma', '--connections-stdin', '--need', 'source-sql']
            if expected == 'prepare_api':
                args.extend(['--operation-route', 'source-sql=api'])
            result = self.invoke(entry / 'accelerator_start.py', *args, stdin=json.dumps(observations).encode())
            interview = result['interview']
            self.assertEqual(interview['step'], expected)
            self.assertFalse(result['authorizes_write'] or interview['authorizes_read'])
            for side in ('source', 'omni'):
                key = side + '-read'
                account = interview['operations'][key]
                self.assertEqual(account['route'], 'mcp')
                if expected == 'confirm_read':
                    observations[side]['consent'] = {key: account['consent_key']}
                if expected == 'verify_identity':
                    observations[side]['accounts'][0]['identity'] = 'verified'
        self.assertFalse(list(self.home.iterdir()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', required=True, type=Path)
    ConnectionJourney.dma = parser.parse_args().dma_checkout.resolve() / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]])
