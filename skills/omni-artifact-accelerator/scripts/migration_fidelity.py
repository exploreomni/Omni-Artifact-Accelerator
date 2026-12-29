"""Pin a migration's source behavior and compare supplied candidate observations."""
import argparse
import importlib.util
import json
import os
from pathlib import Path


def _module(filename):
    loader = importlib.util.spec_from_file_location(
        'oaa_fidelity_' + filename, Path(__file__).with_name(filename + '.py'))
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    return module


G = _module('stage_gates')
P = G._helpers(None)


def need(ok, code):
    if not ok:
        raise ValueError('migration_fidelity.' + code)


def fields(value, required, optional=()):
    need(type(value) is dict and set(required) <= value.keys() <= set(required) | set(optional), 'fields')


def rows(value, key='id'):
    need(type(value) is list and len(value) <= 1024, 'rows')
    indexed = {}
    for row in value:
        need(type(row) is dict and G._ident(row.get(key)) and row[key] not in indexed, 'unique_' + key)
        indexed[row[key]] = row
    return indexed


def names(value, *, empty=False):
    need(type(value) is list and len(value) <= 1024 and (empty or value)
         and all(G._text(key, 1024) for key in value) and len(value) == len(set(value)), 'unique_names')
    return set(value)


class Evidence:
    """Use the same descriptor-relative regular-file reads as the stage journal."""
    def __init__(self, fd):
        self.fd = fd
        self.pins = {}
        self.size = 0

    def capture(self, path, *, document=False, binary=False):
        G._relative(path)
        if not document and not binary and path in self.pins:
            return
        need(len(self.pins) < 512, 'file_limit')
        raw = G._read(self.fd, path, P.MAX_BYTES)
        need(bool(raw.strip()), 'empty_evidence')
        self.size += len(raw)
        need(self.size <= 32 * 1024 * 1024, 'byte_limit')
        pin = {'path': path, 'sha256': P.digest(raw), 'bytes': len(raw)}
        need(self.pins.setdefault(path, pin) == pin, 'inconsistent_evidence_pin')
        if binary:
            return raw
        if document:
            return G._json(raw, P)

    def references(self, paths):
        for path in sorted(names(paths)):
            self.capture(path)

    def manifest(self):
        return [self.pins[path] for path in sorted(self.pins)]


def looker_source(fd, path):
    """Recognize a retained Looker capture without interpreting unrelated source evidence."""
    if not path.endswith('.json'):
        return None
    raw = G._read(fd, path, P.MAX_BYTES)
    if b'looker-visual-capture.v1' not in raw:
        return None
    doc = G._json(raw, P)
    if not isinstance(doc, dict) or doc.get('schema_version') != 'looker-visual-capture.v1':
        return None
    source, request = doc.get('source'), doc.get('request')
    need(isinstance(source, dict) and isinstance(request, dict), 'visual_capture_structure_required')
    dashboard = source.get('dashboard_export')
    if isinstance(dashboard, dict) and dashboard.get('kind') == 'looker_dashboard_export':
        dashboard = dashboard.get('dashboard')
    # Supplied LookML/YAML files and interrupted acquisition can be valid evidence
    # even when nothing has populated the service dashboard and element inventory.
    incomplete = doc.get('status') == 'partial' or (doc.get('producer') or {}).get('mode') == 'supplied_files'
    if incomplete and (not isinstance(dashboard, dict) or not request.get('dashboard_id')
                       or dashboard.get('dashboard_elements') in (None, [])):
        return None
    need(isinstance(dashboard, dict) and G._text(dashboard.get('id'))
         and dashboard['id'] == request.get('dashboard_id'), 'visual_capture_dashboard_required')
    elements = dashboard.get('dashboard_elements')
    need(isinstance(elements, list) and elements and all(isinstance(e, dict) and G._text(e.get('id'))
         for e in elements), 'visual_capture_element_scope_required')
    source_ids = {e['id'] for e in elements}
    need(len(elements) == len(source_ids), 'visual_capture_element_scope_required')
    views = request.get('views', [])
    need(isinstance(views, list) and all(isinstance(v, dict) for v in views), 'visual_capture_view_scope_invalid')
    selected = [v['element_id'] for v in views if v.get('element_id') is not None]
    need(all(G._text(i) and i in source_ids for i in selected), 'visual_capture_view_scope_invalid')
    return dashboard['id'], {'capture_sha256': P.digest(raw), 'element_ids': sorted(set(selected) or source_ids)}


