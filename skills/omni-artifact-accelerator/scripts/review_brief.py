"""Read-only review packets for a new build. All observations belong to reviewers."""

# A return has no authority to submit a review, send a write or assert a live result.
MAX_ISSUES = 64
INVALID_INPUT = (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError)


def _consumers(manifest, helper):
    """Include every supplied query and its scenario dependants, even on an initial build."""
    if (manifest.get('kind') != 'native_data_consumers' or manifest.get('schema_version') != 1
            or type(manifest.get('consumers')) is not list or not 0 < len(manifest['consumers']) <= helper.MAX_CONSUMERS):
        raise ValueError('invalid consumer inventory')
    by_query, sources, scenarios = {}, set(), {}
    for row in manifest['consumers']:
        identity = row['id']
        if not helper.ID.fullmatch(identity) or identity in sources or identity in scenarios:
            raise ValueError('invalid consumer identifier')
        if row['mode'] == 'scenario':
            ids = row['base_consumer_ids']
            if not helper.strings(ids, helper.MAX_CONSUMERS):
                raise ValueError('missing consumer references')
            scenarios[identity] = set(ids)
            continue
        sources.add(identity)
        if row['mode'] == 'snapshot':
            continue
        if row['mode'] != 'live' or type(row['sources']) is not list or not 0 < len(row['sources']) <= 64:
            raise ValueError('missing query bindings')
        for item in row['sources']:
            key = item['query_key']
            if not helper.QUERY_ID.fullmatch(key) or (key not in by_query and len(by_query) >= 256):
                raise ValueError('invalid query key')
            by_query.setdefault(key, set()).add(identity)
    if any(not ids <= sources for ids in scenarios.values()):
        raise ValueError('unbound scenario')
    for consumers in by_query.values():
        consumers.update(name for name, bases in scenarios.items() if bases & consumers)
    return {key: sorted(values) for key, values in sorted(by_query.items())}


def _inventory(root, candidate, P):
    """Read the retained files, never the subsequently edited working copies."""
    paths = {p['path']: p for p in candidate['artifacts']}

    def frozen(path):
        value, raw = P.read_json(P.relative_file(root, path))
        P.need(P.digest(raw) == paths[path]['sha256'], 'stage_gate_artifact_changed')
        return value

    originals = {path: path for path in paths}
    envelope = 'evidence/candidate-history/' + candidate['iteration_id'] + '/candidate.json'
    if envelope in paths:
        record = frozen(envelope)
        originals = record['retained']
        P.need(record.get('kind') == 'analyst_candidate' and record['id'] == candidate['iteration_id']
               and type(originals) is dict and set(originals.values()) == set(paths) - {envelope}
               and record['artifacts'] == {key: paths[path]['sha256'] for key, path in originals.items()},
               'stage_gate_artifact_changed')
    outputs = [{'artifact': key, 'sha256': paths[path]['sha256']} for key, path in originals.items()]
    result = {'outputs': outputs, 'consumer_scope': 'all', 'query_consumers': {}}
    helper = P.routing_helper('native_data_consumers')
    if helper.MANIFEST in originals:
        try:
            manifest = frozen(originals[helper.MANIFEST])
            mapped = _consumers(manifest, helper)
            if mapped and len(P.canonical(mapped)) <= 32 * 1024:
                result.update(consumer_scope='all_declared', query_consumers=mapped)
        except INVALID_INPUT:
            pass  # Never narrow coverage based on an incomplete declaration.
    return result


