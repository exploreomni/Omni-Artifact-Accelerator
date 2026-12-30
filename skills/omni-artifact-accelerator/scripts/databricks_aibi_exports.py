"""OAA-only verification of existing private dashboard delivery evidence.

The trusted host supplies an independently approved scope for the exact run,
target, positive subject, case, saved files and reviewer. This adapter never
requests an export, starts a schedule or confers acceptance authority.
"""
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                              Path(__file__).with_name('databricks_aibi_migration.py'))
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)
fidelity = flow._local('migration_fidelity')
exports = flow._local('dashboard_exports')
G, P, need = fidelity.G, fidelity.P, flow._need


def _verified(root, fd, scope, reviews):
    _, project = P.load_project(root)
    channels = scope['channels']
    need(project['mode'] == 'migration' and project.get('migration_treatment') == 'preserve'
         and project.get('surface_routing', {}).get('source_platform') == 'databricks_aibi'
         and project['id'] == scope['project_id'] and 'dashboard' in project['surfaces']
         and type(channels) is list and channels and all(c in ('png', 'pdf', 'scheduled_png', 'scheduled_pdf')
                                                          for c in channels)
         and channels == P.migration_export_channels(root, project), 'confirmed_dashboard_delivery_required')
    base = fidelity._baseline(fd, scope['baseline_path'], visual=False)
    need(base['baseline_sha256'] == scope['baseline_sha256'] and not base['unresolved']
         and not base['uncovered_components'], 'changed_delivery_baseline')
    plan = base['dashboard_exports']
    case = scope['case_id']
    need(type(scope['pages']) is list and len(scope['pages']) == len(plan)
         and {p['page'] for p in plan.values()} == set(scope['pages'])
         and all(p['document_id'] == scope['document_id'] and case in p['cases'] for p in plan.values()),
         'delivery_case_required')
    # Keep the original denominator but verify only this approved state.
    base['dashboard_exports'] = {key: dict(p, cases=[case]) for key, p in plan.items()}
    evidence = fidelity.Evidence(fd)
    need(type(reviews) is list and len(reviews) == len(plan) * len(channels) <= 512
         and type(scope['artifacts']) is list and 0 < len(scope['artifacts']) <= 512, 'delivery_coverage_required')
    for pin in scope['artifacts']:
        G._pin_shape(pin)
        need(G._pin(fd, pin['path'], P) == pin, 'changed_frozen_artifact')
    pins = []
    for row in reviews:
        need(type(row) is dict and row.get('case_id') == case and row.get('channel') in channels,
             'delivery_case_required')
        receipt = evidence.capture(row['receipt'], document=True)
        evidence.capture(row['review'], document=True)
        need(flow.digest(receipt['target']) == scope['target_sha256'], 'delivery_target_changed')
        pins.append([evidence.pins[row['receipt']], evidence.pins[row['review']]])
    need(flow.digest(pins) == scope['reviews_sha256'], 'delivery_evidence_changed')
    report = exports.compare(project, channels, base, reviews, evidence, scope['frozen_sha256'],
                             scope['artifacts'], scope['iteration_sha256'], scope['reviewer'])
    need(not {pin['path'] for pin in base['pins']}.intersection(evidence.pins), 'independent_delivery_required')
    return dict(binding_sha256=scope['binding_sha256'], report=report)


def verify(project_root, scope, reviews, expected_scope_sha256):
    """Check signed-in host scope and retained receipts using the existing OAA export policy."""
    pins = {'binding_sha256', 'baseline_sha256', 'target_sha256', 'reviews_sha256', 'references_sha256',
            'frozen_sha256', 'iteration_sha256'}
    names = {'case_id', 'project_id', 'baseline_path', 'reviewer', 'document_id'}
    need(type(scope) is dict and scope.keys() == pins | names | {'role', 'artifacts', 'channels', 'pages'}
         and flow.digest(scope) == expected_scope_sha256 and all(flow._pin(scope[k]) for k in pins)
         and all(flow._text(scope[k]) for k in names) and scope['role'] in ('allowed', 'restricted'),
         'approved_delivery_scope_required')
    need(flow.digest(reviews) == scope['references_sha256'], 'approved_delivery_references_required')
    try:
        with G._root_fd(project_root, P) as (root, fd):
            return _verified(root, fd, scope, reviews)
    except (KeyError, IndexError, AttributeError, TypeError, OSError, ValueError, RecursionError):
        raise ValueError('databricks_aibi.delivery_evidence_required') from None


def verification_action(load_approved):
    """Bind the trusted OAA private evidence resolver for either coordinator.

    The resolver verifies current identity, grant, deadline, reader, run, case,
    capture and approved page mapping before returning its independent pins.
    No filesystem path or proof is taken from the observation.
    """
    def check(request):
        request_pin = flow.digest(request)
        need(request['read_only'] is True and request['side'] == 'omni'
             and request['mode'] in ('rehearsal', 'connected') and flow._pin(request['capture_sha256'])
             and request['case']['role'] in ('allowed', 'restricted')
             and request['delivery_sha256'] == flow.digest([
                 {k: request[k] for k in ('scope_sha256', 'run_sha256', 'read_only', 'mode')},
                 request['case'], request['channels']])
             and len(request['grants']) == 1 and request['grants'][0]['operation'] == 'files',
             'approved_delivery_scope_required')
        project, scope, reviews, pin = load_approved(request)
        need(request_pin == flow.digest(request) and scope['binding_sha256'] == request['delivery_sha256']
             and scope['channels'] == request['channels'] and scope['role'] == request['case']['role']
             and scope['document_id'] == request['document_id'], 'delivery_case_required')
        return dict(binding_sha256=request_pin, delivery=verify(project, scope, reviews, pin))
    return check
