"""Scoped Looker dashboard routes for RepairWorkflow. Only a trusted host owns credentials and leases."""
from contextlib import contextmanager
from copy import deepcopy
import re
from urllib.error import HTTPError


def require(value, code):
    if not value:
        raise ValueError('looker_chart.' + code)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch('[a-zA-Z0-9_-]{2,48}', value), 'unsafe_identifier')
    return value


class LookerChartTransport:
    """No CLI, arbitrary routes or auth-file input. The operator enforces each authorized network call."""
    requires_verified_cleanup = True

    def __init__(self, operator, source, copy, write_shape, digest, workbook_check):
        self.operator, self.source, self.copy = operator, source, copy
        self.mode = operator.mode
        self.write_shape, self.digest, self.workbook_check = write_shape, digest, workbook_check
        self.active = self.reservation = self.staged = None
        identifier(source['document_id'])
        require(operator.origin == source['origin'] and operator.mode in ('simulation','qualified_host'),
                'wrong_host')
        if copy is not None:
            require(copy['origin'] == source['origin'] and copy['document_id'] != source['document_id']
                    and re.fullmatch('zz-[a-z0-9_-]*[a-z0-9]', identifier(copy['document_id'])), 'private_copy_scope')
        for callback in ('save_private','load_private','field_type','read_known_row','observe_saved_query_and_render',
                         'effective_context','verify_private_copy','verify_private_destination','authorize'):
            setattr(self, callback, getattr(operator, callback))

    @contextmanager
    def exclusive_edit(self, target):
        require(self.active is None and target in (self.source, self.copy), 'exclusive_session_required')
        with self.operator.exclusive_edit(deepcopy(target)) as lease:
            require(isinstance(lease,str) and lease.strip(), 'exclusive_lease_required')
            self.active = deepcopy(target), lease
            try:
                yield
            finally:
                self.active = self.reservation = self.staged = None

    def reserve_once(self, key, operation, approval):
        require(self.active and self.active[0] == operation['target'] and self.reservation is None
                and operation.get('migration_source') == 'looker' and operation.get('transport_mode')==self.mode
                and key == self.digest(operation) == approval['binding_sha256'], 'wrong_operation')
        if self.operator.reserve_once(key, deepcopy(operation), deepcopy(approval)) is not True:
            return False
        self.reservation = deepcopy(operation), deepcopy(approval)
        return True

    def _grant(self, target, *actions):
        require(self.active and self.active[0] == target and self.reservation and
                self.reservation[0]['action'] in actions, 'reserved_action_required')
        return self.reservation

    def _send(self, target, method, path, *, body=None, expected=200, allow_absence=False):
        require(target is not None and target in (self.source,self.copy)
                and target['origin'] == self.operator.origin and self.operator.mode == self.mode, 'foreign_target')
        request = dict(method=method, path=path, target=deepcopy(target), body=deepcopy(body))
        if method != 'GET':
            require(self.active and self.active[0] == target and self.reservation, 'lease_and_approval_required')
            request.update(lease=self.active[1], operation_sha256=self.digest(self.reservation[0]))
        pin = self.digest(request)
        # The trusted broker must reauthorize this exact route, body and reserved intent at dispatch.
        reply = self.operator.send_omni(request)
        require(isinstance(reply,dict) and reply.get('request_sha256') == pin, 'unbound_transport_response')
        status = reply['status']
        if status == 409 and method == 'PATCH':
            raise HTTPError('', 409, 'conflict', {}, None)
        if allow_absence and status == 404:
            return None
        require(status == expected and reply.get('body') is not None, 'unconfirmed_transport_result')
        return deepcopy(reply['body'])

    @staticmethod
    def _route(target, version=2):
        return '/api/v%d/documents/' % version + identifier(target['document_id'])

    def list_drafts(self, target):
        rows = self._send(target,'GET',self._route(target,1)+'/drafts')
        require(type(rows) is list and all(r['publishedIdentifier']==target['document_id']
                and r['status']=='active' and identifier(r['identifier']) for r in rows), 'invalid_draft_list')
        return rows

    def absent(self, target):
        require(target == self.copy, 'private_copy_scope')
        return self._send(target,'GET',self._route(target),allow_absence=True) is None and (
            self.operator.confirm_absent(deepcopy(target)) is True)

    def _snapshot(self, target, draft=None):
        path = self._route(target)
        if draft is not None:
            path += '/draft/' + identifier(draft)
        raw = self._send(target,'GET',path)
        require(type(raw) is dict and (raw.get('draftOf',{}).get('identifier') == target['document_id']
                if draft else 'draftOf' not in raw), 'wrong_parent')
        require(set(raw) <= {'name','description','modelId','workbookModelId','queryPresentations','controls',
                            'settings','containers','draftOf','abilities'}
                and isinstance(raw.get('containers'),list) and raw.get('modelId') and raw.get('workbookModelId')
                and isinstance(raw.get('queryPresentations',{}).get('data'),dict), 'dashboard_content_required')
        pin = self.digest(raw)
        proof = self.operator.identify_snapshot(deepcopy(target), draft, raw['workbookModelId'], pin)
        require(proof['target']==target and proof['draft_id']==draft and proof['state_sha256']==pin
                and isinstance(proof['revision'],str) and proof['revision'].strip()
                and all(re.fullmatch('[0-9a-f]{64}',proof[k]) for k in
                        ('workbook_layer_sha256','workbook_access_sha256')), 'snapshot_identity')
        # Private evidence retains server-owned metadata; compare the effective content separately.
        state = {k:deepcopy(v) for k,v in raw.items() if k not in ('draftOf','workbookModelId')}
        # Omit server-owned model_extension_id only from the write shape, keeping its
        # effective binding in the comparison even when a new workbook gets a new ID.
        extensions = {k:('workbook',) if v.get('model_extension_id')==raw['workbookModelId']
                      else ('other',v['model_extension_id'])
                      for k,v in state['queryPresentations']['data'].items() if 'model_extension_id' in v}
        if extensions:
            state['binding_sha256'] = self.digest(extensions)
        state['queryPresentations']['data'] = {
            k:self.write_shape(v) for k,v in state['queryPresentations']['data'].items()}
        snap = dict(target=dict(target,revision=proof['revision']), state=state, raw=raw,
                    phase='draft' if draft else 'published', identity=deepcopy(proof))
        if draft:
            snap['draft_id'] = draft
        return snap

    def read_published(self, target):
        return self._snapshot(target)

    def read_draft(self, target, draft):
        require(target == self.source and draft, 'source_draft_required')
        return self._snapshot(target,draft)

    def create_private_copy(self, target, state, source, operation):
        approved, _ = self._grant(target,'create_rehearsal_copy')
        require(target == self.copy and source == self.source and approved == operation
                and approved['source'] == source and approved['omit_folder'] is True
                and self.verify_private_destination(target) is True and self.absent(target), 'private_copy_scope')
        baseline = self.read_published(source)
        require(self.digest(baseline['state']) == approved['source_sha256']
                and baseline['target']['revision']==approved['source_revision']
                and state['modelId']==self.effective_context(source)['model'], 'source_changed')
        original = deepcopy(baseline['state'])
        changes = {k:v for k,v in state['queryPresentations']['data'].items()
                   if v != original['queryPresentations']['data'].get(k)}
        original['queryPresentations']['data'].update(changes)
        require(self.digest({'queryPresentations':{'data':changes}})==approved['payload_sha256']
                and self.digest(original)==self.digest(state), 'copy_outside_patch')
        body = {k:deepcopy(v) for k,v in state.items() if k in
                ('name','description','modelId','queryPresentations','controls','settings','containers')}
        body['identifier'] = target['document_id']
        result = self._send(target,'POST','/api/v2/documents',body=body,expected=201)
        require(result['identifier']==target['document_id'] and not result.get('warnings'), 'unconfirmed_created_copy')
        self.reservation = None

    def delete_created_copy(self, target, creation):
        op, _ = self._grant(target,'delete_rehearsal_copy')
        require(target == self.copy and op['creation'] == creation
                and self.verify_private_copy(target, creation) is True and not self.list_drafts(target)
                and self.digest(self.read_published(target)) == op['expected_sha256'], 'private_copy_changed')
        result = self._send(target,'DELETE',self._route(target,1))
        require(result.get('success') is True, 'unconfirmed_copy_cleanup')
        self.reservation = None

    def _main(self, target):
        rows = [r for r in self.list_drafts(target) if r['branch'] is None]
        require(len(rows)==1 and rows[0].get('draftOutOfDate') is False, 'current_main_draft_required')
        return rows[0]['identifier']

    def archive_main_draft(self, target, draft):
        op, approval = self._grant(target,'archive_draft')
        require(target==self.source and op['draft_id']==draft and op['comparison']['status']=='no_changes'
                and self._main(target)==draft, 'wrong_draft')
        published, current = self.read_published(target), self.read_draft(target,draft)
        require(op['draft_sha256']==self.digest(current) and op['published_sha256']==self.digest(published)
                and current['identity']['workbook_layer_sha256']==published['identity']['workbook_layer_sha256']
                and current['identity']['workbook_access_sha256']==published['identity']['workbook_access_sha256']
                and current['identity']['draft_owner_id']==approval['approver']
                and self.operator.confirm_draft_owner(deepcopy(op),deepcopy(approval)) is True
                and self._main(target)==draft, 'draft_owner_or_contents_changed')
        # The API archives the current main draft by parent, never a branch or a draft by ID.
        self._send(target,'DELETE',self._route(target,1)+'/draft',body={})
        rows = self._send(target,'GET',self._route(target,1)+'/drafts?include=archived')
        require(type(rows) is list and len([r for r in rows if r['identifier']==draft
                and r['publishedIdentifier']==target['document_id'] and r['branch'] is None
                and r['status']=='archived'])==1, 'archive_not_confirmed')
        self.reservation = None

    def stage_new_main_draft(self, target, payload, expected):
        op, _ = self._grant(target,'publish_chart_repair','restore_repaired_tiles')
        require(target==self.source and self.staged is None and op['payload_sha256']==self.digest(payload)
                and set(payload)=={'queryPresentations'} and set(payload['queryPresentations'])=={'data'}
                and op['baseline_sha256']==expected and not any(r['branch'] is None for r in self.list_drafts(target)),
                'wrong_patch_scope')
        if op['action']=='publish_chart_repair':
            require(op.get('cleanup_sha256') and self.absent(self.copy), 'cleanup_unverified')
        current = self.read_published(target)
        require(self.digest(current['state'])==expected and current['target']['revision']==op['baseline_revision'],
                'baseline_changed')
        result = self._send(target,'PATCH',self._route(target)+'/draft',body=payload)
        require(result['identifier']==target['document_id'] and not result.get('warnings'), 'draft_response_changed')
        self.staged = identifier(result['draftIdentifier'])
        return self.staged

    def publish_exact_main(self, target, draft, operation, pin):
        op, _ = self._grant(target,'publish_chart_repair','restore_repaired_tiles')
        require(target==self.source and op==operation and draft==self.staged==self._main(target),
                'wrong_staged_draft')
        published = self.read_published(target)
        current = self.read_draft(target,draft)
        require(op['baseline_sha256']==self.digest(published['state'])
                and published['target']['revision']==op['baseline_revision'] and self.digest(current)==pin
                and current['identity']['workbook_layer_sha256']==published['identity']['workbook_layer_sha256']
                and current['identity']['workbook_access_sha256']==published['identity']['workbook_access_sha256']
                and op['expected_sha256']==self.digest(current['state']) and draft==self._main(target),
                'staged_draft_changed')
        result = self._send(target,'POST',self._route(target)+'/draft/publish')
        require(result['identifier']==target['document_id'] and not result.get('warnings'), 'publish_unconfirmed')
        self.reservation = None

    def recheck_workbook(self, previous, published):
        def capture(snapshot):
            state = {**snapshot['raw'],'identifier':snapshot['target']['document_id']}
            return dict(phase='published',target=deepcopy(snapshot['target']),state=state)
        return self.workbook_check(self.operator.project_root,self.operator,capture(previous),capture(published))
