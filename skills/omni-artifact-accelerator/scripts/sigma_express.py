"""One Sigma analysis. Prefill source evidence and measure a read-only query without granting approval."""
import argparse
from copy import deepcopy
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import time

_spec = importlib.util.spec_from_file_location('express_project', Path(__file__).with_name('analyst_project.py'))
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)
R = P.routing_helper('migration_route')
M = P.routing_helper('migration_progress')
need = P.need
SOURCE = 'inputs/route-source.json'
TARGET = 'inputs/route-target.json'


def context(root):
    root, project = P.load_project(root)
    R.active(root, project, 'accelerator')
    route = project.get('migration_route')
    need(route and route['express'], 'sigma.standard_workflow_required')
    R.check_scope(root, project)
    return root, route, P.read_json(P.relative_file(root, SOURCE))[0]


def states(source):
    controls = source['controls']
    defaults = {c['id']: c['default'] for c in controls}
    result = [('default', defaults)]
    for c in controls:
        result.extend([('changed-' + c['id'], {**defaults, c['id']: c['changed']}),
                       ('reset-' + c['id'], defaults)])
    for i, state in enumerate(source.get('combination_cases', [])):
        need(type(state) is dict and set(state) == set(defaults)
             and sum(state[k] != defaults[k] for k in defaults) >= 2, 'sigma.combination_required')
        result.append(('combination-' + str(i), state))
    return result


def baseline(source, *, pilot=False):
    """Derive a single specification from independent source observations only."""
    controls = source['controls']
    persona = source.get('persona')
    cases = source.get('cases')
    expected = states(source)
    need(R.text(source.get('original_sha256')) and re.fullmatch('[0-9a-f]{64}', source['original_sha256']),
         'sigma.pin_original_definition')
    need(R.text(persona) and type(cases) is dict and set(cases) == {k for k, _ in expected},
         'sigma.capture_default_changed_reset_and_combination_results')
    rows = []
    for name, state in expected:
        observed = cases[name]
        need(type(observed) is dict and observed.get('state') == state and type(observed.get('rows')) is list and
             observed.get('complete') is True and R.text(observed.get('evidence_ref'))
             and type(observed.get('context')) is dict and all(observed['context'].get(k)
                 for k in ('timezone', 'population', 'data_watermark')),
             'sigma.source_case_incomplete')
        rows.append(dict(id=name, controls=list(state), action=name, persona=persona,
                         state=state, context=observed['context'],
                         outputs={source['tile']: {'rows_sha256': R.sha(observed['rows']),
                                                   'count': len(observed['rows']),
                                                   **({'totals': observed['totals']}
                                                      if pilot and 'totals' in observed else {})}}, evidence=[SOURCE]))
    return dict(schema_version=1, source_evidence=[SOURCE, TARGET, 'contracts/migration-route.json'],
                views=[dict(id=source['page'], title=source.get('title', source['tile']),
                            layout=source.get('layout', 'One analysis'), components=[source['tile']],
                            controls=[c['id'] for c in controls], evidence=[SOURCE])],
                controls=[dict(id=c['id'], label=c['label'], kind=c['kind'], default=c['default'],
                               affected=[source['tile']], exempt=[], evidence=[SOURCE]) for c in controls],
                cases=rows, deviations=[], **({} if controls else {'no_controls_evidence': [SOURCE]}))


def matches_source(root, project, approved, source, *, pilot):
    # The independently validated delivery plan is pinned as part of the baseline.
    # It can never replace or edit the generated source cases, controls or totals.
    if isinstance(approved, dict) and 'dashboard_exports' in approved and P.migration_export_channels(root, project):
        approved = {k: v for k, v in approved.items() if k != 'dashboard_exports'}
    return P.canonical(approved) == P.canonical(baseline(source, pilot=pilot))


def prefill(root, destination):
    root, route, source = context(root)
    pilot = route.get('pilot_review') == 'sigma-tabs-v1'
    spec = baseline(source, pilot=pilot)
    missing_totals = pilot and any(type(c.get('totals')) is not dict for c in source['cases'].values())
    wf = P.routing_helper('visual_workflow')
    if (root / destination).exists():
        need(matches_source(root, P.load_project(root)[1], wf.load(root, destination), source, pilot=pilot),
             'sigma.retain_prior_baseline')
    else:
        wf.output(root, destination, spec)
    report = P.routing_helper('migration_fidelity').baseline(root, destination)
    return dict(status='local_preparation', route_id=route['route_id'], destination=route['destination'],
                audience=source['audience'], topic=route['target']['topic'], query_id=source['query_id'],
                stage_inputs={'access': {'target': route['target'], 'persona': source['persona']},
                              'analysis': {'baseline': destination, 'lineage_ref': source['lineage_ref'],
                                           'cases': [case['id'] for case in spec['cases']]},
                              'narrative': {'page': source['page'], 'tile': source['tile'],
                                            'audience': source['audience']},
                              'brief': {'treatment': route['treatment'], 'destination': route['destination'],
                                        'branding': wf.load(root, 'contracts/design-intent.json')['branding']}},
                controls=[c['label'] for c in spec['controls']], deviations=spec['deviations'],
                baseline_sha256=report['baseline_sha256'], stage=P.stage_status(root)['next_stage'],
                options_request={'stage': 'options', 'migration_treatment': 'preserve',
                                 'evidence': {'source_baseline': destination}},
                next_action=('Check the displayed totals in every Sigma state before confirming. '
                             'Update the source assessment if the totals were left out.' if missing_totals else
                             'Confirm this specification at choice after access, analysis, narrative and brief.'),
                approvals_recorded=False, authorizes_write=False)


