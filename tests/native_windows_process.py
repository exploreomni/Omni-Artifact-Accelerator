"""Native Windows qualification with the current interpreter and synthetic local processes."""
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts'


def module(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


P = module('windows_process')
W = module('windows_files')


@unittest.skipUnless(os.name == 'nt', 'native Windows 11 required')
class ProcessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'Test with spaces Δ'
        W.mkdir_private(self.root)
        self.pin = hashlib.sha256(W.read_path(Path(sys.executable), 256*1024**2)).hexdigest()

    def launch(self, script, **kwargs):
        options = dict(env={}, cwd=self.root, expected_sha256=self.pin,
                       max_stdout=8192, max_stderr=4096, timeout=15)
        return P.run([sys.executable, '-I', '-S', '-B', '-c', script], **{**options, **kwargs})

    def test_bounded_input_output_and_environment(self):
        os.environ['OMNI_TEST_DO_NOT_PASS'] = 'private-marker'
        self.addCleanup(os.environ.pop, 'OMNI_TEST_DO_NOT_PASS')
        result = self.launch("import sys,os;assert 'OMNI_TEST_DO_NOT_PASS' not in os.environ;"
                             "sys.stdout.buffer.write(sys.stdin.buffer.read());sys.stderr.write('ok')",
                             input_bytes=b'input\x00with\nbytes')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0,b'input\x00with\nbytes',b'ok'))

    def test_wrong_image_pin_cannot_launch(self):
        with self.assertRaisesRegex(P.ProcessError, 'image_mismatch'):
            self.launch("open('unwanted','w')", expected_sha256='0'*64)
        self.assertFalse((self.root / 'unwanted').exists())

    def test_output_limit(self):
        with self.assertRaisesRegex(P.ProcessError, 'output_limit'):
            self.launch("import sys;sys.stderr.write('a'*1000000)")

    def test_timeout_kills_descendant(self):
        child = "import time;time.sleep(3);open('orphan','w')"
        parent = ("import sys, subprocess, time; "
                  "subprocess.Popen([sys.executable,'-I','-S','-B','-c'," + repr(child) + "]);"
                  "open('started','w').close();time.sleep(60)")
        with self.assertRaisesRegex(P.ProcessError, 'timeout'):
            self.launch(parent, timeout=2)
        self.assertTrue((self.root / 'started').exists())
        time.sleep(3.2)
        self.assertFalse((self.root / 'orphan').exists())


if __name__ == '__main__':
    unittest.main()
