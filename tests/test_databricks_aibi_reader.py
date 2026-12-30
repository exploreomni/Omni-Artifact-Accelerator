"""Synthetic, isolated host responses for the AI/BI source metadata reader."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills' / 'omni-artifact-accelerator' / 'scripts'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reader = load(SCRIPTS, 'databricks_aibi_reader')
sample = load(TESTS, 'test_databricks_aibi_capture')
BASE = '/api/2.0/lakeview/dashboards'
ID = 'a' * 32
OTHER = '00000000-0000-0000-0000-000000000001'
DETAIL = BASE + '/' + ID
PUBLISHED = dict(display_name='Activity', warehouse_id='warehouse', embed_credentials=False,
                 revision_create_time='2026-04-01T13:00:00Z')


def draft(identity=ID):
    return dict(dashboard_id=identity, etag='v4', display_name='Café activity',
                lifecycle_state='ACTIVE', serialized_dashboard=json.dumps(sample.definition()))


def listing(*identities, **fields):
    return 200, dict(dashboards=[dict(dashboard_id=key) for key in identities], **fields)


class DatabricksReader(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def fetch(self, *responses, version='draft', batch=False, identity=ID):
        saved = deepcopy(responses)

        def request(path, query):
            self.calls.append((path, query))
            return responses[len(self.calls) - 1]

        self.calls.clear()
        try:
            return reader.read(request, identity, version, batch=batch)
        finally:
            self.assertEqual(responses, saved)

    def test_draft_pin_matches_export_and_metadata_is_private(self):
        result = self.fetch((200, draft()))
        self.assertEqual(self.calls, [(DETAIL, {})])
        self.assertEqual(result['normalized_sha256'], sample.read(dashboard_id=ID)['normalized_sha256'])
        self.assertEqual((result['dashboard_id'], result['version'], result['revision']), (ID, 'draft', 'v4'))
        self.assertEqual((result['pages'], result['listed'], result['requests']), (0, 0, 1))
        self.assertIsNone(result['access_mode'])
        self.assertIsNone(result['listing_sha256'])
        for text in ('Café', 'SELECT', 'activity_data', 'warehouse', 'serialized_dashboard'):
            self.assertNotIn(text, json.dumps(result, ensure_ascii=False))
        changed = self.fetch((200, dict(draft(), etag='v5')))
        self.assertNotEqual(result['metadata_sha256'], changed['metadata_sha256'])
        self.assertEqual(result['normalized_sha256'], changed['normalized_sha256'])

    def test_selected_definition_is_pinned_even_with_unchanged_revision(self):
        before = self.fetch((200, draft()))
        body = draft()
        body['serialized_dashboard'] = body['serialized_dashboard'].replace('Events', 'Observations')
        after = self.fetch((200, body))
        self.assertNotEqual(before['normalized_sha256'], after['normalized_sha256'])

    def test_batch_finishes_listing_then_reads_only_the_named_dashboard(self):
        result = self.fetch(listing(ID, next_page_token='EAI='), listing(next_page_token='abc-1'),
                            listing(OTHER), (200, draft()), batch=True)
        self.assertEqual(self.calls, [(BASE, {'page_size': 100}), (BASE, {'page_size': 100, 'page_token': 'EAI='}),
                                      (BASE, {'page_size': 100, 'page_token': 'abc-1'}), (DETAIL, {})])
        self.assertEqual((result['pages'], result['listed'], result['requests'], result['coverage']),
                         (3, 2, 4, 'complete'))
        self.assertEqual(result['listing_sha256'], reader.flow.digest(sorted([ID, OTHER])))
        self.assertNotIn(OTHER, json.dumps(result))
        self.assertNotIn('abc-1', json.dumps(result))

    def test_invalid_listing_stops_before_detail_read(self):
        cases = [
            ('repeated_page_token', [listing(ID, next_page_token='p'), listing(next_page_token='p')]),
            ('invalid_page_token', [listing(ID, next_page_token='https://example.invalid/')]),
            ('invalid_page_token', [listing(ID, next_page_token=None)]),
            ('incomplete_listing', [(200, {})]),
            ('incomplete_listing', [listing(ID, has_more=True)]),
            ('incomplete_listing', [listing(*[f'{i:032x}' for i in range(101)])]),
            ('duplicate_dashboard', [listing(ID, ID.upper())]),
            ('dashboard_not_listed', [listing(OTHER)]),
            ('invalid_dashboard', [listing('unknown')]),
            ('invalid_dashboard', [(200, dict(dashboards=[dict(dashboard_id=ID, lifecycle_state='TRASHED')]))]),
        ]
        for reason, replies in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.fetch(*replies, batch=True)
            self.assertEqual(len(self.calls), len(replies))
            self.assertTrue(all(path == BASE for path, _ in self.calls))

    def test_page_and_asset_limits(self):
        pages = [listing(next_page_token=str(i)) for i in range(reader._MAX_PAGES)]
        with self.assertRaisesRegex(ValueError, 'page_limit'):
            self.fetch(*pages, batch=True)
        self.assertEqual(len(self.calls), len(pages))
        large = [listing(*[f'{i:032x}' for i in range(n, n + 100)], next_page_token=str(n))
                 for n in range(0, 600, 100)]
        with self.assertRaisesRegex(ValueError, 'split_inventory'):
            self.fetch(*large, batch=True)
        self.assertEqual(len(self.calls), 6)

    def test_published_uses_separate_metadata_without_assuming_widget_contents(self):
        for mode in ('publisher', 'viewer'):
            body = dict(PUBLISHED, embed_credentials=mode == 'publisher')
            result = self.fetch((200, body), version='published')
            self.assertEqual(self.calls, [(DETAIL + '/published', {})])
            self.assertEqual(result['revision'], PUBLISHED['revision_create_time'])
            self.assertEqual(result['access_mode'], mode)
            self.assertIsNone(result['normalized_sha256'])
            self.assertNotIn('warehouse', json.dumps(result))
        with self.assertRaisesRegex(ValueError, 'dashboard_unavailable'):
            self.fetch((404, {}), (200, draft()), version='published')
        self.assertEqual(self.calls, [(DETAIL + '/published', {})])

    def test_published_cannot_substitute_a_draft_or_ambiguous_access(self):
        for body in (draft(), dict(PUBLISHED, revision_create_time='2026-04-01T13:00:00'),
                     dict(PUBLISHED, embed_credentials=1), dict(PUBLISHED, revision_create_time=None),
                     dict(PUBLISHED, serialized_dashboard='{}')):
            with self.assertRaisesRegex(ValueError, 'published_metadata_required'):
                self.fetch((200, body), version='published')

    def test_draft_requires_exact_identity_and_well_formed_content(self):
        for body in (draft(OTHER), dict(draft(), etag=''), dict(draft(), lifecycle_state='TRASHED'),
                     PUBLISHED, dict(draft(), update_time='unknown')):
            with self.assertRaises(ValueError):
                self.fetch((200, body))
        for text in ('{', '{}', '{"pages":[],"pages":[]}', '{"pages":null}', '{"pages":[],"settings":NaN}',
                     '{"pages":[],"version":3}', '[' * 50 + ']' * 50):
            with self.assertRaisesRegex(ValueError, 'invalid_definition'):
                self.fetch((200, dict(draft(), serialized_dashboard=text)))

    def test_invalid_scope_never_calls_host(self):
        request = Mock()
        for identity, version, batch in [(None, 'draft', False), (ID + '/published', 'draft', False),
                                         ('/other', 'draft', False), (ID, 'either', False), (ID, 'draft', 1)]:
            with self.assertRaisesRegex(ValueError, 'invalid_scope'):
                reader.read(request, identity, version, batch=batch)
        request.assert_not_called()

    def test_only_transient_status_has_one_retry_with_the_same_scope(self):
        for status in (429, 502, 503, 504):
            result = self.fetch((status, {}), (200, draft()))
            self.assertEqual(self.calls, [(DETAIL, {}), (DETAIL, {})])
            self.assertEqual(result['requests'], 2)
        with self.assertRaisesRegex(ValueError, 'retry_limit'):
            self.fetch((429, {}), (503, {}), (200, draft()))
        self.assertEqual(len(self.calls), 2)
        with self.assertRaisesRegex(ValueError, 'access_denied'):
            self.fetch(listing(ID, next_page_token='p'), (401, {}), listing(), batch=True)
        self.assertEqual(len(self.calls), 2)

    def test_no_redirect_or_private_response_details(self):
        for status, reason in ((403, 'access_denied'), (302, 'invalid_response'), (410, 'dashboard_unavailable'),
                               (True, 'invalid_response'), (500, 'invalid_response')):
            with self.assertRaisesRegex(ValueError, '^databricks_aibi.reader.' + reason + '$'):
                self.fetch((status, dict(message='private details')))
            self.assertEqual(len(self.calls), 1)
        with self.assertRaisesRegex(ValueError, '^databricks_aibi.reader.read_unavailable$'):
            reader.read(Mock(side_effect=RuntimeError('private details')), ID, 'draft')