def check_query(root, host=None):
    """Host must verify the retained binding and effective identity before each read."""
    root, route, source = context(root)
    if host is None:
        return {'status': 'local_plan', 'next_action': 'Connect an authorized read-only query adapter.',
                'query_id': source['query_id'], 'destination': route['destination']}
    P.stage_require(root, 'analysis')
    pilot = route.get('pilot_review') == 'sigma-tabs-v1'
    spec = baseline(source, pilot=pilot)
    results = []
    for case in spec['cases']:
        request = dict(query_id=source['query_id'], route_id=route['route_id'], revision=route['revision'],
                       target=route['target'], target_revision=route['target_revision'], persona=case['persona'],
                       action=case['action'], state=case['state'], semantics=source['semantics'])
        M.check_retry(root, 'query', request)
        start = time.monotonic()
        try:
            need(host.authorize_read(deepcopy(request)) is True, 'sigma.authorized_query_required')
            result = host.read_query(deepcopy(request))
        except (OSError, TimeoutError):
            M.record(root, 'failed', 'query', inputs=request)
            raise ValueError('sigma.check_query_connection') from None
        finally:
            M.record(root, 'tool_wait', 'query', seconds=time.monotonic() - start)
        if not isinstance(result, dict) or result.get('status') == 429:
            event = 'rate_limited' if isinstance(result, dict) else 'failed'
            M.record(root, event, 'query', inputs=request, code=429 if event == 'rate_limited' else None)
            raise ValueError('sigma.bounded_read_retry_required')
        need(R.sha(request) == result.get('request_sha256') and result.get('complete') is True and
             result.get('target_revision') == route['target_revision'] and R.text(result.get('execution_ref')),
             'sigma.reassess_changed_binding')
        expected = source['cases'][case['id']]
        keys = ['rows', 'context', 'state']
        if pilot and 'totals' in expected:
            keys.append('totals')
        differences = [key for key in keys if
                       P.canonical(result.get(key)) != P.canonical(expected[key])]
        results.append(dict(case_id=case['id'], differences=differences, execution_ref=result['execution_ref'],
                            expected_rows=len(expected['rows']),
                            observed_rows=len(result['rows']) if isinstance(result.get('rows'), list) else None))
        if differences:
            M.record(root, 'blocked', 'query', inputs=request)
            break
    status = 'difference' if any(row['differences'] for row in results) else 'query_checked'
    report = dict(status=status, route_id=route['route_id'], cases=results, candidate_verified=False,
                  destination=route['destination'])
    pin = P.routing_helper('migration_workbook').immutable(root, 'query-check', report)
    if status == 'query_checked':
        M.record(root, 'result_checked', 'query')
    return {**report, 'receipt': pin}

