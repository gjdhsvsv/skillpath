"""Invited journal preview and delete checks. Temporary accounts, SQLite and loopback HTTP."""
import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_pilot_recovery import Client, DemoApp, DemoHandler, PASSWORD, serve


class ConfirmationTest(unittest.TestCase):
    period = {'start': '2026-12-01', 'end': '2026-12-01'}
    by_day = 'journals?start=2026-12-01&end=2026-12-01'

    def setUp(self):
        tmp = TemporaryDirectory(prefix='skillpath-confirmation-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for setting in (patch.dict(os.environ, SKILLPATH_RIGHTS_DIR=str(self.root / 'rights')),
                        patch.object(DemoHandler, 'log_message')):
            setting.start()
            self.addCleanup(setting.stop)
        self.clock = datetime.fromisoformat('2026-12-01T09:00:00+08:00')
        self.app = self.open()
        self.app.invite('confirm-a', PASSWORD)
        self.start()
        self.a = Client(self.base)
        self.a.login('confirm-a')
        self.key = self.a.journal('journal for preview', confirmed=True)
        self.single = 'journals/' + self.key

    def open(self):
        return DemoApp(self.root / 'live.sqlite', clock=lambda: self.clock, multi_pilot=True,
                       deletion_log=self.root / 'events.jsonl')

    def start(self):
        self.service = serve(self.app)
        self.base = self.service.__enter__()
        self.addCleanup(self.stop, self.service)

    def stop(self, service):
        if self.service is service:
            service.__exit__(None, None, None)
            self.service = None

    def preview(self, client=None, *, ranged=False):
        return (client or self.a).request('POST', 'journals/delete-preview' if ranged else
                                         self.single + '/delete-preview', self.period if ranged else {})

    def confirm(self, path, preview, status=200, client=None):
        result = (client or self.a).request('DELETE', path, {'preview_token': preview['preview_token']}, status=status)
        if status == 409:
            self.assertEqual(result['error']['code'], 'delete_preview_stale')
        return result

    def assert_kept(self):
        self.assertIn(self.key, {row['id'] for row in self.a.request('GET', 'state')['logs']})

    def test_both_deletes_require_preview_exactly_matching_scope(self):
        for path in (self.single, self.by_day):
            for payload in ({}, {'preview_token': None}, {'preview_token': ''}, {'preview_token': 1}):
                self.a.request('DELETE', path, payload, status=400)
            self.confirm(path, {'preview_token': 'not-a-confirmation'}, 409)
        one, many = self.preview(), self.preview(ranged=True)
        self.confirm(self.by_day, one, 409)
        self.confirm(self.single, many, 409)
        self.confirm(self.by_day.replace('start=2026-12-01', 'start=2026-11-30'), many, 409)
        self.assert_kept()
        self.assertEqual(len(self.app.deletion_log.read_bytes().splitlines()), 1)
        self.assertEqual(self.confirm(self.single, one)['deleted_count'], 1)
        self.confirm(self.single, one, 404)
        self.assertEqual(len(self.app.deletion_log.read_bytes().splitlines()), 2)

    def test_expiry_and_modified_expiry_cannot_extend_confirmation(self):
        preview = self.preview()
        expires = datetime.fromisoformat(preview['preview_expires_at'])
        self.assertEqual(expires, self.clock + timedelta(minutes=10))
        self.clock = expires
        self.confirm(self.single, preview, 409)
        altered = preview['preview_token'].replace(expires.isoformat(), (expires + timedelta(days=2)).isoformat())
        self.confirm(self.single, {'preview_token': altered}, 409)
        self.assert_kept()
        fresh = self.preview()
        self.clock += timedelta(minutes=10, microseconds=-1)
        self.assertEqual(self.confirm(self.single, fresh)['deleted_count'], 1)

    def test_changed_items_and_ready_archive_require_reconfirmation(self):
        first = self.preview()
        self.a.request('PATCH', self.single, {'text': 'edited after preview'})
        self.confirm(self.single, first, 409)
        next_preview = self.preview(ranged=True)
        self.a.journal('added after preview')
        self.confirm(self.by_day, next_preview, 409)
        before_zip = self.preview(ranged=True)
        archive = self.a.ready_export(self.app)
        self.confirm(self.by_day, before_zip, 409)
        self.assert_kept()
        self.assertIn(self.key, self.a.export_journal_ids(archive))
        final = self.confirm(self.by_day, self.preview(ranged=True))
        self.assertEqual([final['deleted_count'], final['invalidated_exports']], [2, 1])
        self.a.request('GET', 'exports/' + archive, status=404)
        self.confirm(self.by_day, before_zip, 409)

    def test_owner_and_session_boundary(self):
        preview = self.preview()
        self.app.invite('confirm-b', PASSWORD)
        b = Client(self.base)
        b.login('confirm-b')
        b.request('POST', self.single + '/delete-preview', {}, status=404)
        missing = self.confirm(self.single, preview, 404, b)
        unknown = self.confirm('journals/' + '0' * 32, preview, 404, b)
        self.assertEqual(missing, unknown)
        self.assertNotIn(self.key, json.dumps(missing))
        b.journal('separate account')
        self.confirm(self.by_day, self.preview(ranged=True), 409, b)
        other_session = Client(self.base)
        other_session.login('confirm-a')
        self.confirm(self.single, preview, 409, other_session)
        self.assert_kept()
        self.assertEqual(self.confirm(self.single, preview)['deleted_count'], 1)
        self.assertEqual(len(b.request('GET', 'state')['logs']), 1)

    def test_restart_invalidates_preview_but_not_a_healthy_session(self):
        preview = self.preview()
        self.stop(self.service)
        self.app = self.open()
        self.start()
        self.a.base = self.base
        self.confirm(self.single, preview, 409)
        self.assert_kept()
        self.assertEqual(self.confirm(self.single, self.preview())['deleted_count'], 1)

    def test_original_single_profile_still_accepts_old_delete(self):
        app = DemoApp(self.root / 'single.sqlite', clock=lambda: self.clock, learner=True)
        with serve(app) as base:
            single = Client(base)
            key = single.journal('single account')
            self.assertEqual(single.request('DELETE', 'journals/' + key)['deleted_count'], 1)
            single.journal('one more')
            self.assertEqual(single.request('DELETE', self.by_day)['deleted_count'], 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
