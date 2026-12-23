"""Exercise evidence handling and portable Windows integration without approving runtime work."""
import ctypes
import hashlib
import contextlib
import io
import zipfile
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'skills/omni-artifact-accelerator/scripts'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


R = load(HERE / 'accelerator_release.py')
F = load(HERE / 'test_parity_runner.py')
A = load(SCRIPTS / 'accelerator_start.py')
P = load(SCRIPTS / 'windows_process.py')
D = load(SCRIPTS / 'dashboard_render.py')
S = R.FILES
DESKTOP = load(HERE / 'test_desktop_matrix.py')
TIMES = load(HERE / 'test_dashboard_timings.py')


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.mac = dict(F.example(False), dashboard_timings=TIMES.example(False))
        self.windows = [dict(F.example(True), powershell=ps, checkout_units=dict(oaa=size, dma=size))
                        for ps, size in (('5.1', 105), ('7.4', 125))]
        self.windows[1]['dashboard_timings'] = TIMES.example(True)
        self.pair = R.pair(self.mac, self.windows[0])
        self.bound = R.digest(self.pair)

    def pin(self, doc):
        raw = json.dumps(doc, sort_keys=True).encode()
        name = hashlib.sha256(raw).hexdigest()
        (self.root / (name + '.json')).write_bytes(raw)
        return name

    def sessions(self):
        result = R.template(self.pair)
        sheets = DESKTOP.paired_sheets(self.mac, self.windows[1], self.pin)
        result['desktop'] = dict(mac=self.pin(sheets[0]), windows=self.pin(sheets[1]))
        result['signed_model_smoke'] = self.pin(dict(operation='native_windows_model_smoke',status='PASS',
            pair_sha256=self.bound, transport='simulation',platform='win32'))
        for case in result['sessions']:
            for key in case['observations']:
                case['observations'][key] = R.digest(key)
            for side in ('mac','windows'):
                live = case['case'] in R.LIVE
                case[side] = self.pin(dict(schema='omni-observation.v1',pair_sha256=self.bound,
                    platform='darwin' if side=='mac' else 'win32',host=case['host'],case=case['case'],
                    mode=case['mode'],status='PASS',skips=[],loaded_skills=self.mac['skill_digests'],
                    python=self.mac['python'],host_version='2.0.1',os_version='11.0',windows_build=22000,powershell='7.4',
                    observations=[],outcomes=case['observations'],observed_live=live,independent_readback=live,
                    approval_sha256='1'*64,tenant_requests=int(live),steps=3,repeat_confirmations=0,retries=0,
                    first_result_ms=1,elapsed_ms=2,fixture_sha256='2'*64,permissions_sha256='3'*64,
                    decisions_sha256='4'*64,model_sha256='5'*64))
        return result

    def test_review_cannot_authorize_a_release(self):
        result = R.review(self.mac,self.windows,self.sessions(),self.root)
        self.assertEqual((result['sessions'], result['desktop_sessions']), (27, 12))
        self.assertFalse(result['approval_granted'] or result['production_verified'])

    def test_review_requires_both_depths_real_measurements_and_bound_desktop_evidence(self):
        sessions = self.sessions()
        with patch.dict(self.windows[0]['checkout_units'], dma=125), self.assertRaisesRegex(ValueError, 'boundary'):
            R.review(self.mac, self.windows, sessions, self.root)
        with patch.dict(self.windows[1], dashboard_timings={}), self.assertRaisesRegex(ValueError, 'measurement'):
            R.review(self.mac, self.windows, sessions, self.root)
        with patch.dict(self.windows[1], seconds=1), self.assertRaisesRegex(ValueError, 'baseline'):
            R.review(self.mac, self.windows, sessions, self.root)
        with patch.dict(sessions['desktop'], mac=None), self.assertRaisesRegex(ValueError, 'evidence'):
            R.review(self.mac, self.windows, sessions, self.root)
        sheet = R.proof(self.root, sessions['desktop']['windows'], set())
        sheet['sessions'][0]['observations']['no_automatic_replay'] = False
        sessions['desktop']['windows'] = self.pin(sheet)
        with self.assertRaisesRegex(ValueError, 'no_automatic_replay'):
            R.review(self.mac, self.windows, sessions, self.root)

    def test_missing_case_or_edited_observation(self):
        sessions = self.sessions()
        row = sessions['sessions'].pop()
        with self.assertRaises(ValueError):
            R.review(self.mac,self.windows,sessions,self.root)
        sessions['sessions'].append(row)
        (self.root / (row['mac']+'.json')).write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'changed evidence'):
            R.review(self.mac,self.windows,sessions,self.root)

    def test_held_on_substitution_or_extra_steps(self):
        sessions = self.sessions()
        row = next(s for s in sessions['sessions'] if s['case']=='M5')
        base = R.load(self.root / (row['windows']+'.json'))
        for values in (dict(steps=4),dict(tenant_requests=0),dict(observed_live=False),dict(loaded_skills={}),
                       dict(outcomes=dict(base['outcomes'], native_map='0'*64)),dict(skips=['omitted'])):
            row['windows'] = self.pin(dict(base, **values))
            with self.assertRaises(ValueError):
                R.review(self.mac,self.windows,sessions,self.root)

    def test_windows_evidence_is_mandatory(self):
        with self.assertRaises(ValueError):
            R.review(self.mac,self.windows[:1],R.template(self.pair),self.root)
        self.windows[1]['stage']='partial'
        with self.assertRaises(ValueError):
            R.pair(self.mac,self.windows[1])

    def test_manifest_matches_content_and_detects_changed_checkout(self):
        path = self.root/'selection.json'
        path.write_bytes(json.dumps(self.pair).encode())
        setup = {name: dict(pkg, status='ready') for name,pkg in self.pair['packages'].items()}
        self.assertEqual(S.check_manifest(setup,path)['status'],'match')
        setup['dma']['identity_sha256'] = '1'*64
        self.assertEqual(S.check_manifest(setup,path)['mismatch'],['dma'])
        path.write_bytes(b'{"schema":1,"schema":2}')
        with self.assertRaises(ValueError):
            S.check_manifest(setup,path)

    def test_rollback_pins_resume_and_support_export_omits_paths(self):
        setup = S.inspect_setup(SCRIPTS.parents[1],host='codex')
        setup['release'] = dict(status='match',mismatch=[])
        setup['pair']='compatible_entry'
        with patch.object(A,'_setup',return_value=(setup, None)) as select:
            result = A.start('resume',project_manifest='project-original',release_manifest='rollback')
            self.assertEqual(result['next_action'],'resume_existing')
            self.assertEqual(select.call_args.kwargs['manifest'],'project-original')
            A.start('migration',release_manifest='rollback')
            self.assertEqual(select.call_args.kwargs['manifest'],'rollback')
            with self.assertRaises(A.SetupSelectionError):
                A.start('resume',release_manifest='rollback')
            setup['release']['status']='drift'
            self.assertEqual(A.start('migration',release_manifest='new')['next_action'],'recover')
        self.assertNotIn('skills/',json.dumps(A.diagnostic(result)))
        self.assertNotIn(str(SCRIPTS.parents[1]),json.dumps(A.diagnostic(result)))

    def test_runner_observation_never_grants_operations(self):
        setup = {'host':'cursor','oaa':{'root':None},'dma':{'root':None}}
        with patch.object(S,'_windows'), patch.object(S,'_work_parent',return_value='safe'):
            for key in S.WINDOWS_RUNNER:
                route = 'auto'
                absent = S.check_task(setup,None,[key],['mcp:'+key],route)
                self.assertEqual(absent['first_hold']['step'],key)
                ready = S.check_task(setup,None,[key],['runner:'+key],route)
                self.assertFalse(ready['first_hold'] or ready['verified_access'] or ready['authorizes_write'])
                self.assertTrue(S.check_task(setup,None,[key],['runner:'+key],'offline')['first_hold'])
            self.assertTrue(S.check_task(setup,None,['query'],['runner:query'],'mcp')['first_hold'])

    def test_process_limits_and_x64_layout(self):
        self.assertEqual([ctypes.sizeof(t) for t in (P._Startup,P._Limits,P._Info)], [112,144,24])
        for env in [{'pythonpath':'unsafe'}, {'ComSpec':'shell'}, {'x':'a','X':'b'}, {'NAME':'a\0b'}]:
            with self.assertRaises(P.ProcessError):
                P._validate(['tool'],env,10,12,12,'0'*64,None)
        for seconds in (0,-1,float('nan'),float('inf')):
            with self.assertRaises(P.ProcessError):
                P._validate(['tool'],{},seconds,12,12,'0'*64,None)

    def test_staged_cli_is_inert_and_bound_to_the_offer(self):
        setup = load(SCRIPTS/'omni_cli_setup.py')
        image = b'MZ'+bytes(58)+b'\x40\0\0\0PE\0\0\x64\x86'
        archive = io.BytesIO()
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('omni.exe',image)
        plan = dict(archive='omni_windows_amd64.zip',member='omni.exe',destination='reviewed',
                    archive_sha256=hashlib.sha256(archive.getvalue()).hexdigest())
        plan['plan_sha256'] = hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
        files = Mock()
        files.pinned_directory.return_value = contextlib.nullcontext()
        files.read_path.side_effect = [archive.getvalue(),image]
        with patch.object(setup,'os',name='os') as runtime, patch.object(setup,'sys') as system, \
                patch.object(setup,'_windows_files',return_value=files):
            runtime.name = 'nt'
            system.platform = 'win32'
            with self.assertRaisesRegex(ValueError,'plan changed'):
                setup.stage_archive(dict(plan,destination='other'),plan['plan_sha256'],None,self.root)
            result = setup.stage_archive(plan,plan['plan_sha256'],None,self.root)
            self.assertEqual(result['binary_sha256'],hashlib.sha256(image).hexdigest())
            files.private_write.assert_called_once_with(self.root/'omni.payload',image)
            files.check_private_project.assert_called_once_with(self.root)

    def test_mcp_capture_uses_only_the_isolated_interpreter(self):
        bridge = load(SCRIPTS/'visual_mcp.py')
        command = object.__new__(bridge.SigmaCommand)
        command.executable, command.script = 'reviewed.exe', SCRIPTS/'looker_capture.py'
        command.root, command.image_pin = self.root, '4'*64
        args = [command.executable,str(command.script),'capture','--request','retained']
        kw = dict(input=b'synthetic',capture_output=True,timeout=4,env={'PATH':'ignore','TOKEN':'ignore'})
        transport = Mock()
        with patch.object(bridge,'importlib') as dev:
            dev.util.module_from_spec.return_value = transport
            with self.assertRaises(ValueError):
                command._windows_capture(args,shell=True,**kw)
            with self.assertRaises(ValueError):
                command._windows_capture(args[:2]+['update'],shell=False,**kw)
            command._windows_capture(args,shell=False,**kw)
        transport.run.assert_called_once_with([args[0],'-I','-S','-B','-X','utf8',*args[1:]],cwd=self.root,
            timeout=4,expected_sha256='4'*64,env={},input_bytes=b'synthetic',
            max_stdout=bridge.MAX_MESSAGE,max_stderr=65536)

    def test_calendar_and_daylight_transitions(self):
        f = dict(field_types={'x':'TIMESTAMP'},probe={'axis_field':'x'},timestamp_zone='America/Chicago')
        self.assertIsNone(D.CUSTOM.runtime_gap(f))
        for utc, local in [('2026-03-08T07:59:59Z','2026-03-08 01:59:59 CST'),
                           ('2026-03-08T08:00:00Z','2026-03-08 03:00:00 CDT'),
                           ('2026-11-01T06:30:00Z','2026-11-01 01:30:00 CDT'),
                           ('2026-11-01T07:30:00Z','2026-11-01 01:30:00 CST')]:
            self.assertEqual(D.CUSTOM._axis_label(utc,f),local)
        with patch.object(D.CUSTOM,'_central',return_value=None):
            self.assertEqual(D.CUSTOM.runtime_gap(f),'timestamp_zone_unavailable')
            f['field_types']['x']='DATE'
            self.assertIsNone(D.CUSTOM.runtime_gap(f))
            self.assertEqual(D.CUSTOM._axis_label('2026-03-08',f),'3/8/2026')

    def test_unavailable_renderer_or_timezone_never_runs(self):
        with patch.object(D,'custom_chart_requests',return_value={'jobs':[{}]}):
            self.assertEqual(D.collect_custom_chart(None,None,None,None)['status'],'held')
        observer = Mock()
        with patch.object(D,'custom_chart_requests',return_value=dict(jobs=[],status='held',reason='zone')):
            self.assertEqual(D.collect_custom_chart(None,None,None,observer)['status'],'held')
        observer.render_chart.assert_not_called()


if __name__ == '__main__':
    unittest.main()
