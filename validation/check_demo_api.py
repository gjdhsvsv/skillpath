"""Exercise the same HTTP API used by the new UI against an isolated SQLite file."""

import io
import json
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer


class DemoApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'test.sqlite3'
        self.now = datetime(2026, 11, 19, 18, 30, tzinfo=SHANGHAI)
        self.server = DemoServer(('127.0.0.1', 0), DemoApp(self.db, lambda: self.now))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None, expected=200):
        raw = json.dumps(body).encode() if body is not None else None
        request = Request(self.base + path, method=method, data=raw, headers={'Content-Type': 'application/json'})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, expected, f'{method} {path}')
            contents = response.read()
            return json.loads(contents) if response.headers.get_content_type() == 'application/json' else contents

    def state(self):
        return self.request('GET', '/api/state')

    def topic(self, key):
        return next(row for row in self.state()['topics'] if row['id'] == key)

    def answer(self, quiz, options, expected=200):
        answers = dict(zip((row['id'] for row in quiz['questions']), options))
        return self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers}, expected)

    def export(self):
        job = self.request('POST', '/api/exports', {}, 202)
        self.assertEqual(job['status'], 'pending')
        for _ in range(60):
            job = self.request('GET', '/api/exports/' + job['id'])
            if job['status'] == 'ready':
                return job
            time.sleep(0.05)
        self.fail('asynchronous export did not complete')

    def test_same_origin_ui_and_five_states(self):
        self.assertIn(b'SkillPath', self.request('GET', '/'))
        state = self.state()
        self.assertEqual(len(state['topics']), 24)
        self.assertEqual({row['state'] for row in state['topics']}, {'unassessed', 'learning', 'mastered', 'weakened', 'due'})
        self.assertEqual(self.topic('K03')['core_state'], 'mastered')
        self.assertEqual(self.topic('K04')['score'], 66.7)
        self.assertFalse(state['account']['ai_consent'])
        self.request('GET', '/design/demo_server.py', expected=404)

    def test_quiz_evidence_idempotency_and_calendar_boundaries(self):
        quiz = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.assertEqual(len(quiz['questions']), 3)
        self.assertTrue(all('answer' not in row for row in quiz['questions']))
        result = self.answer(quiz, [1, 0, 2])
        self.assertEqual(result['correct'], 3)
        self.assertEqual(self.topic('K10')['state'], 'learning')
        self.assertEqual(self.topic('K10')['score'], 100)
        self.assertEqual(self.answer(quiz, [1, 0, 2])['state']['report'], result['state']['report'])
        self.answer(quiz, [0, 0, 2], expected=409)
        second = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.answer(second, [1, 0, 0])
        self.assertEqual(self.topic('K10')['days'], 1)
        self.assertEqual(self.topic('K10')['score'], 66.7)
        self.now += timedelta(days=1)
        third = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.answer(third, [1, 0, 2])
        topic = self.topic('K10')
        self.assertEqual(topic['core_state'], 'mastered')
        self.assertEqual(topic['questions'], 6)
        self.assertEqual(topic['score'], 83.3)

    def test_quiz_expiry_keeps_previous_result_but_refuses_a_first_submission(self):
        first = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        pending = self.request('POST', '/api/quizzes', {'topic_id': 'K10'}, 201)
        self.assertEqual(datetime.fromisoformat(pending['expires_at']), self.now + timedelta(minutes=30))
        result = self.answer(first, [1, 0, 2])
        self.now += timedelta(minutes=31)
        error = self.answer(pending, [1, 0, 2], expected=409)
        self.assertEqual(error['error']['code'], 'quiz_expired')
        self.assertEqual(self.answer(first, [1, 0, 2])['correct'], result['correct'])
        self.assertEqual(self.topic('K10')['questions'], 3)

    def test_journal_delete_revokes_tags_updates_live_report_and_invalidates_exports(self):
        before = self.state()
        state = self.request('POST', '/api/journals', {'text': '=SUM(1,2)', 'minutes': 25, 'topic_ids': ['K10']})
        journal = state['logs'][0]
        path = '/api/journals/' + journal['id']
        confirmed = self.request('PATCH', path + '/tags', {'topic_ids': ['K10']})
        self.assertEqual(confirmed['logs'][0]['confirmed_topic_ids'], ['K10'])
        job = self.export()
        with ZipFile(io.BytesIO(self.request('GET', job['download_url']))) as archive:
            document = json.loads(archive.read('skillpath.json'))
            self.assertEqual(document['journals'][-1]['text'], '=SUM(1,2)')
            self.assertIn("'=SUM(1,2)", archive.read('journals.csv').decode('utf-8-sig'))
            self.assertTrue({'quiz_evidence', 'plan_versions', 'reports', 'goals', 'availability'} <= document.keys())
        state = self.request('DELETE', path)
        self.assertEqual(state['deleted_count'], 1)
        self.assertEqual(state['invalidated_exports'], 1)
        self.assertEqual(state['report']['journal_count'], before['report']['journal_count'])
        self.assertEqual(state['topics'], before['topics'])
        self.request('GET', job['download_url'], expected=404)
        empty = self.request('DELETE', '/api/journals?start=2026-11-01&end=2026-11-30')
        self.assertEqual(empty['logs'], [])
        self.assertEqual(empty['deleted_count'], len(before['logs']))

    def test_account_cooling_off_cancel_persist_and_purge(self):
        state = self.request('PATCH', '/api/account/consent', {'enabled': True})
        self.assertTrue(state['account']['ai_consent'])
        reopened = DemoApp(self.db, lambda: self.now).route('GET', ('state',), {}, {})
        self.assertEqual(reopened['account'], state['account'])
        path = '/api/account/deletion'
        pending = self.request('POST', path, {})
        self.assertEqual(pending['account']['status'], 'pending_deletion')
        due = pending['account']['deletion_due_at']
        self.assertEqual(datetime.fromisoformat(due), self.now + timedelta(days=7))
        self.assertEqual(self.request('POST', path, {})['account']['deletion_due_at'], due)
        self.assertEqual(self.request('DELETE', path)['account']['status'], 'active')
        job = self.export()
        self.request('POST', path, {})
        self.now += timedelta(days=7)
        self.request('DELETE', path, expected=410)
        state = self.state()
        self.assertEqual(state['account']['status'], 'deleted')
        self.assertFalse(state['account']['ai_consent'])
        self.assertEqual(state['logs'], [])
        self.assertEqual(state['tasks'], [])
        self.assertEqual(state['plan']['history'], [])
        self.assertTrue(all(row['score'] is None for row in state['topics']))
        self.request('GET', job['download_url'], expected=410)
        with closing(self.server.app.connection()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM archives').fetchone()[0], 0)

    def test_plan_validation_stale_edits_protection_and_append_only_revert(self):
        state = self.state()
        task = state['tasks'][0]
        task_path = '/api/tasks/' + task['id']
        self.request('PATCH', task_path, {'action': 'lock'})
        schedule = '/api/plans/preview'
        draft = self.request('POST', schedule, {'horizon': 'week'}, 201)
        publish_path = f"/api/plans/{draft['id']}/publish"
        availability = state['availability']
        availability['exceptions']['2026-11-20'] = []
        self.request('PUT', '/api/availability', availability)
        self.request('POST', publish_path, {}, 409)
        draft = self.request('POST', schedule, {'horizon': 'week'}, 201)
        self.assertTrue(draft['tasks'])
        self.assertFalse(any(row['date'] == '2026-11-20' for row in draft['tasks']))
        published = self.request('POST', f"/api/plans/{draft['id']}/publish", {})
        self.assertEqual(published['plan']['version'], 2)
        self.assertTrue(next(row for row in published['tasks'] if row['id'] == task['id'])['locked'])
        self.request('POST', f"/api/plans/{draft['id']}/publish", {}, 409)
        self.request('PUT', '/api/availability', {'weekly': availability['weekly'], 'exceptions': {}})
        reverted = self.request('POST', '/api/plans/revert', {})
        self.assertEqual([row['version'] for row in reverted['plan']['history']], [3, 2, 1])
        self.assertTrue(any(row['id'] == task['id'] and row['locked'] for row in reverted['tasks']))
        self.assertEqual(reverted['topics'], state['topics'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
