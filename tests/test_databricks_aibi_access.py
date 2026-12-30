"""Read-only AI/BI source actions with a synthetic host and no service access."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch


_spec = importlib.util.spec_from_file_location('reader_fixture', Path(__file__).with_name('test_databricks_aibi_reader.py'))
sample = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sample)
access = sample.load(sample.SCRIPTS, 'databricks_aibi_access')
setup = sample.load(sample.SCRIPTS, 'accelerator_setup')
STATUS = 'databricks_aibi_source_status'
READ = 'databricks_aibi_read_source'
SCOPE = dict(engagement_id='study-one', instance='workspace-one', dashboard_id=sample.ID,
             confirmation_ref='confirmed-source')


def scope(version='draft', selection='selected', coordinator='oaa'):
    answers = dict(method='accelerator', treatment='preserve', selection=selection,
                   source_version=version, coordinator=coordinator)
    interview = setup.migration_interview('databricks_aibi', answers, (), (), 'offline', {}, guided=True)[0]
    return access.source_scope(interview, coordinator=coordinator, **SCOPE)


def bound(request, **values):
    return dict(binding_sha256=access.digest(request), **values)


class Host:
    def __init__(self, *replies):
        self.events = []
        self.reads = []
        self.replies = list(replies)
        self.grant = dict(route='cli', approved=True, revoked=False, expires_at=int(time.time()) + 600,
                          approval_sha256=access.digest('source approval'))
        self.routes = {name: access.digest(name) for name in ('api', 'mcp', 'cli')}
        self.unsigned = False
        self.revoke_at = None

    def inspect_databricks_aibi_access(self, request):
        self.events.append('inspect')
        self.inspection = request
        return bound(request, mode='rehearsal', readers={'source': {'metadata': self.routes}})

    def authorize_databricks_aibi(self, request):
        self.events.append('authorize')
        self.authorization = request
        return self.grant if self.unsigned else bound(request, **self.grant)

    def verify_databricks_aibi_access(self, request):
        self.events.append('verify')
        revoked = self.events.count('verify') == self.revoke_at
        return bound(request, current=not revoked, revoked=revoked)

    def read_databricks_aibi_metadata(self, request):
        self.events.append('read')
        self.reads.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        status, body = reply
        return bound(request, status=status, body=deepcopy(body))


class SourceActions(unittest.TestCase):
    def invoke(self, host, context=None, action=READ):
        current = context if context is not None else scope()
        saved = deepcopy(current)
        actions = access.actions(current, host)
        self.assertEqual(set(actions), {STATUS, READ})
        result = actions[action]()
        self.assertEqual(current, saved)
        self.assertTrue(result['next_step'])
        for key in ('authorizes_read', 'authorizes_write', 'target_write_authority',
                    'migration_accepted', 'production_ready'):
            self.assertIs(result[key], False)
        chat = json.dumps(result, ensure_ascii=False)
        for value in (*SCOPE.values(), sample.OTHER, 'Café', 'SELECT', 'activity_data', 'unavailable details',
                      'serialized_dashboard', 'warehouse', 'embed_credentials', 'page-one', 'approval_sha256',
                      'nonce', 'private-note', 'scope_sha256', 'run_sha256'):
            self.assertNotIn(value, chat)
        return result

    def test_confirmed_interview_retains_the_original_coordinator(self):
        for coordinator in ('oaa', 'dma'):
            current = scope(coordinator=coordinator)
            self.assertEqual(current['coordinator'], coordinator)
            self.assertEqual(current['confirmation_sha256'], access.digest(SCOPE['confirmation_ref']))
            self.assertNotIn('confirmation_ref', current)
            for field, value in [('mode', 'new'), ('mode', 'refactor'), ('source_platform', 'lightdash'),
                                 ('method', 'other'), ('treatment', 'redesign'), ('confirmation_sha256', None),
                                 ('version', 'either'), ('selection', 'later')]:
                self.assertEqual(access.actions(dict(current, **{field: value}), Host()), {})
            self.assertEqual(access.actions(dict(current, allow_write=True), Host()), {})

    def test_missing_version_or_changed_coordinator_cannot_start_inspection(self):
        answers = dict(method='accelerator', treatment='preserve', selection='selected', coordinator='oaa')
        interview = setup.migration_interview('databricks_aibi', answers, (), (), 'offline', {}, guided=True)[0]
        with self.assertRaises(ValueError):
            access.source_scope(interview, coordinator='oaa', **SCOPE)
        answers['source_version'] = 'draft'
        interview = setup.migration_interview('databricks_aibi', answers, (), (), 'offline', {}, guided=True)[0]
        with self.assertRaises(ValueError):
            access.source_scope(interview, coordinator='dma', **SCOPE)

    def test_no_actions_for_unconfirmed_or_invalid_sources(self):
        host = Host()
        for context in (None, {}, {'pilot': None}):
            with self.assertRaisesRegex(ValueError, 'confirm_source'):
                access.source_scope(context, coordinator='oaa', **SCOPE)
            self.assertEqual(access.actions(context, host), {})
        answers = dict(method='accelerator', treatment='preserve', selection='selected', source_version='draft')
        interview = setup.migration_interview('databricks_aibi', answers, (), (), 'offline', {}, guided=True)[0]
        for changes in (dict(instance='https://example.invalid'), dict(instance='workspace@one'),
                        dict(dashboard_id=sample.ID + '/published'), dict(dashboard_id='unconfirmed')):
            with self.assertRaisesRegex(ValueError, 'confirm_source'):
                access.source_scope(interview, coordinator='oaa', **dict(SCOPE, **changes))
            self.assertEqual(access.actions(dict(scope(), **changes), host), {})
        self.assertFalse(host.events)

    def test_status_only_inspects_provisioned_options_and_offers_export(self):
        host = Host()
        result = self.invoke(host, action=STATUS)
        self.assertEqual(host.events, ['inspect'])
        self.assertEqual(host.inspection['operations'], {'source': ['metadata']})
        self.assertTrue(host.inspection['read_only'])
        self.assertEqual(result['status'], 'source_available')
        self.assertEqual(result['choices'], {'source': {'metadata': ['api', 'cli', 'mcp']}})
        self.assertIs(result['supplied_export'], True)
        host.routes.clear()
        self.assertEqual(self.invoke(host)['status'], 'reader_required')
        self.assertEqual(host.events, ['inspect', 'inspect'])

    def test_unbound_or_incomplete_grants_do_not_read(self):
        host = Host()
        host.unsigned = True
        self.assertEqual(self.invoke(host)['status'], 'evidence_required')
        self.assertEqual(host.events, ['inspect', 'authorize'])
        for changes in (dict(approved=False), dict(approved=1), dict(route='browser'),
                        dict(expires_at=0), dict(approval_sha256=None), dict(revoked=True)):
            host = Host()
            host.grant.update(changes)
            self.assertEqual(self.invoke(host)['status'], 'permission_required')
            self.assertEqual(host.events, ['inspect', 'authorize'])

    def test_recheck_access_before_each_read_and_after_last_response(self):
        for when in (1, 2, 3):
            host = Host((200, sample.draft()), (200, sample.draft()))
            host.revoke_at = when
            result = self.invoke(host)
            self.assertEqual(result['status'], 'permission_required')
            self.assertEqual(len(host.reads), when - 1)
            self.assertNotIn('inspection_sha256', result)

    def test_denied_metadata_or_timeout_keeps_the_correct_hold(self):
        for status in (401, 403):
            host = Host((status, dict(message='unavailable details')))
            self.assertEqual(self.invoke(host)['status'], 'permission_required')
            self.assertEqual(len(host.reads), 1)
        host = Host((200, sample.draft()))
        current = scope()
        with patch.object(access.time, 'monotonic', side_effect=lambda: 150 if host.reads else 0):
            self.assertEqual(self.invoke(host, current)['status'], 'budget_reached')
        self.assertEqual(len(host.reads), 1)

    def test_interrupted_source_stops_without_a_second_read(self):
        host = Host(KeyboardInterrupt('unavailable details'))
        self.assertEqual(self.invoke(host)['status'], 'cancelled')
        self.assertEqual(len(host.reads), 1)
        host = Host(RuntimeError('unavailable details'))
        self.assertNotIn('inspection_sha256', self.invoke(host))
        self.assertEqual(len(host.reads), 1)

    def test_matched_draft_reads_twice_with_same_host_grant_and_distinct_requests(self):
        host = Host((200, sample.draft()), (200, sample.draft()))
        current = scope(coordinator='dma')
        result = self.invoke(host, current)
        self.assertEqual((result['status'], result['mode']), ('source_checked', 'rehearsal'))
        self.assertEqual((result['pages'], result['listed'], result['coverage']), (0, 0, 'complete'))
        self.assertTrue(access.pin(result['inspection_sha256']))
        self.assertEqual(host.events, ['inspect', 'authorize', 'verify', 'read', 'verify', 'read', 'verify'])
        self.assertEqual(host.authorization['scope'], current)
        self.assertNotEqual(host.reads[0]['nonce'], host.reads[1]['nonce'])
        for request in host.reads:
            self.assertEqual(request['method'], 'GET')
            self.assertEqual((request['path'], request['query']), (sample.DETAIL, {}))
            self.assertTrue(request['read_only'])
            self.assertEqual(request['side'], 'source')
            self.assertEqual(request['run_sha256'], host.authorization['run_sha256'])
            self.assertEqual(request['scope_sha256'], host.authorization['scope_sha256'])
            self.assertEqual(request['grants'], [dict(operation='metadata', route='cli',
                reader_sha256=host.routes['cli'], approval_sha256=host.grant['approval_sha256'])])

    def test_published_metadata_never_becomes_draft_or_content_evidence(self):
        host = Host((200, sample.PUBLISHED), (200, sample.PUBLISHED))
        result = self.invoke(host, scope(version='published'))
        self.assertEqual(result['status'], 'published_evidence_required')
        self.assertEqual([r['path'] for r in host.reads], [sample.DETAIL + '/published'] * 2)
        self.assertNotIn('normalized_sha256', result)

    def test_batch_follows_listing_once_and_rechecks_only_selection(self):
        host = Host(sample.listing(sample.OTHER, next_page_token='page-one'), sample.listing(sample.ID),
                    (200, sample.draft()), (200, sample.draft()))
        result = self.invoke(host, scope(selection='batch'))
        self.assertEqual((result['status'], result['pages'], result['listed']), ('source_checked', 2, 2))
        self.assertEqual([r['path'] for r in host.reads], [sample.BASE] * 2 + [sample.DETAIL] * 2)
        self.assertEqual(host.reads[1]['query']['page_token'], 'page-one')
        self.assertEqual(host.events.count('verify'), 5)

    def test_missing_selection_or_duplicate_listing_does_not_fetch_a_detail(self):
        for page in (sample.listing(sample.OTHER), sample.listing(sample.ID, sample.ID)):
            host = Host(page)
            result = self.invoke(host, scope(selection='batch'))
            self.assertEqual(result['status'], 'coverage_required')
            self.assertNotIn('inspection_sha256', result)
            self.assertEqual([r['path'] for r in host.reads], [sample.BASE])

    def test_same_revision_with_changed_content_and_changed_revision_are_held(self):
        for change in (dict(etag='v5'), dict(display_name='private-note'),
                       dict(serialized_dashboard='{"pages":[]}')):
            host = Host((200, sample.draft()), (200, dict(sample.draft(), **change)))
            result = self.invoke(host)
            self.assertEqual(result['status'], 'source_changed')
            self.assertNotIn('inspection_sha256', result)
        changed_access = dict(sample.PUBLISHED, embed_credentials=True)
        host = Host((200, sample.PUBLISHED), (200, changed_access))
        self.assertEqual(self.invoke(host, scope(version='published'))['status'], 'source_changed')
