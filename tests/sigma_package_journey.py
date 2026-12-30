"""Optional synthetic OAA/DMA/Sigma package journey. No discovery, install, or publishing.

A maintainer must separately approve the converter checkout and its complete
interpreter environment. Use an isolated home and an OS network sandbox.
From OAA run approved Python -I -S -B tests/sigma_package_journey.py with
--dma-checkout, --converter-checkout and --approved-converter-python (absolute paths).
The worker uses the converter's POSIX runtime. No desktop or release evidence.
"""
import argparse
from contextlib import contextmanager, suppress
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'skills/omni-artifact-accelerator/scripts'
WORKER = HERE / 'sigma_package_fixture.py'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Proxy:
    requirements = 'contracts/visual.json'
    target_context = 'inputs/target.json'
    prompts = 0

    def __init__(self, process, methods):
        self.process, self.methods = process, methods

    def send(self, method, *args):
        if method == 'present_sigma_review':
            self.prompts += 1
        self.process.stdin.write(json.dumps([method, args]).encode() + b'\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline(8 * 1024**2))

    def __getattr__(self, name):
        if name not in self.methods:
            raise AttributeError(name)
        return lambda *args: self.send(name, *args)


@contextmanager
def worker(args, work, methods, route, scenario):
    command = [args.approved_converter_python, '-I', '-B', WORKER, args.converter_checkout, route, scenario]
    env = dict(HOME=str(work), TMPDIR=str(work), PATH=os.defpath)
    with subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        timeout = threading.Timer(240, process.kill)
        timeout.start()
        try:
            host = Proxy(process, methods)
            yield host
            assert host.send('finished') is True and process.wait(timeout=10) == 0
        finally:
            with suppress(BrokenPipeError):
                process.stdin.close()
            timeout.cancel()
            timeout.join()
            if process.poll() is None:
                process.kill()
            process.wait()


def prepare_inputs(root, wf, fixtures, host, args, route):
    source, target = args.examples
    (root / 'inputs/source.json').write_bytes(source)
    wf.ap.write_json(root / 'inputs/inventory.json', fixtures.t.translate(source, 'sigma-agent', fixtures.SIGMA))
    wf.prepare(root, 'inputs/source.json', 'inputs/inventory.json', host.requirements)
    req = wf.load(root, host.requirements)
    req.update(route=route, route_reference='synthetic-route')
    wf.ap.write_json(root / host.requirements, req, replace=True)
    wf.ap.write_json(root / host.target_context, json.loads(target))


def design(root, project, gates, lifecycle, bridge, test):
    lifecycle.through('brief')
    source = 'contracts/source-baseline.json'
    evidence = [lifecycle.evidence('retail', 'Synthetic East and West samples for the test workbook.')]
    components = ['revenue-chart', 'revenue-table']
    project.write_json(root / source, dict(
        schema_version=1, source_evidence=['inputs/source.json'],
        views=[dict(id='overview', title='Revenue', layout='Two columns', components=components,
                    controls=['region-filter'], evidence=evidence)],
        controls=[dict(id='region-filter', label='Region', kind='list', default='East', affected=components,
                       exempt=[], evidence=evidence)], deviations=[],
        cases=[dict(id=region.lower(), action='Select region', persona='reader', controls=['region-filter'],
                    state={'region-filter': region}, outputs=dict.fromkeys(components, region), evidence=evidence)
               for region in ('East', 'West')]))
    offer = project.stage_record(root, dict(stage='options', migration_treatment='preserve',
                                            evidence={'source_baseline': source}))
    binding = offer['choice_bindings']['source-baseline']
    lifecycle.host.grants[project.canonical(binding), 'fixture-only'] = 'fixture-source-owner'
    project.stage_record(root, dict(stage='choice', option_id='source-baseline', receipt_ref='fixture-only'))
    with test.assertRaisesRegex(ValueError, 'stage_gate|execution_phase_blocked'):
        bridge.call('sigma_prepare_package', {})

    def map_source(spec, selected):
        handoff = selected['experience_handoff']
        del handoff['concept_manifest_path']
        handoff.update(schema_version=2, source_baseline_path=source,
                       source_baseline_sha256=offer['migration_baseline']['baseline_sha256'],
                       view_coverage=[dict(view_id='overview', destination_ids=['main'])],
                       control_coverage=[dict(control_id='region-filter', destination_ids=['main'],
                                              target_binding='Region on chart and table')],
                       treatment_coverage=[dict(requirement_id=i, destination_ids=['main'],
                                                implementation='Preserve the source comparison.')
                                           for i in spec['product']['visual_experience']['follow_up']['requirement_ids']])

    path = gates.selected_handoff(root, project, {'evidence': source}, transform=map_source)
    project.stage_record(root, dict(stage='design', resolved=True, evidence={'design': path}))


def verify_copy(work, root, wf, host, bridge, package, route, test):
    private, = work.glob('fixture-*/backend/' + package['package_id'])
    copied = root / 'inputs/reviewed'
    shutil.copytree(private, copied)
    manifest = 'inputs/reviewed/manifest.json'
    value = wf.load(root, manifest)
    assert value['synthetic'] is True and value['route'] == route
    assert any(name.startswith('dbt/') for name in value['files']) == (route == 'warehouse_first_refactor')
    verified = bridge.call('sigma_check_package', {'source': manifest})
    assert verified['review'] == 'host_review_reverified'
    assert verified['manifest_sha256'] == package['manifest_sha256']
    wf.ap.write_json(root / 'inputs/handoff.json', dict(schema_version='oaa-sigma-package-handoff.v1',
                     manifest=wf.pin(root, manifest), requirements=host.requirements, target_context=host.target_context))
    bridge.call('sigma_package_handoff', {'spec': 'inputs/handoff.json', 'output': 'evidence/handoff.json'})
    result = wf.load(root, 'evidence/handoff.json')
    assert result['review'] == 'host_review_reverified' and result['target_write_authority'] is False
    assert result['files']
    for item in result['files']:
        assert wf.pin(root, item['path'])['sha256'] == item['sha256']
    (copied / 'source.json').write_bytes(b'{}')
    with test.assertRaisesRegex(ValueError, 'package_file_changed_or_budget'):
        bridge.call('sigma_check_package', {'source': manifest})
    with test.assertRaisesRegex(ValueError, 'package_file_changed_or_budget'):
        bridge.call('sigma_package_handoff', {'spec': 'inputs/handoff.json', 'output': 'evidence/tampered.json'})
    assert not (root / 'evidence/tampered.json').exists()


def journey(args, route, entry, scenario):
    test = unittest.TestCase()
    wf, dma = args.mcp.workflow, args.dma
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        root = work / 'engagement'
        wf.ap.init(root, 'Synthetic Sigma migration', 'migration', 'dashboard', migration_treatment='preserve',
                   source_platform='sigma', source_kind='dashboard', selection_policy='host-verified-v1')
        with worker(args, work, args.methods, route, scenario) as host:
            bridge = args.mcp.Bridge(root, sigma_review_host=host, tool_profile='selected',
                                     enabled_tools=['sigma_review_status', 'sigma_review_proposal', 'sigma_prepare_package',
                                                    'sigma_check_package', 'sigma_package_handoff'])
            with test.assertRaisesRegex(ValueError, 'stage_gate|execution_phase_blocked'):
                bridge.call('sigma_prepare_package', {})
            lifecycle = args.gates.Lifecycle(root, wf.ap)
            host.stage_provider = lifecycle.host
            prepare_inputs(root, wf, args.fixtures, host, args, route)
            _, scope = args.sigma._coordinator(root, host)
            review = [lambda: bridge.call('sigma_review_proposal', {}), lambda: dma.review_proposal(host, scope)]
            build = [lambda: bridge.call('sigma_prepare_package', {}), lambda: dma.prepare_package(host, scope)]
            start = int(entry == 'dma')
            status = [lambda: bridge.call('sigma_review_status', {}), lambda: dma.review_status(host, scope)]
            assert status[start]()['status'] == 'sign_in_required' and not host.prompts
            assert host.send('assign_sample', scope()) is True
            assert status[start]()['status'] == 'ready_to_review' and not host.prompts
            first = review[start]()
            assert first['status'] == dma.DECISIONS['accept' if scenario == 'deny' else scenario]
            assert host.send('reopen') == 0
            assert status[1 - start]()['status'] == 'review_recorded'
            second = review[1 - start]()
            assert second['status'] == 'review_already_recorded' and second['review_status'] == first['status']
            assert second['receipt_sha256'] == first['receipt_sha256'] and host.prompts == 1
            with wf.ap.trusted_stage_provider(lifecycle.host):
                design(root, wf.ap, args.gates, lifecycle, bridge, test)
            # A valid Sigma review cannot replace the separate OAA design verification.
            host.stage_provider = None
            with test.assertRaisesRegex(ValueError, 'trusted|stage_gate|execution_phase'):
                bridge.call('sigma_prepare_package', {})
            host.stage_provider = lifecycle.host
            assert host.send('reopen') == 0
            package = build[start]()
            assert host.send('reopen') == int(scenario == 'accept')
            reopened = build[1 - start]()
            for response in first, second, package, reopened:
                assert response['target_write_authority'] is False and response['migration_accepted'] is False
            if scenario == 'accept':
                assert package['status'] == 'package_prepared' and package['synthetic'] and package == reopened
                verify_copy(work, root, wf, host, bridge, package, route, test)
            else:
                assert package['status'] == reopened['status'] == 'package_pending'
            assert host.prompts == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('--dma-checkout', '--converter-checkout', '--approved-converter-python'):
        parser.add_argument(option, required=True, type=Path)
    args = parser.parse_args()
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and __debug__):
        parser.error('Use isolated Python -I -S -B with assertions enabled.')
    if not all(path.is_absolute() and path.exists() for path in vars(args).values()):
        parser.error('Specify existing approved absolute paths.')
    fixture = load(WORKER)
    sys.addaudithook(fixture.offline)
    args.methods, args.examples = fixture.METHODS, fixture.examples(args.converter_checkout)
    args.dma = load(args.dma_checkout / 'skills/data-model-accelerator/scripts/sigma_chat_review.py')
    args.mcp, args.sigma = load(SCRIPTS / 'visual_mcp.py'), load(SCRIPTS / 'sigma_workflow.py')
    args.fixtures, args.gates = load(HERE / 'test_migration_sources.py'), load(HERE / 'stage_gate_fixture.py')
    cases = [(route, entry, 'accept') for route in args.dma.ROUTES for entry in ('oaa', 'dma')]
    cases.extend([(args.dma.ROUTES[0], 'oaa', 'reject'), (args.dma.ROUTES[1], 'dma', 'request_changes'),
                  (args.dma.ROUTES[0], 'oaa', 'deny')])
    for route, entry, scenario in cases:
        print('Synthetic only', route, entry, scenario, flush=True)
        journey(args, route, entry, scenario)
    print(f'{len(cases)} synthetic package journeys passed. No desktop or release qualification.')


if __name__ == '__main__':
    main()