def build(root, spec, candidate, P, outcomes, bases):
    brief = {'schema_version': 1, 'iteration_id': candidate['iteration_id'],
             'iteration_sha256': candidate['event_sha256'], 'candidate_sha256': candidate['candidate_sha256'],
             'hash_guide': 'Iteration identifies the frozen event. Candidate covers all files. Each output has its own byte hash.',
             'outcomes': list(outcomes), 'bases': list(bases),
             'instructions': ['Use independent review where required. Keep the four scope results separate.',
                              'Check all consumers of changed queries, including secondary views, controls, exports and claims. '
                              'When bindings are uncertain, inspect all surfaces.',
                              'For visual findings, retain the capture in private evidence before referencing it. '
                              'For interactions, record steps and results. A static capture alone cannot prove behavior.',
                              'For research claims, record checked primary sources and their URLs.'],
             'publication_authorized': False, **_inventory(root, candidate, P)}
    context = P.routing_helper('product_intent').experience_context(spec)
    if context is not None:
        rows, behaviors, _ = P.routing_helper('experience_review').coverage(root, spec, P)
        brief['fit_scopes'] = ['ui_ux', 'product_owner']
        brief['fit_assessments'] = ['matched', 'gap', 'unobserved']
        brief['interaction_journeys'] = sorted(key for key, kind in behaviors.items() if kind != 'single_view')
        brief['fit_template'] = {
            'schema_version': 1, 'kind': 'analyst_experience_fit', 'scope': None, 'basis': None,
            'reviewer': None, 'candidate_sha256': candidate['candidate_sha256'], 'context': context,
            'observations': [], 'journey_observations': [], 'rendered_quality': None,
            **{name: [{'id': key, 'assessment': None, 'candidate_locator': None,
                       'observation': None, 'evidence_paths': []} for key in sorted(keys)] for name, keys in rows.items()}}
    if 'fit_template' in brief and len(P.canonical(brief)) > P.PACKET_BYTES - 8192:
        # Preserve every row. A large project description is available by reference.
        brief['fit_template']['context'] = None
        brief['fit_context_sha256'] = P.digest(P.canonical(context))
        brief['instructions'].append('Use experience_context from the verified selected specification for the fit context. '
                                     'Check the supplied context hash before recording.')
    P.need(len(P.canonical(brief)) <= P.PACKET_BYTES - 8192, 'review_brief_requires_bounded_context')
    return brief


def _check_rows(root, spec, path, payload, candidate, P, issue):
    """Collect actionable row corrections together. The canonical fit validator still runs."""
    helper = P.routing_helper('experience_review')
    expected, _, _ = helper.coverage(root, spec, P)
    review = helper.read(root, path, P)[0]
    if review.get('candidate_sha256') != candidate['candidate_sha256']:
        issue('fit_candidate', 'review.candidate_sha256', 'Use the frozen artifact-set hash for this review.')
    valid = set()
    observations = review.get('observations')
    if type(observations) is list and len(observations) <= 64:
        for index, pin in enumerate(observations):
            try:
                raw = P.read_bytes(P.relative_file(root, pin['path']))
                P.need(bool(raw) and pin == {'path': pin['path'], 'sha256': P.digest(raw), 'bytes': len(raw)},
                       'observation_changed')
                valid.add(pin['path'])
            except INVALID_INPUT:
                issue('stale_observation', f'observations[{index}]', 'Restore this capture or record a fresh observation.')
    journeys = review.get('journey_observations', [])
    if type(journeys) is list and len(journeys) <= 128:
        for index, row in enumerate(journeys):
            paths = row.get('evidence_paths') if type(row) is dict else None
            if (type(paths) is not list or not paths or not all(type(p) is str and p in valid for p in paths)):
                issue('journey_evidence', f'journey_observations[{index}]',
                      'Record the steps performed and bind this journey to the evidence for those steps.')
    for key, required in expected.items():
        seen = set()
        rows = review.get(key)
        if type(rows) is not list or len(rows) > 128:
            issue('invalid_rows', key, 'Use the fit template for these rows.')
            continue
        for index, row in enumerate(rows):
            pos = f'{key}[{index}]'
            if (type(row) is not dict or type(row.get('id')) is not str
                    or row['id'] not in required or row['id'] in seen):
                issue('invalid_row', pos, 'Use one row per identifier from the fit template.')
                continue
            seen.add(row['id'])
            paths = row.get('evidence_paths')
            if (type(paths) is not list or not all(type(p) is str and p in valid for p in paths)
                    or (payload['basis'] != 'source' and row.get('assessment') == 'matched' and not paths)):
                issue('row_evidence', pos, 'Bind the row to an existing capture in observations.')
            if (row.get('assessment') not in ('matched', 'gap', 'unobserved')
                    or not helper.text(row.get('candidate_locator')) or not helper.text(row.get('observation'))):
                issue('row_details', pos, 'Supply an assessment, a location and the observed result.')
        for index, identity in enumerate(sorted(required)):
            if identity not in seen:
                issue('missing_row', f'fit_template.{key}[{index}]', 'Include this row from the fit template.')


