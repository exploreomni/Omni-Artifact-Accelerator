"""Compare supplied migration dashboard exports. No network, rendering or write authority."""
import importlib.util
from functools import lru_cache
from pathlib import Path
from runpy import run_path


def _load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


G = _load('stage_gates')
P = G._helpers(None)
POLICY = _load('dashboard_export_policy')


@lru_cache(maxsize=1)
def _native():
    # Reuse the native adapter's pure identity, media, and draft readback checks.
    return run_path(str(Path(__file__).resolve().parents[2] / 'omni-bi-engineer/scripts/omni_native.py'))


def need(ok, code):
    if not ok:
        raise ValueError('dashboard_exports.' + code)


def same(left, right):
    return P.canonical(left) == P.canonical(right)


def validate_plan(plan, views, cases):
    """Use a reviewed denominator, independent of the files that happen to arrive."""
    need(type(plan) is dict and plan and plan.keys() <= views.keys(), 'source_views_required')
    pages = set()
    for view_id, item in plan.items():
        need(type(item) is dict and set(item) == {'document_id', 'page', 'placements', 'cases'}, 'view_scope')
        page = item['document_id'], item['page']
        need(G._ident(page[0]) and (page[1] == '' or G._ident(page[1])) and page not in pages, 'page_identity')
        pages.add(page)
        mapping = item['placements']
        need(type(mapping) is dict and 0 < len(mapping) <= 1024 and
             all(G._text(key) and G._text(value) for key, value in mapping.items()) and
             set(mapping.values()) == set(views[view_id]['components']), 'component_coverage')
        selected = item['cases']
        need(type(selected) is list and selected and all(G._ident(k) and k in cases for k in selected)
             and len(set(selected)) == len(selected), 'case_scope')
        for key in selected:
            expected = cases[key]
            context = expected.get('context', {})
            need(set(mapping.values()) <= expected['outputs'].keys() and
                 all(G._text(context.get(k)) for k in ('timezone', 'data_watermark')) and
                 context['data_watermark'] != 'unverified', 'known_outputs_and_context_required')


def _pinned(evidence, pin, *, document=False):
    G._pin_shape(pin)
    value = evidence.capture(pin['path'], document=document, binary=not document)
    need(evidence.pins[pin['path']] == pin, 'changed_file')
    return value


def _candidate(evidence, identity, project, channels, frozen, artifacts, iteration):
    need(G._hash(identity), 'native_candidate_required')
    candidate = evidence.capture(f'.omni-native/candidates/{identity}.json', document=True)
    native = _native()
    need(candidate['contract'] == native['CONTRACT'] and candidate['candidate_sha256'] == identity and
         native['digest']({k: v for k, v in candidate.items() if k != 'candidate_sha256'}) == identity,
         'candidate_changed')
    binding = candidate['engagement']
    payload = candidate['pins']['payload_file']
    need(binding['project_id'] == project['id'] and binding['candidate_sha256'] == frozen and
         candidate.get('dashboard_delivery') == channels and binding['content_sha256'] == payload['sha256']
         and same(_pinned(evidence, payload, document=True), candidate['payload']), 'candidate_binding')
    # Freeze may have retained the payload as artifact-N.bin. Match bytes, not filenames.
    if iteration is not None:
        need(binding['iteration_sha256'] == iteration, 'stale_iteration')
    if artifacts is not None:
        need(any(p['sha256'] == payload['sha256'] and p['bytes'] == payload['bytes'] for p in artifacts),
             'payload_outside_freeze')
    rebuilt = native['expected_state'](candidate['before']['state'], candidate['payload'], candidate['ownership'])
    need(same(rebuilt, candidate['expected_state']), 'candidate_state')
    target = candidate['target']
    destination = project.get('migration_route', {}).get('target')
    if destination:
        need(target['base_url'] == destination['tenant'] and target['model_id'] == destination['model'],
             'destination_changed')
    return candidate, POLICY.layout(rebuilt)