def _states(value, controls):
    need(type(value) is dict and value.keys() <= controls.keys(), 'unknown_control_state')


def _baseline(fd, path, *, visual=False):
    evidence = Evidence(fd)
    source = evidence.capture(path, document=True)
    fields(source, ('schema_version', 'source_evidence', 'views', 'controls', 'cases', 'deviations'),
           ('no_controls_evidence', 'unresolved', 'dashboard_scope', 'dashboard_visual_captures', 'dashboard_exports'))
    need(type(source['schema_version']) is int and source['schema_version'] == 1, 'source_version')
    evidence.references(source['source_evidence'])
    controls = rows(source['controls'])
    views = rows(source['views'])
    cases = rows(source['cases'])
    deviations = rows(source['deviations'], 'control_id')
    unresolved = rows(source.get('unresolved', []))
    need(bool(cases) or bool(unresolved), 'source_cases_required')
    need(bool(views), 'source_views_required')
    dashboard_ids = None
    scoped_elements = {}
    if 'dashboard_scope' in source:
        scope = source['dashboard_scope']
        fields(scope, ('source_dashboard_ids', 'request_evidence'), ('element_ids_by_dashboard',))
        dashboard_ids = names(scope['source_dashboard_ids'])
        scoped_elements = scope.get('element_ids_by_dashboard', {})
        need(isinstance(scoped_elements, dict) and set(scoped_elements) <= dashboard_ids, 'visual_scope_unknown_dashboard')
        for element_ids in scoped_elements.values():
            names(element_ids)
        evidence.references(scope['request_evidence'])
        need(path not in scope['request_evidence'], 'self_referential_evidence')
    components, visible_controls = set(), set()
    for view in views.values():
        fields(view, ('id', 'title', 'layout', 'components', 'controls', 'evidence'),
               ('source_dashboard_id',) if dashboard_ids is not None else ())
        if dashboard_ids is not None:
            need(G._text(view.get('source_dashboard_id'), 1024) and
                 view['source_dashboard_id'] in dashboard_ids, 'view_outside_dashboard_scope')
        need(G._text(view['title']) and G._text(view['layout']), 'source_view_description')
        components.update(names(view['components']))
        visible_controls.update(names(view['controls'], empty=True))
        evidence.references(view['evidence'])
    if dashboard_ids is not None:
        need({view['source_dashboard_id'] for view in views.values()} == dashboard_ids,
             'source_dashboard_without_view')
    need(visible_controls == controls.keys(), 'source_view_controls')
    if not controls and not unresolved:
        evidence.references(source.get('no_controls_evidence'))
    else:
        need('no_controls_evidence' not in source, 'contradictory_control_inventory')
    for item in unresolved.values():
        fields(item, ('id', 'reason', 'evidence'))
        need(G._text(item['reason']), 'unresolved_reason')
        evidence.references(item['evidence'])
    for control in controls.values():
        fields(control, ('id', 'label', 'kind', 'default', 'affected', 'exempt', 'evidence'))
        need(G._text(control['label']) and G._text(control['kind']), 'control_label_and_kind')
        affected = names(control['affected'])
        exempt = names(control['exempt'], empty=True)
        need(not affected & exempt and (affected | exempt) <= components, 'source_control_scope')
        evidence.references(control['evidence'])
    coverage = {key: set() for key in controls}
    tested_components = set()
    for case in cases.values():
        fields(case, ('id', 'controls', 'action', 'persona', 'state', 'outputs', 'evidence'), ('context',))
        selected = names(case['controls'], empty=True)
        _states(case['state'], controls)
        need(selected <= case['state'].keys() and G._text(case['action'])
             and G._text(case['persona']), 'case_action_context')
        need('context' not in case or type(case['context']) is dict and case['context'], 'case_context')
        outputs = case['outputs']
        need(type(outputs) is dict and outputs and outputs.keys() <= components, 'source_outputs')
        tested_components.update(outputs)
        for key in selected:
            control = controls[key]
            need(set(control['affected'] + control['exempt']) <= outputs.keys(), 'source_output_scope')
            coverage[key].add(P.canonical(case['state'][key]) == P.canonical(control['default']))
        evidence.references(case['evidence'])
    need(all(states == {True, False} for states in coverage.values()), 'default_and_changed_case_required')
    for key, decision in deviations.items():
        fields(decision, ('control_id', 'disposition', 'reason', 'decision_evidence'))
        need(key in controls and decision['disposition'] in ('omit', 'adapt') and G._text(decision['reason']),
             'scope_deviation')
        evidence.references(decision['decision_evidence'])
    # A manifest cannot act as its own original source, observation or user decision.
    refs = list(source['source_evidence']) + source.get('no_controls_evidence', [])
    for record in [*views.values(), *controls.values(), *cases.values(), *unresolved.values(), *deviations.values()]:
        refs.extend(record.get('evidence', record.get('decision_evidence', [])))
    need(path not in refs, 'self_referential_evidence')
    pins = evidence.manifest()
    visual_sources = {}
    selected = source.get('dashboard_visual_captures')
    if selected is not None:
        need(names(selected) <= set(source['source_evidence']), 'visual_capture_must_be_source_evidence')
    for reference in (selected or source['source_evidence']) if visual else ():
        match = looker_source(fd, reference)
        need(selected is None or match is not None, 'visual_capture_requires_dashboard_export_and_element_inventory')
        if match:
            identity, binding = match
            need(identity not in visual_sources and (dashboard_ids is None or identity in dashboard_ids)
                 and binding['capture_sha256'] == evidence.pins[reference]['sha256'],
                 'visual_capture_outside_scope_or_duplicate')
            if identity in scoped_elements:
                element_ids = set(scoped_elements[identity])
                need(element_ids <= set(binding['element_ids']), 'reviewed_elements_outside_capture_scope')
                binding = dict(binding, element_ids=sorted(element_ids))
            visual_sources[identity] = binding
    if visual:
        need(set(scoped_elements) <= visual_sources.keys(), 'visual_scope_requires_dashboard_export_and_element_inventory')
    if 'dashboard_exports' in source:
        _module('dashboard_exports').validate_plan(source['dashboard_exports'], views, cases)
    return {'schema_version': 1, 'baseline_path': path, 'baseline_sha256': P.digest(P.canonical(pins)),
            **({'dashboard_exports': source['dashboard_exports']} if 'dashboard_exports' in source else {}),
            **({'visual_sources':visual_sources} if visual_sources else {}),
            **({'dashboard_ids': sorted(dashboard_ids)} if dashboard_ids is not None else {}),
            'pins': pins, 'control_ids': sorted(controls), 'case_ids': sorted(cases),
            'views': source['views'], 'controls': source['controls'], 'cases': source['cases'], 'deviations': source['deviations'],
            'uncovered_components': sorted(components - tested_components),
            'unresolved': source.get('unresolved', [])}


