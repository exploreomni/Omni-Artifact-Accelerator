"""Bind the private OAA project verifier to either accelerator's signed-in host."""
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_candidate',
                                              Path(__file__).with_name('databricks_aibi_candidate.py'))
candidate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(candidate)
flow, digest, need = candidate.flow, candidate.digest, candidate.need
_PINS = {'nonce', 'checkpoint_sha256', 'decision_sha256', 'wave_sha256', 'proposal_sha256',
         'source_sha256', 'asset_sha256'}
_SHARED = ('wave_sha256', 'proposal_sha256', 'source_sha256', 'source_revision',
           'asset_id', 'destination', 'instance')


def verification_action(load_approved, provider):
    """Provide verify_databricks_aibi_candidate without exposing a writer.

    The trusted resolver authenticates the mode, actor, approval, project and
    exact target (including the slug behind a fresh absence proof). It supplies
    the private root, source asset, approved candidate scope and independent pin.
    """
    def check(request):
        binding = digest(request)
        need(request.keys() == _PINS | set(_SHARED) | {'before', 'release', 'mode'}
             and all(flow._pin(request[k]) for k in _PINS) and type(request['release']) is bool
             and request['mode'] in ('rehearsal', 'connected'), 'candidate_request_required')
        before = request['before']
        need(before['private'] is True and before['draft_id'] is None
             and all(before[k] == request[k] for k in ('asset_id', 'destination', 'wave_sha256')),
             'private_target_required')
        root, asset, scope, pin = load_approved(request)
        need(binding == digest(request) and digest(scope) == pin and digest(asset) == request['asset_sha256']
             and all(request[k] == scope[k] for k in _SHARED)
             and all(before[k] == scope[k] for k in ('origin', 'model_id'))
             and (before['document_id'] == scope['document_id'] and before['absence_sha256'] is None
                  or before['document_id'] is None and flow._pin(before['absence_sha256'])),
             'candidate_scope_changed')
        with candidate.P.trusted_stage_provider(provider):
            result = candidate.verify(root, asset, scope, pin, release=request['release'])
        need(binding == digest(request) and digest(asset) == request['asset_sha256']
             and digest(scope) == pin, 'candidate_scope_changed')
        return dict(result, binding_sha256=binding, document_id=scope['document_id'])
    return check