def _receipt(evidence, path, receipt, candidate, channel, plan, case):
    native = _native()
    request, state = receipt['request'], receipt['state']
    native['_validate_export'](request)
    fmt = channel.removeprefix('scheduled_')
    target = candidate['target']
    context = case['context']
    need(same(receipt['target'], target) and target['document_id'] == plan['document_id'] and
         G._text(receipt.get('authorization_ref')) and G._hash(receipt['readback_sha256']), 'wrong_target')
    need(request['format'] == fmt and 'queryIdentifierMapKey' not in request and
         request.get('containerPages') == ([plan['page']] if plan['page'] else None), 'wrong_page_or_format')
    need(state['state_id'] == case['id'] and state['persona'] == target['principal_id'] ==
         context.get('principal_id', case['persona']) and state['timezone'] == context['timezone'] and
         state['data_watermark'] == context['data_watermark'] and
         same(state['filters'], context.get('export_filters', case['state'])) and
         same(request.get('filterConfig', {}), state['filters']), 'case_context')
    pin = receipt['artifact']
    if channel.startswith('scheduled_'):
        # A delivered attachment requires separate evidence. Never create or trigger a schedule.
        need(receipt['status'] == 'delivered' and receipt['channel'] == channel and
             all(G._ident(receipt[k]) for k in ('delivery_id', 'schedule_id')) and
             not path.startswith('.omni-native/') and not pin['path'].startswith('.omni-native/'),
             'scheduled_delivery_required')
        readback = _pinned(evidence, receipt['readback'], document=True)
        need(native['digest'](readback) == receipt['readback_sha256'] and
             native['readback_matches'](candidate, readback), 'scheduled_readback')
        identity = ('scheduled', receipt['schedule_id'], receipt['delivery_id'])
    else:
        export_id = native['digest'](native['export_identity'](receipt))
        prefix = f'.omni-native/exports/{export_id}/'
        need(receipt['status'] == 'downloaded' and receipt['candidate_state_matched'] is True and
             receipt['export_id'] == export_id and path == prefix + 'receipt.json' and
             pin['path'] == prefix + 'artifact.' + fmt and G._text(receipt['job_id']), 'native_receipt')
        complete = receipt['status_response']
        need(complete['status'] == 'complete' and complete['job_id'] == receipt['job_id'] and
             complete['format'] == fmt, 'download_job_changed')
        intent = evidence.capture(prefix + 'intent.json', document=True)
        need(all(same(receipt[key], intent[key]) for key in (
            'export_id', 'candidate_sha256', 'target', 'request', 'state', 'readback_sha256',
            'authorization_ref', 'state_pin', 'request_pin')), 'intent_changed')
        for key in ('request', 'state'):
            need(same(_pinned(evidence, receipt[key + '_pin'], document=True), receipt[key]), 'inputs_changed')
        identity = ('download', export_id)
    raw = _pinned(evidence, pin)
    native['_validate_media'](fmt, {'content-type': 'image/png' if fmt == 'png' else 'application/pdf'}, raw)
    return identity, raw


def _review(evidence, review, receipt, raw, plan, case, channel, bindings, candidate):
    """Check plot interiors separately from reviewer observations of labels and values."""
    pdf = channel.endswith('pdf')
    sheets = review['sheets']
    need(G._text(review['reviewer'], 256) and review['artifact_sha256'] == receipt['artifact']['sha256'] and
         review['candidate_sha256'] == receipt['candidate_sha256'] and review['channel'] == channel and
         review['case_id'] == case['id'] and review['page'] == plan['page'] and
         type(sheets) is list and 0 < len(sheets) <= 128 and
         type(review['sheet_count']) is int and len(sheets) == review['sheet_count'] and
         (pdf or len(sheets) == 1), 'review_binding')
    need(set(bindings) == set(plan['placements']), 'placement_coverage')
    expected = candidate['expected_state']['queryPresentations']['data']
    before = candidate['before']['state']['queryPresentations']['data']
    seen, blockers, rasters = set(), set(), set()
    for index, sheet in enumerate(sheets, 1):
        need(type(sheet['number']) is int and sheet['number'] == index and
             type(sheet['placements']) is dict and sheet['placements'], 'sheet_coverage')
        if pdf:
            need(sheet['pdf_sha256'] == review['artifact_sha256'], 'wrong_pdf')
            pixels = _pinned(evidence, sheet['raster'])
            need(sheet['raster']['sha256'] not in rasters, 'repeated_pdf_sheet')
            rasters.add(sheet['raster']['sha256'])
        else:
            pixels = raw
        image = _png()(pixels)
        crops = set()
        for instance, observation in sheet['placements'].items():
            need(instance in bindings and instance not in seen, 'duplicate_or_unknown_placement')
            seen.add(instance)
            key = bindings[instance]
            result = POLICY.review(expected[key], before.get(key))
            blockers.update(result['findings'])
            if any(observation.get(k) is not True for k in ('marks_visible', 'labels_readable', 'unclipped', 'no_error')):
                blockers.add('visual_review_failed')
            value = case['outputs'][plan['placements'][instance]]
            if isinstance(value, dict) and 'rows_sha256' in value:
                # Source parity covers the row digest. Check only observable totals or the row count here.
                value = value.get('totals') or value['count']
            if not same(observation['value'], value):
                blockers.add('known_value_differs')
            crop = observation['plot']
            if image.uniform(crop):
                blockers.add('blank_plot')
            need(tuple(crop) not in crops, 'reused_plot')
            crops.add(tuple(crop))
    need(seen == set(bindings), 'missing_placement')
    return sorted(blockers)