def baseline(project_root, baseline_relpath, *, visual=False):
    """Return the reviewed denominator and an identity covering its original files."""
    with G._root_fd(project_root, P) as (_, fd):
        return _baseline(fd, baseline_relpath, visual=visual)


def retained_visual_pins(fd, artifacts):
    """Map the delivery workflow's immutable .bin copies back to their reviewed logical paths."""
    by_path = {p['path']: p for p in artifacts}
    logical = {}
    for path, pin in by_path.items():
        if not path.startswith('evidence/candidate-history/') or not path.endswith('/candidate.json'):
            continue
        raw = G._read(fd, path, P.MAX_BYTES)
        record = G._json(raw, P)
        need(P.digest(raw) == pin['sha256'] and record.get('kind') == 'analyst_candidate'
             and record['retained'].keys() == record['artifacts'].keys(), 'invalid_retained_manifest')
        for original, retained in record['retained'].items():
            G._relative(original)
            need(retained in by_path and original not in logical and
                 record['artifacts'][original] == by_path[retained]['sha256'] and
                 G._pin(fd, retained, P) == by_path[retained], 'invalid_retained_artifact')
            logical[original] = dict(by_path[retained], path=original)
    return list(logical.values()) if logical else artifacts


def frozen_visual_builds(fd, artifacts, *, delivery=False):
    """Index only actual compiler receipts and confirm their companion payloads were frozen."""
    builds = {}
    if delivery:
        artifacts = retained_visual_pins(fd, artifacts)
    for pin in artifacts:
        if pin['path'].endswith('.build.json'):
            raw = G._read(fd, pin['path'], P.MAX_BYTES)
            need(P.digest(raw) == pin['sha256'], 'visual_receipt_changed')
            doc = G._json(raw, P)
            if isinstance(doc, dict) and doc.get('schema_version') == 'dashboard-native-build.v1':
                key = doc.get('dashboard_id')
                need(G._text(key) and key not in builds and doc['pins']['payload'] in artifacts,
                     'freeze_unique_visual_build_and_payload')
                builds[key] = doc
    return builds


