"""Offline paired interview and private profile round trip. No live host or credentials."""
import argparse
import importlib.util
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
        self.local = self.home
        if os.name == 'nt':
            # Keep the project and the synthetic app-data root separate.
            self.local = self.home.parent / 'local'
            self.local.mkdir()
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), LOCALAPPDATA=str(self.local))

    def invoke(self, script, *args, stdin=b'', status=0):
        reply = subprocess.run([sys.executable, '-I', '-S', '-B', str(script), *map(str, args)],
                               input=stdin, capture_output=True, env=self.env, timeout=90)
        self.assertNotIn(b'synthetic-fixture-value', reply.stdout + reply.stderr)
        self.assertEqual(reply.returncode, status)
        return json.loads(reply.stdout)

    def test_profile_ready_across_checkouts_without_verifying_remote_access(self):
        parent = self.local
        if sys.platform == 'darwin':
            parent = self.home / 'Library/Application Support'
            parent.mkdir(parents=True, mode=0o700)
        for left, right, provider in ((OAA, self.dma, 'sigma'), (self.dma, OAA, 'omni')):
            args = ['--environment', 'local', '--provider', provider, '--profile', 'shop', '--origin', 'https://shop.example.invalid']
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

    def test_editor_only_chat_handoff_from_both_entries(self):
        from unittest.mock import patch

        def load(path):
            spec = importlib.util.spec_from_file_location('chat_fixture', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        # Avoid invoking any actual GUI even on Windows CI. Still exercise
        # account selection, real private storage, parsing and the handoff.
        entries = [load(root / 'accelerator_start.py') for root in (OAA, self.dma)]
        scripts = [OAA, self.dma]
        if sys.platform == 'darwin':
            (self.home / 'Library/Application Support').mkdir(parents=True, mode=0o700)
        inventory = dict(selection='later',source={'accounts':[], 'api_available':['source-read']},
                         omni={'accounts':[], 'api_available':['omni-read']})
        routes = {}
        origins = {}
        def ask(index):
            return entries[index].start('migration', host='cursor', source='sigma',
                companion_root=scripts[1-index].parents[1], work_parent=self.home, connections=inventory,
                operation_route=routes, environment='local')

        def on_import(spec):
            module = factory(spec)
            if spec.name == '_entry_api':
                execute = spec.loader.exec_module
                def init(value):
                    execute(value)
                    if os.name == 'nt':
                        value._visible_windows_station = lambda: True
                    elif sys.platform != 'darwin':
                        value._editor = lambda path: ['editor', str(path)]
                spec.loader.exec_module = init
            return module

        factory = importlib.util.module_from_spec
        with patch.dict(os.environ,self.env,clear=True), patch('builtins.input',side_effect=AssertionError), \
                patch.object(importlib.util,'module_from_spec',side_effect=on_import), \
                patch.object(subprocess,'Popen') as launch:
            launch.return_value.wait.return_value = 0
            for index, (side, fields) in enumerate([
                    ('source',['SIGMA_CLIENT_ID','SIGMA_CLIENT_SECRET']), ('omni',['OMNI_API_TOKEN'])]):
                op = side + '-read'
                self.assertEqual(ask(index)['interview']['step'], 'offer_api')
                routes[op] = 'api'
                current = ask(index)
                self.assertEqual(current['interview']['step'], 'prepare_api')
                origins[op] = 'https://' + side + '.example.invalid'
                opts = dict(account='demo-' + side, profile='shop', origin=origins[op],environment='local')
                step = entries[index].private_profile_step
                if side == 'omni':
                    before = launch.call_count
                    guide = step(current, inventory, 'fields', credential_names=['OMNI_API_KEY'])
                    hints = guide['field_guide']['name_hints']
                    self.assertEqual(list(hints), ['OMNI_API_KEY'])
                    self.assertEqual(list(hints.values()), fields)
                    self.assertEqual(before, launch.call_count)
                opened = step(current, inventory, 'open', **opts)
                self.assertEqual(opened['status'], 'template_created')
                self.assertFalse(launch.call_args.kwargs['shell'])
                command = launch.call_args.args[0]
                if os.name == 'nt':
                    self.assertEqual(Path(command[0]).name.lower(), 'notepad.exe')
                elif sys.platform == 'darwin':
                    self.assertEqual(command[:-1], ['/usr/bin/open', '-a', '/System/Applications/TextEdit.app'])
                path = Path(command[-1])
                self.assertEqual(path.suffix, '.env')
                before = launch.call_count
                original = path.read_bytes()
                for action in ('not_visible', 'different_file'):
                    held = step(current, inventory, action, **opts)
                    self.assertFalse(held['credentials_checked'] or held['access_verified'])
                    self.assertFalse(inventory[side]['accounts'])
                    self.assertEqual(launch.call_count, before)
                    self.assertEqual(path.read_bytes(), original)
                blank = step(current, inventory, 'saved', **opts)
                self.assertFalse(blank['credentials_checked'])
                self.assertFalse(inventory[side]['accounts'])
                text = path.read_bytes()
                for name in fields:
                    key = name.encode() + b'='
                    text = text.replace(key, key + b'synthetic-fixture-value')
                path.write_bytes(text)
                saved = step(current, inventory, 'saved', **opts)
                self.assertTrue(saved['credentials_checked'])
                self.assertFalse(saved['access_verified'])
                # Another accelerator can continue with the same inventory and
                # the ordinary auto route. No environment variables are set.
                routes.clear()
                before = ask(1-index)
                with self.assertRaises(ValueError):
                    entries[index].profile_arguments(before,{op:origins[op]})
                row = before['interview']['operations'][op]
                self.assertEqual(row['status'],'confirm_read')
                inventory[side]['consent'] = {op:row['consent_key']}
                self.assertEqual(ask(index)['interview']['operations'][op]['status'],'verify_identity')
                inventory[side]['accounts'][0]['identity'] = 'verified'
                self.assertNotIn('synthetic-fixture-value', json.dumps([saved,inventory,before]))
            self.assertEqual(launch.call_count, 2)
            for index, entry in enumerate(entries):
                result = ask(index)
                self.assertEqual(result['interview']['step'], 'scope')
                args = entry.profile_arguments(result,origins)
                self.assertEqual(args,['--source-api-profile','sigma=shop','--omni-api-profile','shop'])
                self.assertNotIn('example.invalid',json.dumps(entry.diagnostic(result)))
                with self.assertRaises(ValueError):
                    entry.profile_arguments(result,{'omni-read':origins['source-read']})
                self.assertNotIn('synthetic-fixture-value',json.dumps(result))
                self.assertFalse(result['authorizes_write'])

    def test_only_add_source_sql_on_explicit_request(self):
        observations = {
            'selection': 'batch',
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

    def test_sigma_report_assessment_and_scoped_model_return(self):
        spec = importlib.util.spec_from_file_location('fixture', Path(__file__).with_name('migration_route_fixture.py'))
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        index, source, target = fixture.capture(self.home)
        project = self.home / 'local review'
        analyst = OAA / 'analyst_project.py'
        report = dict(scope_sha256='b'*64, requested_at='2025-01-01T12:00:00Z',
                      custom_sql=True, hidden_dependencies=True, input_tables='read_only',
                      input_source='governed', preference='dashboard',
                      checks={k:'export' for k in ['source-read','omni-read','source-definition','source-lineage']})
        for entry, expected in [(self.dma, 'request_evidence'), (OAA, 'assess_destination')]:
            peer = self.dma if entry == OAA else OAA
            guide = self.invoke(entry / 'accelerator_start.py', '--host','codex','--companion-root',peer.parents[1],
                                '--work-parent',self.home,'--intent','migration','--source','Sigma',
                                '--connections-stdin','--route','offline', stdin=json.dumps({'report': report}).encode())
            self.assertEqual(guide['interview']['step'], expected)
            self.assertFalse(guide['authorizes_write'])
            self.assertFalse(guide['interview']['progress']['result_checked'])
            if 'resume' in report:
                self.assertEqual(guide['interview']['resume']['first_blocked_at'], report['resume']['first_blocked_at'])
            report['resume'] = guide['interview']['resume']
            report['checks']['source-sql'] = 'export'
            report.pop('preference', None)
        self.assertEqual(report['resume']['preference'], 'dashboard')
        args = ['--assessment', index, '--migration-treatment', 'preserve']
        self.assertEqual(self.invoke(analyst, 'migration-assess', *args)['recommendation'], 'workbook')
        source.update(tabs=2, placements=2, visible_tiles=2)
        source['behavior'].update(hidden_dependencies=True, input_tables='read_only', unresolved_sql=False)
        fixture.save(self.home, source, target)
        review = self.invoke(analyst, 'migration-assess', *args)
        self.assertEqual((review['recommendation'],review['model_fit']), ('dashboard','verified'))
        self.assertFalse(project.exists() or review['authorizes_write'])
        target['semantics']['joins'] = ['customer_id']
        fixture.save(self.home, source, target)
        self.invoke(analyst, 'init', '--mode','migration','--surface','dashboard','--name','Sales',
                    '--output',project,*args)
        route = self.invoke(analyst, 'migration-gap', '--project',project)
        self.assertEqual(route['gap_ids'], ['joins'])
        self.assertEqual(route['pilot_review'], 'sigma-tabs-v1')
        self.assertEqual(self.invoke(analyst, 'plan', '--project', project)['tracker']['status'], 'pilot_only')
        offer = self.invoke(analyst, 'plan', '--project', project, '--plan-batch')['tracker']
        self.assertTrue(offer['offer_batch'])
        self.assertFalse(offer['authorizes_read'] or offer['starts_work'])
        path = self.home / 'review.json'
        path.write_text(json.dumps(route), encoding='utf-8')
        response = self.invoke(self.dma / 'guided_workflow.py', 'assess-migration', '--document',path)
        self.assertEqual((response['status'],response['destination']), ('model_changes_restricted','dashboard'))
        self.assertFalse(response['model_intake'] or response['authorizes_target_write'])
        self.assertEqual(response['decision_sha256'], route['decision_sha256'])
        self.assertEqual(response['pilot_review'], route['pilot_review'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dma-checkout', required=True, type=Path)
    ConnectionJourney.dma = parser.parse_args().dma_checkout.resolve() / 'skills/data-model-accelerator/scripts'
    unittest.main(argv=[sys.argv[0]])