def review(root, project, evidence, artifacts, baseline_path):
    """Recompute the visual ledger. A generic observation cannot replace a numeric comparison."""
    wf = P.routing_helper('visual_workflow')
    source = wf.load(root, SOURCE)
    pilot = project.get('migration_route', {}).get('pilot_review') == 'sigma-tabs-v1'
    need(matches_source(root, project, wf.load(root, baseline_path), source, pilot=pilot), 'sigma.source_changed')
    report = wf.load(root, evidence['sigma_coverage']['path'])
    pins = {row['path']: row['sha256'] for row in artifacts}
    candidate = report['candidate']
    need(pins.get(candidate['path']) == candidate['sha256'], 'sigma.unfrozen_candidate')
    req_path = report['requirements']['path']
    _, requirements, _, platform = wf._validated_requirements(root, req_path)
    selected = [i for i in requirements['items'] if i['disposition'] == 'migrate']
    need(platform == 'sigma' and requirements['route'] == 'reuse_existing'
         and requirements['source_files'][0]['sha256'] == source.get('original_sha256')
         and any(i['source_id'] == source['tile'] and i['source_identity'].get('page_id') == source['page']
                 and i['source_identity'].get('workbook_id') in source['source_ids']
                 for i in selected), 'sigma.wrong_capture_or_placement')
    dependencies = {}
    def retain(pin):
        wf.check_pin(root, pin)
        dependencies[pin['path']] = pin['sha256']
    for pin in [report['requirements'], candidate, *requirements['source_files']]:
        retain(pin)
    def retain_capture(pin):
        if pin['path'] in captures:
            return
        captures.add(pin['path'])
        capture = wf.load(root, pin['path'])
        if capture.get('schema_version') == 'sigma-source-evidence-bundle.v1':
            need(capture['identity']['workbook_id'] in source['source_ids']
                 and str(capture['selection']['version']) == source['revision'], 'sigma.capture_revision_changed')
            for artifact in capture['artifacts']:
                file = artifact['file']
                retain({'path': (Path(pin['path']).parent / file['path']).as_posix(), 'sha256': file['sha256']})
    captures = set()
    retain_capture(requirements['source_files'][0])
    observed = []
    for pin in report['evidence']:
        retain(pin)
        row = wf.load(root, pin['path'])
        if row['lane'] == 'numeric' and row['status'] == 'pass':
            need(row['kind'] == 'analyst_numeric_comparison', 'sigma.comparison_required')
            need(len(row['files']) == 2 and row['files'][0]['path'] != row['files'][1]['path'],
                 'sigma.independent_result_captures_required')
            retain(row['spec'])
            comparison = wf.load(root, row['spec']['path'])
            for side in ('source', 'target'):
                if comparison[side].get('raw_file'):
                    retain(comparison[side]['raw_file'])
        for file in row['files']:
            retain(file)
        observed.append(row)
    required = {'numeric', 'visual', 'access'}
    if source['controls']:
        required.add('interaction')
    need(required <= {r['lane'] for r in observed if r['status'] == 'pass'}, 'sigma.observed_lanes_required')
    passed = {r['case_id'] for r in observed if r['status'] == 'pass'}
    for item in selected:
        if item['source_id'] == source['tile']:
            critical = {case['case_id'] for case in item['required_cases'] if case['lane'] == 'access' or
                        (case['lane'] == 'numeric' and (source['controls'] or case['case_id'].endswith('/default')))}
            need(critical <= passed, 'sigma.required_comparisons_incomplete')
        for case in item['required_cases']:
            if case.get('source_capture'):
                retain(case['source_capture'])
                retain_capture(case['source_capture'])
    with tempfile.TemporaryDirectory(dir=root / 'evidence') as directory:
        tmp = (Path(directory) / 'rechecked.json').relative_to(root).as_posix()
        wf.coverage(root, req_path, candidate['path'], [pin['path'] for pin in report['evidence']], tmp)
        need(P.canonical(wf.load(root, tmp)) == P.canonical(report)
             and report['evidence_coverage'] == 'recorded_for_selected_scope', 'sigma.coverage_incomplete')
    if project['surfaces'] == ['workbook']:
        W = P.routing_helper('analytical_workbook')
        frozen = W.validate_candidate(root, project, pins)
        result = W.verify(root, frozen['candidate'], evidence['workbook_observations']['path'])
        need(result['status'] == 'verified' and result['phase'] in ('candidate', 'draft')
             and frozen['sha256'] == candidate['sha256'], 'sigma.workbook_verification_failed')
    return dependencies


def log_update(root, update):
    """Use the existing confirmed-wave ledger. Standalone analyses need no tracker."""
    root, project = P.load_project(root)
    if not R.check_scope(root, project):
        return {'status': 'no_confirmed_tracker'}
    tracker = P.routing_helper('migration_workbook')
    state = tracker.read_state(root, project)
    need(update.get('asset_id') in project['migration_route']['source_ids'] and
         update.get('asset_type', '').casefold() == project['migration_route']['source_kind'].casefold(),
         'migration.update_outside_assigned_scope')
    load = lambda key: P.read_json(P.relative_file(root, key))[0]
    return P.routing_helper('migration_work_log').record(
        root / 'evidence', load(state['inventory']['path']), P.relative_file(root, state['tracker']),
        load(state['config']) if state.get('config') else None, load(state['wave']['path']), update)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--prefill', metavar='BASELINE')
    choice.add_argument('--query-plan', action='store_true')
    choice.add_argument('--update', metavar='UPDATE')
    args = parser.parse_args()
    try:
        if args.prefill:
            result = prefill(args.project, args.prefill)
        elif args.update:
            result = log_update(args.project, P.read_json(P.relative_file(args.project, args.update))[0])
        else:
            result = check_query(args.project)
        print(json.dumps(result, sort_keys=True))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
