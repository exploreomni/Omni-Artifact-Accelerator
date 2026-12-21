"""Inspect custom chart repairs offline or coordinate individually authorized actions through a trusted host."""
import argparse
from copy import deepcopy
from datetime import date
from difflib import unified_diff
import importlib.util
import json
import math
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent


def _module(name, directory=HERE):
    spec = importlib.util.spec_from_file_location('oaa_repair_' + name, directory / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


INV = _module('custom_chart_inventory')
VISUAL = _module('dashboard_visual_native', HERE.parents[1] / 'omni-bi-engineer/scripts')
digest = INV.digest
TARGET = ('origin', 'folder_id', 'document_id', 'owner_id')
PATTERNS = json.loads((HERE.parent / 'references/custom-chart-patch-patterns.json').read_text(encoding='utf8'))


class RepairError(ValueError):
    'Stable, non-sensitive diagnostic from a local guard.'


def need(condition, reason):
    if not condition:
        raise RepairError(reason)


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _identity(target):
    need(isinstance(target, dict) and all(_text(target.get(k)) for k in TARGET), 'qualified_document_target_required')
    origin = urlsplit(target['origin'])
    need(origin.scheme == 'https' and origin.netloc and not origin.username and not origin.password
         and not (origin.path or origin.query or origin.fragment), 'qualified_https_origin_required')
    return {k: target[k] for k in TARGET}


def _nav(url, origin, draft_id):
    if not _text(url) or not origin:
        return None
    parts = urlsplit(url)
    return url if parts.scheme == 'https' and parts.netloc == urlsplit(origin).netloc and (
        parts.path == '/dashboards/' + draft_id or parts.path == '/w/' + draft_id) and not (
        parts.username or parts.password or parts.query or parts.fragment) else None


def draft_status(drafts, *, document_id, origin=None, looker=False):
    """Inspect a complete native list for this parent. A development-branch draft does not own main."""
    need(isinstance(drafts, list) and len(drafts) <= 10000, 'complete_native_draft_list_required')
    main, seen = [], set()
    for row in drafts:
        need(isinstance(row, dict) and row.get('publishedIdentifier') == document_id and
             _text(row.get('identifier')) and row['identifier'] not in seen and 'branch' in row
             and row.get('status') == 'active', 'unqualified_native_draft_identity')
        seen.add(row['identifier'])
        branch = row['branch']
        if branch is not None:
            need(isinstance(branch, dict) and _text(branch.get('id')), 'unknown_draft_branch')
            continue
        draft_id = row['identifier']
        url = _nav(row.get('url'), origin, draft_id)
        if looker and not re.fullmatch(r'[A-Za-z0-9_-]+', draft_id):
            url = None
        elif looker and not url and origin:
            path = '/w/' if row.get('hasDashboard') is False else '/dashboards/'
            url = _nav(origin + path + draft_id, origin, draft_id)
        main.append({'draft_id': draft_id, 'created_by': row.get('createdBy'),
                     'last_edited_by': row.get('lastEditedBy'), 'ui_url': url})
        if looker:
            main[-1]['owner_check'] = 'Confirm the owner in the draft banner before requesting approval.'
    return {'status': 'blocked_by_draft' if main else 'clear', 'document_id': document_id, 'drafts': main}


class DraftConflict(ValueError):
    """A definite conflict with a draft. Unknown transport outcomes need independent reconciliation."""
    def __init__(self, report):
        self.report = report
        super().__init__('active_main_draft_conflict')

    @classmethod
    def from_409(cls, host, target, *, looker=False):
        try:
            report = draft_status(host.list_drafts(target), document_id=target['document_id'],
                                  origin=target['origin'], looker=looker)
        except (ValueError, KeyError, TypeError, OSError):
            report = {'document_id': target['document_id'], 'drafts': []}
        return cls({**report, 'status': 'blocked_by_draft', 'http_status': 409,
                    'identity_unresolved': not bool(report['drafts'])})


def require_no_main_draft(host, target, *, authorized_draft=None, looker=False):
    """A qualified host can bind its own existing named draft to the exact approved publication."""
    report = draft_status(host.list_drafts(target), document_id=target['document_id'], origin=target['origin'],
                          looker=looker)
    if report['drafts']:
        if (isinstance(authorized_draft, dict) and len(report['drafts']) == 1
                and report['drafts'][0]['draft_id'] == authorized_draft.get('draft_id')
                and _text(authorized_draft.get('operation_sha256'))):
            draft_id = authorized_draft['draft_id']
            observed = host.read_draft(target, draft_id)
            _state(observed, target, 'draft', draft_id)
            if (digest(observed) == authorized_draft.get('snapshot_sha256') and
                    host.verify_authorized_main_draft(target, deepcopy(authorized_draft)) is True):
                return {**report, 'status': 'authorized_named_draft'}
        raise DraftConflict(report)
    return report


def _state(snapshot, target, phase='published', draft_id=None):
    need(snapshot.get('phase') == phase and _identity(snapshot.get('target')) == _identity(target) and
         _text(snapshot['target'].get('revision')), 'qualified_current_state_required')
    if draft_id is not None:
        need(snapshot.get('draft_id') == draft_id, 'named_draft_readback_required')
    state = snapshot.get('state')
    need(isinstance(state, dict) and isinstance(state.get('queryPresentations', {}).get('data'), dict),
         'complete_document_content_required')
    return state


def _value(obj, path):
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return None
        obj = obj[key]
    return obj


def _calculations(spec):
    """Only look inside a Vega-Lite view or nested view's transform.calculate; never edit arbitrary JSON strings."""
    for transform in spec.get('transform', []) if isinstance(spec.get('transform'), list) else []:
        if isinstance(transform, dict) and isinstance(transform.get('calculate'), str):
            yield transform
    for key in ('layer', 'concat', 'hconcat', 'vconcat', 'spec'):
        children = spec.get(key)
        for child in children if isinstance(children, list) else [children]:
            if isinstance(child, dict):
                yield from _calculations(child)


def _spec(value):
    return isinstance(value, dict) and any(k in value for k in ('mark', 'layer', 'concat', 'hconcat', 'vconcat', 'facet', 'repeat'))


def _axis_offset(spec, field, rule, rules):
    """Only remove the compensation from a uniquely identified calendar-date axis."""
    candidates = []
    # Token boundaries and format literals must survive whitespace differences.
    def canonical(expr):
        return re.findall(r'"[^"]*"|\w+|\S',expr)
    for path, value in rules.walk(spec):
        if (len(path) >= 4 and path[-4] == 'encoding' and path[-3] in ('x','y') and
                all(k in ('layer','concat','hconcat','vconcat','spec') or k.isdigit() for k in path[:-4]) and
                path[-2:] == ('axis','labelExpr') and isinstance(value,str) and
                len(value) < 1024 and
                canonical(value) in (canonical(rule['match']),canonical(rule['replacement']))):
            candidates.append((path,value))
    if len(candidates) != 1:
        return 'skipped', 'zero_or_ambiguous_matches', None
    path, before = candidates[0]
    view = spec
    for key in path[:-4]:
        view = view[int(key)] if isinstance(view,list) else view[key]
    axis = view['encoding'][path[-3]]
    name = axis.get('field')
    scale = axis.get('scale',{})
    if (not isinstance(name,str) or axis.get('type') != 'temporal' or 'timeUnit' in axis or
            'aggregate' in axis or not isinstance(scale,dict) or scale.get('type','time') != 'time'):
        return 'skipped', 'calendar_axis_binding_required', None
    expression = rules.vega_local_date(rules.datum(field))
    transforms = view.get('transform',[])
    if not isinstance(transforms,list):
        return 'skipped', 'calendar_axis_binding_required', None
    definitions = [t for t in transforms if isinstance(t,dict) and t.get('as') == name]
    normalized = len(definitions)==1 and definitions[0].get('calculate') == expression
    if canonical(before) == canonical(rule['replacement']):
        return ('already_patched', None, None) if normalized else ('skipped','calendar_axis_binding_required',None)
    diff = {'old':before, 'new':rule['replacement'], 'matches':1, 'path':list(path)}
    if not normalized:
        if view is not spec or transforms or name.replace('\\.', '.') != field:
            return 'skipped', 'calendar_axis_binding_required', None
        alias = 'oaa_calendar_' + digest(field)[:12]
        if any(value == alias for _, value in rules.walk(spec)):
            return 'skipped', 'calendar_alias_collision', None
        step = {'calculate':expression,'as':alias}
        view['transform'] = [step]
        axis['field'] = alias
        axis.setdefault('title',field)
        diff['normalization'] = {'transform':step,'channel':path[-3],'old_field':name,'new_field':alias,
                                 'title':axis['title']}
    axis['axis']['labelExpr'] = rule['replacement']
    return 'proposed', None, diff


def _repair(tile, request, *, looker=False):
    name = request.get('rule')
    custom = PATTERNS['looker_rules'].get(name) if looker else None
    rule = custom or PATTERNS['rules'].get(name)
    field = request.get('field')
    if not rule or not _text(field) or request.get('field_type') != 'DATE':
        return 'skipped', 'reviewed_rule_and_date_metadata_required', None
    if looker:
        query = tile.get('query')
        fields = query.get('fields') if isinstance(query,dict) else None
        if not isinstance(fields,list) or field not in fields:
            return 'skipped', 'calendar_field_missing_from_saved_query', None
    kind, _ = INV.presentation(tile)
    if rule['renderer'] != kind:
        return 'skipped', 'renderer_differs', None
    outer = tile['visConfig']
    inner = outer.get('visConfig', outer)
    config = inner.get('config', inner)
    module = kind == 'omni-custom-vis'
    locations = [p for p in rule['paths'] if (isinstance(_value(config, p), str)
                 if module else _spec(_value(config, p)))]
    if len(locations) != 1:
        return 'skipped', 'unqualified_code_location', None
    path = locations[0]
    code = _value(config, path)
    quoted = json.dumps(field, ensure_ascii=True)
    raw = ('r' if module else 'datum') + '[' + quoted + ']'
    before = rule['match'].replace('FIELD', quoted)
    rules = INV.rules()
    def lint_passes():
        options = {'looker':True} if looker else {}
        return rules.lint_chart(kind, config, {field:'DATE'}, **options)['status'] == 'safe'
    if name == 'vega-calendar-axis-offset':
        outcome = _axis_offset(code,field,rule,rules)
        if outcome[2] and outcome[2].get('normalization',{}).get('new_field') in fields:
            return 'skipped', 'calendar_alias_collision', None
        if outcome[0] != 'skipped' and not lint_passes():
            return 'skipped', 'date_postcondition_unverified', None
        return outcome
    replacement = rule['replacement']
    if custom:
        need(module and replacement.startswith('oaaCalendarDate('), 'unsupported_repair_implementation')
        after = replacement.replace('FIELD',quoted)
    else:
        need(replacement == ('oaaCalendarDate' if module else 'vega_local_date'), 'unsupported_repair_implementation')
        after = replacement + '(' + raw + ')' if module else rules.vega_local_date(raw)
    helpers = rules.JS_HELPERS.strip()
    add_helpers = False
    if module:
        other = code.replace(helpers, '', 1)
        # Keep source-only matching out of template literals, block comments and escaped-line strings.
        if '`' in other or '/*' in other or any(line.endswith(chr(92)) for line in other.splitlines()):
            return 'skipped', 'ambiguous_module_text', None
        if any(('function ' + key) in other or ('const ' + key) in other or ('let ' + key) in other
               for key in ('oaaCalendarDate', 'oaaTimestamp', 'oaaTimestampLabel')):
            return 'skipped', 'helper_name_collision', None
        add_helpers = helpers not in code
        if add_helpers and any(key in code for key in ('oaaCalendarDate', 'oaaTimestamp')):
            return 'skipped', 'unverified_existing_helper', None
    # Exact expression matching in Vega; in modules only replace a whole, qualified assignment line.
    if module:
        lines = code.splitlines(keepends=True)
        if looker:
            def assignments(expression):
                pattern = re.compile(r'(const[ \t]+[A-Za-z_$][\w$]*[ \t]*=[ \t]*)' + re.escape(expression) + ';')
                return [(i,m[1]) for i,line in enumerate(lines) if (m:=pattern.fullmatch(line.strip()))]
            found = assignments(before)
            unsafe = [i for i,_ in found]
            fixed_count = len(assignments(after))
            if found:
                prefix = found[0][1]
                before, after = prefix + before + ';', prefix + after + ';'
        else:
            before, after = 'const d = ' + before + ';', 'const d = ' + after + ';'
            unsafe = [i for i, line in enumerate(lines) if line.strip() == before]
            fixed_count = sum(line.strip() == after for line in lines)
    else:
        items = list(_calculations(code))
        unsafe = [i for i, item in enumerate(items) if item['calculate'] == before]
        fixed_count = sum(item['calculate'] == after for item in items)
    if not unsafe and fixed_count == 1:
        return ('already_patched', None, None) if lint_passes() else ('skipped', 'date_postcondition_unverified', None)
    if len(unsafe) != 1 or fixed_count:
        return 'skipped', 'zero_or_ambiguous_matches', None
    if module:
        index = unsafe[0]
        lines[index] = lines[index].replace(before, after)
        _value(config, path[:-1])[path[-1]] = ''.join(lines) + ('\n' + helpers + '\n' if add_helpers else '')
    else:
        items[unsafe[0]]['calculate'] = after
    if not lint_passes():
        return 'skipped', 'date_postcondition_unverified', None
    return 'proposed', None, {'old': before, 'new': after, 'matches': 1,
                              'appended_helpers': helpers if add_helpers else None}


def looker_repair_requests(tile_key, tile, field):
    """Suggest only a single, lint-checked repair. Never execute or return the source module."""
    if not _text(tile_key) or not isinstance(tile,dict) or not _text(field):
        return []
    candidates = []
    renderer, _ = INV.presentation(tile)
    for name,rule in {**PATTERNS['rules'], **PATTERNS['looker_rules']}.items():
        if rule['renderer'] != renderer:
            continue
        request = {'tile_key':tile_key, 'field':field, 'field_type':'DATE', 'rule':name}
        if _repair(deepcopy(tile), request, looker=True)[0] == 'proposed':
            candidates.append({**request, 'before_sha256':digest(tile)})
    return candidates if len(candidates) == 1 else []


def dry_run(published, requests, *, looker=False):
    need(type(looker) is bool, 'explicit_migration_context_required')
    if looker and 'source' in published:
        source = published['source']
        need(isinstance(source,dict) and str(source.get('platform','looker')).strip().lower()=='looker',
             'conflicting_migration_source')
    target = _identity(published['target'])
    state = _state(published, target)
    need(isinstance(requests, list) and 0 < len(requests) <= 256, 'bounded_nonempty_repair_requests_required')
    originals = state['queryPresentations']['data']
    patches, rows, seen = {}, [], set()
    for req in requests:
        key = req.get('tile_key')
        need(_text(key) and key not in seen, 'unique_presentation_key_required')
        seen.add(key)
        original = originals.get(key)
        # The folder audit fingerprints the exact v2 GET. A scoped transport also
        # supplies a comparable write shape which omits server-owned metadata.
        source_tile = original
        if looker and 'raw' in published and original is not None:
            source_tile = published['raw']['queryPresentations']['data'][key]
            need(digest(VISUAL.write_shape(source_tile))==digest(original), 'inconsistent_published_tile')
        tile = deepcopy(original)
        if not isinstance(tile, dict):
            status, reason, diff = 'skipped', 'missing_tile', None
        else:
            status, reason, diff = _repair(tile, req, looker=looker)
            if looker and diff and 'before_sha256' in req and req['before_sha256'] != digest(source_tile):
                status, reason, diff = 'skipped','tile_changed_since_inventory',None
        if diff:
            patches[key] = VISUAL.write_shape(tile)
        rows.append({'tile_key': key, 'field': req.get('field'), 'rule': req.get('rule'), 'status': status,
                     'reason': reason, 'diff': diff, 'before_sha256': digest(source_tile),
                     'after_sha256': digest(tile if diff else source_tile), 'owner_note': (
                         'Proposed change to ' + key + ' in ' + target['document_id'] + '\n' +
                         '\n'.join(unified_diff([diff['old']], [diff['new']], fromfile='published',
                                                tofile='proposed', lineterm='')) +
                         ('\nAppend module helpers:\n' + diff['appended_helpers'] if diff.get('appended_helpers') else '')) if diff else None})
        if looker and diff:
            note = rows[-1]
            note['tile_owner'] = (published.get('tile_owners') or {}).get(key)
            if diff.get('normalization'):
                note['owner_note'] += '\nNormalize the calendar axis\n' + json.dumps(diff['normalization'],sort_keys=True)
    need(len(patches) <= 48, 'native_presentation_patch_limit')
    return {'target': target, 'revision': published['target']['revision'], 'before_sha256': digest(state),
            'registry_version': PATTERNS['version'], 'rows': rows,
            **({'looker_registry_version':PATTERNS['looker_version']} if looker else {}),
            'untargeted_tiles': [{'tile_key': k, 'status': 'skipped', 'reason': 'outside_requested_scope'}
                                 for k in sorted(originals.keys() - seen)], 'payload':
            {'queryPresentations': {'data': patches}} if patches else {}, 'writes': 0}


def _tile_matches(before, expected_write, observed, same_document=True):
    if not isinstance(observed, dict):
        return False
    if (same_document and before.get('model_extension_id') is not None and 'model_extension_id' in observed and
            digest(before['model_extension_id']) != digest(observed['model_extension_id'])):
        return False
    return digest(VISUAL.write_shape(observed)) == digest(expected_write)


def _matches_patch(before, payload, observed, same_document=True):
    # Only allow v2 GET/PATCH representation differences on replaced presentation keys.
    actual = deepcopy(observed)
    expected = deepcopy(before)
    for key, write in payload['queryPresentations']['data'].items():
        seen = actual['queryPresentations']['data'].get(key)
        if not _tile_matches(before['queryPresentations']['data'][key], write, seen, same_document):
            return False
        expected['queryPresentations']['data'][key] = write
        actual['queryPresentations']['data'][key] = VISUAL.write_shape(seen)
    return digest(expected) == digest(actual)


def changes(left, right):
    a = left['queryPresentations']['data']
    b = right['queryPresentations']['data']
    tiles = [k for k in sorted(a.keys() | b.keys()) if digest([k in a, a.get(k)]) != digest([k in b, b.get(k)])]
    def rest(obj):
        return {**obj, 'queryPresentations': {k: v for k, v in obj['queryPresentations'].items() if k != 'data'}}
    x, y = rest(left), rest(right)
    sections = [k for k in sorted(x.keys() | y.keys()) if digest([k in x, x.get(k)]) != digest([k in y, y.get(k)])]
    return {'status': 'changed' if tiles or sections else 'no_changes', 'tiles': tiles, 'sections': sections}


def looker_repair_session(project, operator, target, copy_target=None):
    """Bind a Looker dashboard repair to a trusted session, never a project-supplied transport."""
    need(INV.looker_migration(project), 'looker_dashboard_migration_required')
    host = _module('looker_chart_transport').LookerChartTransport(
        operator, _identity(target), _identity(copy_target) if copy_target is not None else None, VISUAL.write_shape,
        digest, lambda *args: _module('looker_workbook_audit').recheck_publication(*args))
    return RepairWorkflow(host, looker=True)


class RepairWorkflow:
    """In-process adapter for a qualified host. No network transports or approval files in this package.

    The host supplies complete content snapshots with server identity metadata in 'target' and the
    complete comparable document content in 'state'. It must enforce exclusive_edit across actors
    (or a qualified conditional write), exact named-draft publication, private write-once evidence,
    independent native observations, existing release gates for the exact change, named scoped approval,
    and durable reserve_once across processes. Host observations must be independently captured.
    A transport failure after reservation requires reconciliation. Do not retry an uncertain write.
    """

    def __init__(self, host, *, looker=False):
        need(type(looker) is bool, 'explicit_migration_context_required')
        self.host = host
        self.looker = looker
        self.scoped_transport = looker and getattr(host, 'requires_verified_cleanup', False) is True
        self.mode = host.operator.mode if self.scoped_transport else None

    def _drafts(self, target):
        return draft_status(self.host.list_drafts(target), document_id=target['document_id'],
                            origin=target['origin'], looker=self.looker)

    def _save(self, kind, data):
        value = {'kind': kind, 'data': deepcopy(data)}
        if self.scoped_transport:
            value['transport_mode'] = self.mode
        ref = self.host.save_private(value)
        need(_text(ref) and digest(self.host.load_private(ref)) == digest(value), 'durable_private_snapshot_required')
        return ref

    def _load(self, ref, kind):
        value = self.host.load_private(ref)
        need(value['kind'] == kind, 'wrong_private_evidence_type')
        need(value.get('transport_mode') == self.mode, 'wrong_transport_mode')
        return deepcopy(value['data'])

    def _current(self, target):
        snapshot = self.host.read_published(target)
        _state(snapshot, target)
        return snapshot

    def _approve(self, action, target, binding):
        operation = {'action': action, 'target': _identity(target), **binding}
        if self.scoped_transport:
            operation['transport_mode'] = self.mode
        if self.looker:
            operation['migration_source'] = 'looker'
        approval = self.host.authorize(deepcopy(operation))
        need(isinstance(approval, dict) and approval.get('authorized') is True
             and approval.get('binding_sha256') == digest(operation) and _text(approval.get('approver'))
             and _text(approval.get('reference')), 'named_exact_operation_approval_required')
        return operation, approval

    def _reserve(self, operation, approval):
        need(self.host.reserve_once(digest(operation), deepcopy(operation), deepcopy(approval)) is True,
             'reconciliation_required')

    def inspect_draft(self, target, draft_id):
        current = self._current(target)
        report = self._drafts(target)
        need([r['draft_id'] for r in report['drafts']] == [draft_id], 'named_current_main_draft_required')
        draft = self.host.read_draft(target, draft_id)
        state = _state(draft, target, 'draft', draft_id)
        evidence = {'published': current, 'draft': draft, 'draft_id': draft_id,
                    'metadata': report['drafts'][0], 'comparison': changes(current['state'], state)}
        return {'archive_snapshot': self._save('draft_review', evidence), 'comparison': evidence['comparison'],
                'draft': evidence['metadata']}

    def archive_reviewed_draft(self, ref):
        evidence = self._load(ref, 'draft_review')
        target = _identity(evidence['published']['target'])
        draft_id = evidence['draft_id']
        if self.looker:
            need(evidence['comparison']['status'] == 'no_changes', 'draft_has_changes')
        operation, approval = self._approve('archive_draft', target, {
            **({'draft_sha256':digest(evidence['draft']), 'published_sha256':digest(evidence['published'])}
               if self.scoped_transport else {}),
            'draft_id': draft_id, 'snapshot_sha256': digest(evidence), 'comparison': evidence['comparison']})
        with self.host.exclusive_edit(target):
            need(digest(self._current(target)) == digest(evidence['published']), 'published_changed_after_review')
            report = self._drafts(target)
            need(report['drafts'] == [evidence['metadata']] and digest(self.host.read_draft(target, draft_id)) == digest(evidence['draft']),
                 'draft_changed_after_review')
            if self.looker and not self.scoped_transport:
                confirm = getattr(self.host,'confirm_draft_owner',None)
                need(callable(confirm) and confirm(deepcopy(operation),deepcopy(approval)) is True,
                     'verified_draft_owner_required')
            self._reserve(operation, approval)
            self.host.archive_main_draft(target, draft_id)
            require_no_main_draft(self.host, target, looker=self.looker)
            need(digest(self._current(target)) == digest(evidence['published']), 'published_changed_during_archive')
        return self._save('draft_archived', {'review': ref, 'operation': operation, 'approval': approval})

    def _check_types(self, target, snapshot, requests):
        rules = INV.rules()
        for req in requests:
            field = self.host.field_type(target, snapshot['target']['revision'], req['tile_key'], req['field'])
            if self.looker:
                field = rules.looker_rules().typed_fields({req['field']:field}, rules.field_type)[req['field']]
            need(rules.field_type(field) == 'date' and req.get('field_type') == 'DATE',
                 'independent_calendar_field_binding_required')

    def _check_samples(self, target, rows, samples):
        keys = {row['tile_key'] for row in rows if row['status'] == 'proposed'}
        need(keys and set(samples) == keys, 'known_row_required_for_each_repaired_tile')
        for key in keys:
            expected = samples[key]
            need(isinstance(expected, dict) and _text(expected.get('date')) and
                 date.fromisoformat(expected['date']).isoformat() == expected['date'] and
                 type(expected.get('value')) in (int, float) and math.isfinite(expected['value'])
                 and _text(expected.get('reference')) and _text(expected.get('zone')), 'independent_sample_required')
            row = self.host.read_known_row(target, key, expected['reference'])
            need(digest(row) == digest({'date': expected['date'], 'value': expected['value']}),
                 'independent_known_row_changed')

    def _verify_render(self, target, snapshot, rows, context, samples):
        need(digest(self.host.effective_context(target)) == digest(context), 'model_topic_or_effective_data_scope_changed')
        self._check_samples(target, rows, samples)
        for key, expected in samples.items():
            result = self.host.observe_saved_query_and_render(target, key, expected['reference'], expected['zone'])
            tile = snapshot['state']['queryPresentations']['data'][key]
            need(result.get('target') == snapshot['target'] and result.get('tile_key') == key and
                 result.get('saved_query_sha256') == digest(tile['query']) and result.get('zone') == expected['zone']
                 and _text(result.get('evidence')) and result.get('row_reference') == expected['reference'],
                 'fresh_saved_query_and_native_observation_required')
            point = {'date': expected['date'], 'value': expected['value']}
            need(all(digest(result.get(k)) == digest(point) for k in ('query_row', 'rendered_mark', 'tooltip')),
                 'independent_known_row_render_mismatch')

    def rehearse(self, target, requests, copy_target, samples):
        progress = {}
        try:
            return self._rehearse(target, requests, copy_target, samples, progress)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            if 'copy_intent' not in progress:
                raise
            # A create may have succeeded even if its response or readback was lost.
            # Never retry creation or assume a document at this address belongs to us.
            report = {**progress, 'status':'copy_reconciliation_required', 'cleanup':'pending',
                      'error_type':type(exc).__name__}
            report['receipt'] = self._save('repair_copy_interrupted', report)
            return report

    def _rehearse(self, target, requests, copy_target, samples, progress):
        target, copy_target = _identity(target), _identity(copy_target)
        need(target['origin'] == copy_target['origin'] and target['document_id'] != copy_target['document_id'],
             'distinct_target_copy_required')
        original = self._current(target)
        require_no_main_draft(self.host, target, looker=self.looker)
        if self.looker:
            need(re.fullmatch('zz-[A-Za-z0-9_-]+', copy_target['document_id']), 'temporary_copy_identifier_required')
        self._check_types(target, original, requests)
        plan = dry_run(original, requests, looker=self.looker)
        need(plan['payload'] and all(row['status'] != 'skipped' for row in plan['rows']), 'resolve_skipped_tiles_first')
        expected = self._with_patch(original['state'], plan['payload'])
        context = self.host.effective_context(target)
        need(isinstance(context, dict) and all(_text(context.get(k)) for k in ('model', 'topic_scope_sha256',
             'access_scope_sha256')), 'qualified_model_topic_access_scope_required')
        self._check_samples(target, plan['rows'], samples)
        backup = self._save('repair_source', original)
        details = {}
        if self.looker:
            # The folder on the target identifies the independently checked private readback.
            # The host creates the copy without sending any folder in the creation request.
            details = {'omit_folder':True, 'owner_notes':[
                {k:row[k] for k in ('tile_key','tile_owner','owner_note')} for row in plan['rows'] if row['diff']]}
        operation, approval = self._approve('create_rehearsal_copy', copy_target, {
            'source': target, 'source_revision': plan['revision'], 'source_sha256': plan['before_sha256'],
            'payload_sha256': digest(plan['payload']), 'known_rows_sha256': digest(samples), **details})
        with self.host.exclusive_edit(copy_target):
            need(self.host.verify_private_destination(copy_target) is True and self.host.absent(copy_target) is True,
                 'verified_new_private_destination_required')
            need(digest(self._current(target)) == digest(original), 'source_changed_before_rehearsal')
            self._reserve(operation, approval)
            if self.looker:
                progress['copy_intent'] = self._save('repair_copy_intent', {
                    'operation':operation, 'approval':approval, 'source':backup, 'payload':plan['payload']})
            # The destination and ACL must be verified even when creation publishes immediately.
            self.host.create_private_copy(copy_target, deepcopy(expected), target, operation)
            actual = self._current(copy_target)
            created = self._save('created_repair_copy', {'target': copy_target, 'origin': target,
                'creation': digest(operation), 'approval': approval, 'readback': actual})
            progress['copy_evidence'] = created
            if self.host.verify_private_copy(copy_target, digest(operation)) is not True:
                return {'status': 'copy_privacy_unverified', 'copy_evidence': created}
            if not _matches_patch(original['state'], plan['payload'], actual['state'], same_document=False):
                return {'status': 'copy_readback_mismatch', 'copy_evidence': created}
            try:
                self._verify_render(copy_target, actual, plan['rows'], context, samples)
            except (ValueError, TypeError, KeyError, OSError):
                return {'status': 'copy_observation_held', 'copy_evidence': created}
        rehearsal = self._save('verified_rehearsal', {'copy': created, 'source': backup, 'requests': requests,
            'plan': plan, 'samples': samples, 'context': context})
        return {'status': 'rehearsed', 'rehearsal': rehearsal, 'copy_evidence': created}

    def reconcile_copy(self, intent_ref):
        """Recover a cleanup reference only after independently verifying the exact private copy."""
        need(self.looker, 'looker_repair_intent_required')
        intent = self._load(intent_ref,'repair_copy_intent')
        operation = intent['operation']
        target = _identity(operation['target'])
        source = self._load(intent['source'], 'repair_source')
        creation = digest(operation)
        need(operation['action']=='create_rehearsal_copy' and operation.get('migration_source')=='looker'
             and operation['source']==_identity(source['target']) and digest(source['state'])==operation['source_sha256']
             and digest(intent['payload'])==operation['payload_sha256']
             and intent['approval']['binding_sha256']==creation, 'repair_copy_intent_mismatch')
        with self.host.exclusive_edit(target):
            need(self.host.verify_private_copy(target, creation) is True, 'rehearsal_copy_ownership_unverified')
            actual = self._current(target)
            need(_matches_patch(source['state'], intent['payload'], actual['state'], same_document=False),
                 'rehearsal_copy_changed')
            return self._save('created_repair_copy', {'target':target,'origin':operation['source'],
                'creation':creation,'approval':intent['approval'],'readback':actual})

    @staticmethod
    def _with_patch(state, patch):
        proposed = deepcopy(state)
        proposed['queryPresentations']['data'].update(deepcopy(patch['queryPresentations']['data']))
        return proposed

    def _apply(self, target, baseline, payload, action, binding, *, rehearsal=None):
        expected = self._with_patch(baseline['state'], payload)
        operation, approval = self._approve(action, target, {
            'baseline_revision': baseline['target']['revision'], 'baseline_sha256': digest(baseline['state']),
            'payload_sha256': digest(payload), 'expected_sha256': digest(expected), **binding})
        with self.host.exclusive_edit(target):
            require_no_main_draft(self.host, target, looker=self.looker)
            need(digest(self._current(target)) == digest(baseline), 'target_changed_after_approval')
            if self.looker and rehearsal:
                need(digest(self.host.effective_context(target)) == digest(rehearsal['context']),
                     'model_topic_or_effective_data_scope_changed')
                self._check_types(target, baseline, rehearsal['requests'])
                self._check_samples(target, rehearsal['plan']['rows'], rehearsal['samples'])
            self._reserve(operation, approval)
            staged = self.host.stage_new_main_draft(target, deepcopy(payload), digest(baseline['state']))
            need(_text(staged) and staged != target['document_id'], 'created_draft_identity_required')
            report = self._drafts(target)
            need([r['draft_id'] for r in report['drafts']] == [staged], 'new_main_draft_changed')
            readback = self.host.read_draft(target, staged)
            need(_matches_patch(baseline['state'], payload, _state(readback, target, 'draft', staged)),
                 'staged_readback_differs_outside_repair')
            need(digest(self._current(target)) == digest(baseline), 'published_changed_before_publish')
            self.host.publish_exact_main(target, staged, operation, digest(readback))
            actual = self._current(target)
            require_no_main_draft(self.host, target, looker=self.looker)
            completed = self._save('repair_write_result', {'baseline': baseline, 'readback': actual,
                'payload': payload, 'operation': operation, 'approval': approval})
            review = {}
            if self.scoped_transport:
                try:
                    check = self.host.recheck_workbook(baseline,actual)
                    review['workbook_review'] = self._save('repair_workbook_review', check)
                    review['workbook_status'] = check['status']
                except (ValueError, TypeError, KeyError, OSError, AttributeError):
                    review['workbook_status'] = 'held'
                if review['workbook_status'] != 'verified':
                    return {'status':'workbook_review_held', 'write_evidence':completed, 'actual':actual, **review}
            return {'status': 'verified_readback' if _matches_patch(baseline['state'], payload, actual['state'])
                    else 'readback_mismatch',
                    'write_evidence': completed, 'actual': actual, **review}

    def publish_rehearsed(self, rehearsal_ref, *, cleanup_ref=None):
        rehearsal = self._load(rehearsal_ref, 'verified_rehearsal')
        source = self._load(rehearsal['source'], 'repair_source')
        target = _identity(source['target'])
        baseline = self._current(target)
        need(digest(baseline) == digest(source), 'source_changed_since_rehearsal')
        self._check_types(target, baseline, rehearsal['requests'])
        plan = dry_run(baseline, rehearsal['requests'], looker=self.looker)
        need(digest(plan) == digest(rehearsal['plan']) and digest(self.host.effective_context(target)) == digest(rehearsal['context']),
             'qualified_plan_or_access_changed')
        binding = {'rehearsal_sha256': digest(rehearsal),
                   'tiles': [{k: row[k] for k in ('tile_key', 'before_sha256', 'after_sha256', 'diff')}
                             for row in plan['rows'] if row['status'] == 'proposed']}
        if self.looker:
            copy = self._load(rehearsal['copy'], 'created_repair_copy')
            need(copy['origin']==target, 'rehearsal_copy_changed')
            if self.scoped_transport:
                need(_text(cleanup_ref), 'verified_copy_cleanup_required')
                cleanup = self._load(cleanup_ref, 'copy_cleanup')
                op = cleanup['operation']
                need(cleanup['copy']==rehearsal['copy'] and op['target']==copy['target']
                     and op['action']=='delete_rehearsal_copy' and op['creation']==copy['creation']
                     and op['expected_sha256']==digest(copy['readback'])
                     and cleanup['approval']['binding_sha256']==digest(op)
                     and self.host.absent(copy['target']) is True, 'verified_copy_cleanup_required')
                binding['cleanup_sha256'] = digest(cleanup)
            else:
                need(self.host.verify_private_copy(copy['target'],copy['creation']) is True
                     and digest(self._current(copy['target'])) == digest(copy['readback']), 'rehearsal_copy_changed')
        outcome = self._apply(target, baseline, plan['payload'], 'publish_chart_repair', binding, rehearsal=rehearsal)
        actual = outcome.pop('actual')
        if outcome['status'] == 'verified_readback':
            try:
                self._verify_render(target, actual, plan['rows'], rehearsal['context'], rehearsal['samples'])
                outcome['status'] = 'verified'
            except (ValueError, KeyError, TypeError, OSError):
                outcome['status'] = 'live_observation_held'
        return outcome

    def rollback(self, write_ref):
        write = self._load(write_ref, 'repair_write_result')
        need(write['operation']['action'] == 'publish_chart_repair', 'repair_write_required')
        source = write['baseline']
        target = _identity(source['target'])
        current = self._current(target)
        before = source['state']['queryPresentations']['data']
        live = current['state']['queryPresentations']['data']
        replacements = write['payload']['queryPresentations']['data']
        need(all(_tile_matches(before[k], v, live.get(k)) for k, v in replacements.items()),
             'intervening_tile_edit_requires_owner_review')
        patch = {'queryPresentations': {'data': {k: VISUAL.write_shape(before[k]) for k in replacements}}}
        outcome = self._apply(target, current, patch, 'restore_repaired_tiles', {'write_sha256': digest(write)})
        outcome.pop('actual')
        return outcome

    def cleanup_copy(self, copy_ref):
        copy = self._load(copy_ref, 'created_repair_copy')
        target = _identity(copy['target'])
        need(target['document_id'] != copy['origin']['document_id'], 'created_copy_required')
        operation, approval = self._approve('delete_rehearsal_copy', target, {'creation': copy['creation'],
            'expected_sha256': digest(copy['readback'])})
        with self.host.exclusive_edit(target):
            need(self.host.verify_private_copy(target, copy['creation']) is True
                 and digest(self._current(target)) == digest(copy['readback']), 'rehearsal_copy_changed')
            need(not self.host.list_drafts(target), 'rehearsal_copy_has_drafts')
            self._reserve(operation, approval)
            self.host.delete_created_copy(target, copy['creation'])
            need(self.host.absent(target) is True, 'cleanup_unverified')
        return self._save('copy_cleanup', {'copy': copy_ref, 'operation': operation, 'approval': approval})


    def run_reviewed(self, target, requests, copy_target, samples):
        """Coordinate rehearsal, approved live repair and separately scoped cleanup, with a durable outcome."""
        flow = None if self.looker else self.rehearse(target, requests, copy_target, samples)
        report = {'target': _identity(target)}
        if self.scoped_transport:
            report['transport_mode'] = self.mode
        try:
            if flow is None:
                flow = self.rehearse(target, requests, copy_target, samples)
            report.update(flow)
            if 'receipt' in flow:
                report['rehearsal_receipt'] = report.pop('receipt')
            if flow['status'] == 'rehearsed':
                if self.scoped_transport:
                    # A refused or uncertain cleanup holds dispatch. Never retry it in finally.
                    report['cleanup'] = 'pending'
                    report['cleanup'] = self.cleanup_copy(flow['copy_evidence'])
                    report.update(self.publish_rehearsed(flow['rehearsal'], cleanup_ref=report['cleanup']))
                else:
                    report.update(self.publish_rehearsed(flow['rehearsal']))
        except DraftConflict as exc:
            report.update(status='blocked_by_draft', draft=exc.report)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            if self.looker and isinstance(exc,HTTPError) and exc.code==409:
                exc.close()
                conflict = DraftConflict.from_409(self.host,target,looker=True)
                report.update(status='blocked_by_draft',draft=conflict.report)
            else:
                report.update(status='review_or_reconciliation_required', error_type=type(exc).__name__)
                if isinstance(exc, RepairError):
                    report['reason'] = str(exc)
        finally:
            if 'copy_evidence' in report and 'cleanup' not in report:
                try:
                    report['cleanup'] = self.cleanup_copy(report['copy_evidence'])
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    report.update(cleanup='pending', cleanup_error_type=type(exc).__name__)
                    if isinstance(exc, RepairError):
                        report['cleanup_reason'] = str(exc)
        report['receipt'] = self._save('repair_workflow_outcome', report)
        return report


def main():
    parser = argparse.ArgumentParser(description='Dry-run qualified custom chart repairs against a private published readback')
    parser.add_argument('--project', required=True)
    parser.add_argument('--published', required=True, help='Project-relative published readback JSON')
    parser.add_argument('--requests', required=True, help='Project-relative list of typed, reviewed repair requests')
    parser.add_argument('--output', required=True, help='New private project-relative repair proposal JSON')
    parser.add_argument('--looker', action='store_true', help='Enable additional rules for a verified Looker migration')
    args = parser.parse_args()
    project = _module('analyst_project')
    try:
        root, context = project.load_project(args.project)
        published, requests = [project.read_json(project.relative_file(root, name))[0]
                               for name in (args.published, args.requests)]
        if args.looker:
            source = published.get('source',{})
            need(isinstance(source,dict) and INV.looker_migration(context,source),
                 'looker_dashboard_migration_required')
        plan = dry_run(published, requests, looker=args.looker)
        project.routing_helper('stage_gates')._relative(args.output)
        project.write_json(root / args.output, plan)
        print(json.dumps({'path': args.output, 'rows': len(plan['rows']), 'writes': 0}))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        if isinstance(exc, ValueError) and exc.args in (('current_user_only_windows_acl_required',),
                                                       ('private_windows_dacl_required',)):
            parser.exit(2, 'Could not verify the private repair inputs (current_user_only_windows_acl_required). '
                           'Use a private local project folder accessible only to your account.\n')
        parser.exit(2, 'Could not verify the private repair inputs (' + type(exc).__name__ + ').\n')


if __name__ == '__main__':
    main()