def parity(project_root, baseline_relpath, observations_relpath, candidate_sha256, *, dashboard_visuals=None,
           frozen_artifacts=None, iteration_sha256=None, qa_reviewer=None):
    """The integrating gate supplies the current frozen candidate's digest."""
    with G._root_fd(project_root, P) as (root, fd):
        base = _baseline(fd, baseline_relpath, visual=dashboard_visuals is None)
        pilot = None
        if os.path.lexists(root / 'contracts/migration-route.json'):
            _, project = P.load_project(root)
            route = project.get('migration_route', {})
            if route.get('pilot_review') == 'sigma-tabs-v1':
                guard = P.routing_helper('migration_route')
                guard.active(root, project, 'accelerator')
                # A saved comparison stays readable during batch planning. The stage
                # gate checks current scope before recording QA or releasing a build.
                path = 'inputs/route-source.json'
                raw = G._read(fd, path, P.MAX_BYTES)
                source_hash = P.digest(raw)
                need(source_hash == route['evidence']['source'] and
                     any(p['path'] == path and p['sha256'] == source_hash for p in base['pins']),
                     'pilot_source_required')
                pilot = G._json(raw, P)
        evidence = Evidence(fd)
        observed = evidence.capture(observations_relpath, document=True)
        fields(observed, ('schema_version', 'baseline_sha256', 'candidate_sha256', 'controls', 'cases'),
               ('dashboard_render_specs', 'dashboard_exports') + (('views',) if pilot else ()))
        need(type(observed['schema_version']) is int and observed['schema_version'] == 1, 'observation_version')
        need(G._hash(candidate_sha256) and observed['candidate_sha256'] == candidate_sha256, 'stale_candidate')
        need(observed['baseline_sha256'] == base['baseline_sha256'], 'stale_source')
        controls = rows(observed['controls'])
        cases = rows(observed['cases'])
        tabs = rows(observed.get('views', []))
        for tab in tabs.values():
            fields(tab, ('id', 'target_locator', 'components', 'evidence'))
            need(G._text(tab['target_locator']), 'target_tab_locator')
            names(tab['components'], empty=True)
            evidence.references(tab['evidence'])
        need(len({v['target_locator'] for v in tabs.values()}) == len(tabs), 'duplicate_target_tab')
        need(controls.keys() <= set(base['control_ids']) and cases.keys() <= set(base['case_ids']), 'unexpected_observation')
        omitted = {d['control_id'] for d in base['deviations'] if d['disposition'] == 'omit'}
        findings = [{'kind': 'source_unresolved', 'id': row['id']} for row in base['unresolved']]
        findings.extend({'kind': 'missing_source_expectation', 'id': key} for key in base['uncovered_components'])
        for key in sorted(set(base['control_ids']) - controls.keys() - omitted):
            findings.append({'kind': 'missing_control', 'id': key})
        for control in controls.values():
            fields(control, ('id', 'target_locator', 'evidence'),
                   ('source_views', 'affected') if pilot else ('source_views',))
            if 'affected' in control:
                names(control['affected'], empty=True)
            need(G._text(control['target_locator']), 'target_control_locator')
            required_views = {v['id'] for v in base['views'] if control['id'] in v['controls']}
            observed_views = (names(control['source_views'], empty=True) if 'source_views' in control
                              else required_views if len(required_views) == 1 else set())
            need(pilot or observed_views <= required_views, 'unexpected_control_view')
            for view_id in sorted(required_views - observed_views):
                findings.append({'kind': 'missing_control_in_view', 'id': control['id'], 'view_id': view_id})
            evidence.references(control['evidence'])
        need(len({c['target_locator'] for c in controls.values()}) == len(controls), 'duplicate_target_locator')
        dispositions = []
        for expected in base['cases']:
            key = expected['id']
            actual = cases.get(key)
            excepted = bool(expected['controls']) and set(expected['controls']) <= omitted
            if actual is None:
                if excepted:
                    dispositions.append({'case_id': key, 'status': 'excepted', 'control_ids': expected['controls']})
                else:
                    findings.append({'kind': 'missing_case', 'id': key})
                continue
            fields(actual, ('id', 'persona', 'state', 'outputs', 'evidence'), ('context',))
            need(G._text(actual['persona']) and type(actual['state']) is dict and type(actual['outputs']) is dict,
                 'target_case_context')
            evidence.references(actual['evidence'])
            mismatches = []
            if actual['persona'] != expected['persona']:
                mismatches.append('persona')
            if P.canonical(actual.get('context')) != P.canonical(expected.get('context')):
                mismatches.append('context')
            # The reviewed omission may remove a control from the target. A mixed
            # case still has to reproduce the source outputs for its retained task.
            expected_state = {k: v for k, v in expected['state'].items() if k not in omitted}
            observed_state = {k: v for k, v in actual['state'].items() if k not in omitted}
            if P.canonical(observed_state) != P.canonical(expected_state):
                mismatches.append('state')
            if P.canonical(actual['outputs']) != P.canonical(expected['outputs']):
                mismatches.append('outputs')
            if mismatches:
                findings.append({'kind': 'case_mismatch', 'id': key, 'fields': mismatches})
            else:
                dispositions.append({'case_id': key, 'status': 'matched'})
        if not cases and dispositions and all(row['status'] == 'excepted' for row in dispositions):
            findings.append({'kind': 'no_compared_case', 'id': 'candidate'})
        source_paths = {pin['path'] for pin in base['pins']}
        target_paths = set(evidence.pins)
        target_refs = [ref for row in [*tabs.values(), *controls.values(), *cases.values()] for ref in row['evidence']]
        need(not source_paths & target_paths and observations_relpath not in target_refs, 'independent_target_evidence')
        # Older journal entries replay their original checks. Newly scoped preserve-dashboard
        # offers bind the source inventory before building any destination.
        visual_sources = base.get('visual_sources', {}) if dashboard_visuals is None else dashboard_visuals
        visual_reports = {}
        if visual_sources or 'dashboard_render_specs' in observed:
            specs = observed.get('dashboard_render_specs', {})
            need(type(specs) is dict and set(specs) <= set(visual_sources), 'unexpected_dashboard_render')
            checker = _module('dashboard_render')
            builds = (frozen_visual_builds(fd, frozen_artifacts, delivery='dashboard_exports' in base)
                      if frozen_artifacts is not None else None)
            destinations = set()
            for dashboard_id, source in visual_sources.items():
                if dashboard_id not in specs:
                    findings.append({'kind':'missing_dashboard_render', 'id':dashboard_id})
                    continue
                spec = evidence.capture(specs[dashboard_id], document=True)
                if builds is not None:
                    build = builds.get(dashboard_id)
                    need(build and build['capture_sha256'] == source['capture_sha256'] and
                         all(spec.get('target', {}).get(k) == v for k,v in build['target'].items()) and
                         all(spec.get(k, {}).get('sha256') == build['pins'][k]['sha256'] and
                             spec[k].get('path') == build['pins'][k]['path'] for k in ('fidelity','bindings')),
                         'render_requires_exact_frozen_build')
                result = checker.review(Path(project_root), spec)
                need(result['candidate_sha256'] == candidate_sha256 and result['dashboard_id'] == dashboard_id
                     and result['capture_sha256'] == source['capture_sha256']
                     and sorted(result['element_ids']) == source['element_ids']
                     and result['phase'] == 'candidate', 'dashboard_render_binding_differs')
                target = (result['target']['origin'], result['target']['document_id'])
                need(target not in destinations, 'dashboard_targets_must_be_distinct')
                destinations.add(target)
                for pin in result['pins']:
                    prior = evidence.pins.setdefault(pin['path'], pin)
                    need(prior == pin and G._pin(fd, pin['path'], P) == pin, 'dashboard_render_changed')
                if result['status'] != 'verified':
                    findings.append({'kind':'dashboard_render_held', 'id':dashboard_id,
                                     'blockers':result['blockers']})
                visual_reports[dashboard_id] = result['status']
        exports = None
        if os.path.lexists(root / 'project.json'):
            _, project = P.load_project(root)
            channels = P.migration_export_channels(root, project)
            if channels is not None:
                prior_pins = set(evidence.pins)
                exports = _module('dashboard_exports').compare(
                    project, channels, base, observed.get('dashboard_exports', []), evidence,
                    candidate_sha256, frozen_artifacts, iteration_sha256, qa_reviewer)
                need(not source_paths.intersection(evidence.pins.keys() - prior_pins), 'independent_export_evidence')
                findings.extend(exports['findings'])
        need(exports is not None or 'dashboard_exports' not in observed, 'unexpected_dashboard_exports')
        all_pins = {pin['path']: pin for pin in base['pins']}
        for pin in evidence.manifest():
            need(all_pins.setdefault(pin['path'], pin) == pin, 'inconsistent_evidence_pin')
        pins = sorted(all_pins.values(), key=lambda pin: pin['path'])
        if pilot:
            report = P.routing_helper('sigma_pilot').compare(pilot, base, tabs, controls, cases, findings)
            if report['status'] != 'passed':
                findings.append({'kind': 'sigma_pilot_incomplete', 'id': 'pilot', 'status': report['status']})
        return {'schema_version': 1, 'baseline_sha256': base['baseline_sha256'], 'candidate_sha256': candidate_sha256,
                'status': 'partial' if findings else 'matched', 'findings': findings, 'cases': dispositions,
                **({'dashboard_exports': exports} if exports else {}),
                **({'pilot_review': report} if pilot else {}),
                'deviations': base['deviations'], 'pins': pins, 'qualification': 'supplied_observations_only',
                **({'visual_reviews': visual_reports} if visual_sources else {}),
                'native_verified': False, 'acceptance_authority': False}