def preflight(root, spec, report, request, P, S, fd):
    """Return bounded, non-sensitive feedback. No record, approval or side effect."""
    candidate = report['candidate']
    findings = []

    def issue(code, position, message):
        if len(findings) <= MAX_ISSUES:
            findings.append({'code': code, 'position': position, 'message': message})

    if type(request) is not dict or len(P.canonical(request)) > 64 * 1024:
        issue('invalid_request', 'review', 'Supply a single review object within the request limit.')
        request = {}
    if request.get('stage') != 'review' or set(request) - (S.EXTRA['review'] | {'stage', 'evidence'}):
        issue('invalid_fields', 'review', 'Use the fields from one review request.')
    payload = {k: v for k, v in request.items() if k != 'stage'}
    payload.setdefault('basis', 'source')
    for key, allowed in [('scope', S.REVIEW_SCOPES), ('basis', S.REVIEW_BASES), ('outcome', S.REVIEW_OUTCOMES)]:
        if payload.get(key) not in allowed:
            issue('invalid_' + key, key, 'Choose one of ' + ', '.join(allowed) + '.')
    for key, expected in [('iteration_sha256', candidate['event_sha256']), ('candidate_sha256', candidate['candidate_sha256'])]:
        if payload.get(key) != expected:
            issue('stale_binding', key, 'Use this hash from the current review request.')
    if not S._text(payload.get('reviewer')):
        issue('missing_reviewer', 'reviewer', 'Identify the actual reviewer.')
    has_fit = (payload.get('scope') in ('ui_ux', 'product_owner')
               and P.routing_helper('product_intent').experience_context(spec) is not None)
    if (has_fit or payload.get('scope') in ('qa', 'ui_ux')) and payload.get('reviewer') in candidate['builders']:
        issue('independent_review', 'reviewer', 'Assign this scope to an independent reviewer.')
    try:
        evidence = payload.get('evidence')
        P.need(type(evidence) is dict and set(evidence) == {'review'}, 'invalid_evidence')
        path = evidence['review']
        payload['evidence'] = {'review': S._pin(fd, path, P)}
    except INVALID_INPUT:
        issue('missing_evidence', 'evidence.review', 'Supply a nonempty private review file within the engagement.')
    else:
        if payload.get('scope') in S.REVIEW_SCOPES:
            try:
                S._review_followup(report['reviews'].get(payload['scope']), payload)
            except INVALID_INPUT:
                issue('followup', 'evidence.review', 'Use fresh evidence on the same basis. A requested change requires a revision.')
        if has_fit:
            try:
                _check_rows(root, spec, path, payload, candidate, P, issue)
                P.routing_helper('experience_review').fit(root, path, spec, candidate, payload, P)
            except INVALID_INPUT:
                issue('fit_contract', 'evidence.review', 'Check the fit template, reviewer identity, outcome and journey evidence.')
    return {'status': 'blocked' if findings else 'ready', 'findings': findings[:MAX_ISSUES],
            'more_findings': len(findings) > MAX_ISSUES, 'publication_authorized': False, 'recorded': False}