@lru_cache(maxsize=1)
def _png():
    return _load('dashboard_render').Png


def compare(project, channels, base, rows, evidence, frozen, artifacts, iteration, reviewer):
    report = {'channels': channels, 'checked': 0, 'findings': [], 'acceptance_authority': False}
    plan = base.get('dashboard_exports')
    if not channels or not plan:
        report['findings'].append({'kind': 'dashboard_delivery_pending' if not channels else
                                   'dashboard_export_plan_required', 'id': 'dashboard'})
        return report
    need('app' in project['surfaces'] or set(plan) == {view['id'] for view in base['views']},
         'all_dashboard_views_required')
    cases = {case['id']: case for case in base['cases']}
    need(sum(len(scope['cases']) for scope in plan.values()) * len(channels) <= 512,
         'split_large_export_scope')
    required = {(view, case, channel) for view, scope in plan.items()
                for case in scope['cases'] for channel in channels}
    need(type(rows) is list and len(rows) <= 512, 'rows')
    used, captures, candidates = set(), set(), {}
    for row in rows:
        need(type(row) is dict and set(row) == {'view_id', 'case_id', 'channel', 'receipt', 'review'}, 'row')
        view, case, channel = row['view_id'], row['case_id'], row['channel']
        need(all(type(k) is str for k in (view, case, channel)) and
             (view, case, channel) in required, 'unexpected_or_duplicate_review')
        required.remove((view, case, channel))
        scope = plan[view]
        receipt = evidence.capture(row['receipt'], document=True)
        review = evidence.capture(row['review'], document=True)
        try:
            if reviewer is not None:
                need(review['reviewer'] == reviewer, 'qa_reviewer_changed')
            identity = receipt['candidate_sha256']
            if identity not in candidates:
                candidates[identity] = _candidate(evidence, identity, project, channels, frozen, artifacts, iteration)
            candidate, pages = candidates[identity]
            doc = scope['document_id']
            need(not any(other != identity and saved[0]['target']['document_id'] == doc
                         for other, saved in candidates.items()), 'inconsistent_document')
            need(set(pages) == {item['page'] for item in plan.values() if item['document_id'] == doc},
                 'page_coverage')
            event, raw = _receipt(evidence, row['receipt'], receipt, candidate, channel, scope, cases[case])
            need(event not in used and row['review'] not in captures, 'reused_evidence')
            used.add(event)
            captures.add(row['review'])
            blockers = _review(evidence, review, receipt, raw, scope, cases[case], channel,
                               pages[scope['page']], candidate)
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError('dashboard_exports.invalid_evidence') from exc
        if blockers:
            report['findings'].append({'kind': 'dashboard_export_held', 'id': view, 'case_id': case,
                                       'channel': channel, 'blockers': blockers})
        report['checked'] += 1
    for view, case, channel in sorted(required):
        report['findings'].append({'kind': 'missing_dashboard_export', 'id': view,
                                   'case_id': case, 'channel': channel})
    return report