def frozen_candidate(project_root, baseline_relpath=None):
    """Recompute journal integrity and check the exact retained candidate bytes."""
    with G._root_fd(project_root, P) as (root, fd):
        project, _, journal = G._context(root, fd, P)
        state = G._replay(root, project, journal, P)
        candidate = state['candidate']
        need(candidate is not None and G._fresh(fd, candidate, P), 'current_frozen_candidate_required')
        if baseline_relpath is not None:
            offer = state['current']['options']['payload']
            reviewed = offer.get('evidence', {}).get('source_baseline')
            need(isinstance(reviewed, dict) and reviewed['path'] == baseline_relpath, 'candidate_baseline_required')
            base = _baseline(fd, baseline_relpath)
            need(reviewed in base['pins'] and offer.get('baseline_sha256') == base['baseline_sha256'],
                 'candidate_baseline_changed')
        return candidate['payload']['candidate_sha256']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('baseline').add_argument('--baseline', required=True)
    compare = commands.add_parser('parity')
    compare.add_argument('--baseline', required=True)
    compare.add_argument('--observations', required=True)
    args = parser.parse_args()
    if args.command == 'baseline':
        result = baseline(args.project, args.baseline)
    else:
        result = parity(args.project, args.baseline, args.observations, frozen_candidate(args.project, args.baseline))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
