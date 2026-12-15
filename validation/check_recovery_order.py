"""Exercise recovery order against synthetic databases only, including interrupted writes."""
import io
import json
import os
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from check_phase3_multi import WORKLOAD, seed_load
from check_pilot_recovery import Client, DemoApp, DemoHandler, PASSWORD, backup_database, restore_database, serve
from demo_server import build_archive
from demo_workflows import ApiError
from pilot_auth import read_cookie
from pilot_recovery import rights_manifest


class AccountOrderTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix='skillpath-order-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.live = self.root / 'live.sqlite'
        self.log = self.root / 'operator' / 'deletions.jsonl'
        self.backup = self.root / 'before.sqlite'
        self.out = self.root / 'restored.sqlite'
        self.now = datetime.fromisoformat('2026-12-01T00:10:00+08:00')
        controls = patch.dict(os.environ, SKILLPATH_RIGHTS_DIR=str(self.root / 'independent'))
        controls.start()
        self.addCleanup(controls.stop)
        self.app = self.open(self.live)
        self.owner = self.app.invite('order-a', PASSWORD)
        self.manifest = rights_manifest(self.log, self.app.recovery_id)

    def open(self, path):
        return DemoApp(path, clock=lambda: self.now, multi_pilot=True, deletion_log=self.log)

    def login(self, name='order-a'):
        return read_cookie(self.app.session('POST', None, {'username': name, 'password': PASSWORD})[1])

    def call(self, token, method='GET', path='state', payload=None):
        response = self.app.route(method, tuple(path.split('/')), {}, payload or {}, session_token=token)
        return response[0] if isinstance(response, tuple) else response

    def test_scopes_without_explicit_boolean_consent_stay_closed(self):
        from demo_lifecycle import account_view
        for scopes in ({}, None, {"plan": 1, "journal": "true"}):
            account = account_view({"consents": scopes, "ai_consent": True})
            self.assertTrue(account["confirm_scopes"])
            self.assertEqual(account["consents"], {"plan": False, "journal": False})
        account = account_view({"consents": {"journal": True}, "ai_consent": True})
        self.assertEqual(account["consents"], {"plan": False, "journal": True})

    def test_cancel_request_withdraw_and_renew(self):
        self.app.invite('order-b', PASSWORD)
        with patch.object(DemoHandler, 'log_message'), serve(self.app) as url:
            a, b = Client(url), Client(url)
            a.login('order-a')
            b.login('order-b')
            req = a.request('POST', 'account/deletion', {})['account']
            b.request('PATCH', 'account/consent', {'enabled': True})
            backup_database(self.live, self.backup)
            self.now += timedelta(minutes=10)
            self.assertEqual(a.request('POST', 'account/deletion', {})['account'], req)
            a.request('DELETE', 'account/deletion', {'request_id': req['deletion_request_id']})
            deadline = b.request('POST', 'account/deletion', {})['account']['deletion_due_at']
            b.request('PATCH', 'account/consent', {'enabled': False, 'scope': 'plan'})
        restore_database(self.backup, self.out, self.log)
        self.app = self.open(self.out)
        a, b = self.login(), self.login('order-b')
        self.assertIsNone(self.call(a)['account']['deletion_due_at'])
        restored = self.call(b)['account']
        self.assertEqual(restored['deletion_due_at'], deadline)
        self.assertEqual(restored['consents'], {'plan': False, 'journal': True})
        self.now += timedelta(minutes=1)
        new = self.call(a, 'POST', 'account/deletion')['account']
        self.assertNotEqual(new['deletion_request_id'], req['deletion_request_id'])
        with self.assertRaises(ApiError) as error:
            self.call(a, 'DELETE', 'account/deletion', {'request_id': req['deletion_request_id']})
        self.assertEqual(error.exception.status, 409)
        with self.assertRaises(ApiError) as retry:
            self.call(a, 'DELETE', 'account/deletion', {})
        self.assertEqual(retry.exception.status, 409)
        self.assertEqual(self.call(a)['account'], new)
        self.now = datetime.fromisoformat(deadline)
        self.app.tick()
        self.assertEqual(self.call(self.login())['account'], new)
        with self.assertRaises(ApiError):
            self.login('order-b')
        self.now += timedelta(minutes=1)
        self.app.tick()
        with self.assertRaises(ApiError):
            self.login()

    def test_switch_backup_points_never_reassigns_an_inactive_member(self):
        # A newly invited person may have no other activity in the rights journal.
        backup_database(self.live, self.backup)
        original = self.app.invite('order-neutral', PASSWORD)
        later = self.root / 'after-neutral.sqlite'
        backup_database(self.live, later)
        restore_database(self.backup, self.out, self.log)
        self.app = self.open(self.out)
        replacement = self.app.invite('order-later', PASSWORD)
        token = self.login('order-later')
        self.call(token, 'PATCH', 'account/consent', {'enabled': True, 'scope': 'plan'})
        self.call(token, 'POST', 'account/deletion')
        out2 = self.root / 'from-second.sqlite'
        restore_database(later, out2, self.log)
        self.app = self.open(out2)
        neutral = self.call(self.login('order-neutral'))['account']
        self.assertEqual((neutral['status'], neutral['consents']['plan']), ('active', False))
        self.assertGreater(replacement, original)
        self.assertGreater(self.app.invite('order-final', PASSWORD), replacement)

    def test_crash_after_sync_before_sqlite_commit(self):
        token = self.login()
        request = self.call(token, 'POST', 'account/deletion')['account']
        with patch.object(self.app, 'save_profile', side_effect=RuntimeError('power cut')):
            with self.assertRaises(RuntimeError):
                self.call(token, 'DELETE', 'account/deletion', {'request_id': request['deletion_request_id']})
        with self.assertRaises(ApiError) as error:
            self.call(token)
        self.assertEqual(error.exception.status, 503)
        self.app = self.open(self.live)
        with self.assertRaises(ApiError) as error:
            self.call(token)
        self.assertEqual(error.exception.status, 401)
        self.now += timedelta(days=8)
        self.app.tick()
        self.assertIsNone(self.call(self.login())['account']['deletion_due_at'])
        self.assertEqual([r['kind'] for r in json.loads(self.manifest.read_bytes())['events']],
                         ['reserve', 'request', 'cancel'])

    def test_lost_response_after_commit(self):
        token = self.login()
        with patch('demo_server.state_view', side_effect=RuntimeError('response lost')):
            with self.assertRaises(RuntimeError):
                self.call(token, 'POST', 'account/deletion')
        pending = self.call(token)['account']
        self.now += timedelta(minutes=5)
        self.assertEqual(self.call(token, 'POST', 'account/deletion')['account'], pending)
        self.assertEqual([r['kind'] for r in json.loads(self.manifest.read_bytes())['events']],
                         ['reserve', 'request'])

    def test_stale_log_or_control_file_blocks_publication(self):
        token = self.login()
        key = self.call(token, 'POST', 'journals', {'text': 'temporary journal'})['logs'][0]['id']
        initial = self.manifest.read_bytes()
        backup_database(self.live, self.backup)
        old = self.root / 'old.jsonl'
        old.write_bytes(self.log.read_bytes())
        preview = self.call(token, 'POST', 'journals/' + key + '/delete-preview')
        self.call(token, 'DELETE', 'journals/' + key, {'preview_token': preview['preview_token']})
        with self.assertRaises(ValueError):
            restore_database(self.backup, self.out, old)
        self.assertFalse(self.out.exists())
        current = self.manifest.read_bytes()
        self.manifest.write_bytes(initial)
        with self.assertRaises(ValueError):
            self.open(self.live)
        self.manifest.write_bytes(current[:-3])
        with self.assertRaises(ValueError):
            restore_database(self.backup, self.out, self.log)
        self.assertFalse(self.out.exists())
        self.manifest.unlink()
        with self.assertRaises(ValueError):
            self.open(self.live)

    def test_interrupted_invitation_keeps_the_unused_number_reserved(self):
        import demo_server
        with patch.object(demo_server, 'seed', side_effect=RuntimeError('interrupted invitation')):
            with self.assertRaises(RuntimeError):
                self.app.invite('order-incomplete', PASSWORD)
        self.app = self.open(self.live)
        self.assertGreater(self.app.invite('order-next', PASSWORD), self.owner + 1)
        with self.assertRaises(ApiError):
            self.login('order-incomplete')

    def test_mismatched_assignment_is_never_replayed(self):
        backup_database(self.live, self.backup)
        import sqlite3
        with closing(sqlite3.connect(self.backup)) as db, db:
            db.execute('UPDATE pilot_assignment SET assignment=?', ('0' * 32,))
        with self.assertRaisesRegex(ValueError, 'assignment'):
            restore_database(self.backup, self.out, self.log)
        self.assertFalse(self.out.exists())

    def test_invited_legacy_live_profile_seeds_control_history(self):
        token = self.login()
        before = self.call(token, 'POST', 'account/deletion')['account']
        with closing(self.app.connection()) as db, db:
            db.execute('DROP TABLE rights_checkpoint')
            db.execute('DROP TABLE pilot_assignment')
            body = json.loads(db.execute('SELECT body FROM profile WHERE id=?', (self.owner,)).fetchone()[0])
            body['account'].pop('deletion_request_id')
            db.execute('UPDATE profile SET body=? WHERE id=?', (json.dumps(body), self.owner))
        self.log.write_text(json.dumps({'version': 1, 'recovery_id': self.app.recovery_id}) + '\n',
                            encoding='ascii', newline='')
        self.manifest.unlink()
        backup_database(self.live, self.backup)
        with self.assertRaises(ValueError):
            restore_database(self.backup, self.out, self.log)
        self.app = self.open(self.live)
        self.assertEqual(self.call(token)['account']['deletion_due_at'], before['deletion_due_at'])
        self.call(token, 'DELETE', 'account/deletion')
        restore_database(self.backup, self.out, self.log)
        self.app = self.open(self.out)
        self.assertIsNone(self.call(self.login())['account']['deletion_due_at'])

    def test_withdraw_while_archive_is_being_built(self):
        token = self.login()
        self.call(token, 'PATCH', 'account/consent', {'enabled': True})
        job = self.call(token, 'POST', 'exports')['id']

        def withdraw(snapshot, now):
            content = build_archive(snapshot, now)
            self.call(token, 'PATCH', 'account/consent', {'scope': 'plan', 'enabled': False})
            return content

        with patch('demo_server.build_archive', side_effect=withdraw):
            self.app.tick()
        self.assertEqual(self.call(token, 'GET', 'exports/' + job)['status'], 'pending')
        self.app.tick()
        blob = self.call(token, 'GET', 'exports/' + job + '/download')
        with ZipFile(io.BytesIO(blob)) as archive:
            self.assertEqual(json.loads(archive.read('skillpath.json'))['account']['consents'],
                             {'plan': False, 'journal': True})

    def test_two_owners_with_65_papers_after_deletion_and_restore(self):
        other = self.app.invite('order-b', PASSWORD)
        for owner in (self.owner, other):
            with patch.dict(WORKLOAD, quiz_history_per_session=65):
                self.app.run(seed_load, account_id=owner)
        token = self.login()
        self.call(token, 'GET', 'quizzes/load-quiz-000')
        self.assertTrue(any(owner == self.owner for owner, _ in self.app._graded.cache))
        self.call(token, 'POST', 'account/deletion')
        self.now += timedelta(days=7, minutes=-5)
        token = self.login()
        self.call(token, 'POST', 'exports')
        retained_job = self.call(self.login('order-b'), 'POST', 'exports')['id']
        self.app.tick()
        backup_database(self.live, self.backup)
        self.now += timedelta(minutes=5)
        self.app.tick()
        self.assertFalse(any(owner == self.owner for owner, _ in self.app._graded.cache))
        restore_database(self.backup, self.out, self.log)
        self.app = self.open(self.out)
        with closing(self.app.connection()) as db:
            for table in ('archives', 'pilot_sessions', 'graded_papers'):
                self.assertIsNone(db.execute('SELECT 1 FROM ' + table + ' WHERE account_id=?',
                                             (self.owner,)).fetchone())
            self.assertEqual(db.execute('SELECT account_id FROM graded_papers').fetchall(), [(other,)])
        survivor = self.login('order-b')
        archive = self.call(survivor, 'GET', 'exports/' + retained_job + '/download')
        with ZipFile(io.BytesIO(archive)) as export:
            self.assertEqual(len(json.loads(export.read('skillpath.json'))['quizzes']), 65)
        for key in ('load-quiz-000', 'load-quiz-064'):
            self.assertEqual(self.call(survivor, 'GET', 'quizzes/' + key)['id'], key)


if __name__ == '__main__':
    unittest.main(verbosity=2)
