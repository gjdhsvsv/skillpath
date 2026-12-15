"""Group 33 feedback checks. Only temporary SQLite profiles and real loopback HTTP.

Exercise independent learner histories through the public API. The clock is the
only injected dependency. Test keys come from the frozen topic rubrics.
"""
import csv
import io
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from . import check_demo_api as http
else:
    import check_demo_api as http

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoHandler, DemoServer

K01 = [1, 0, 2]
K10_I = [[2, 3, 4, 5], [8, 6, 4], []]
K10_D = [[4, 5, 6, 7, 8], [9, 6, 3, 0], []]


class FeedbackHTTPTest(unittest.TestCase):
    request = http.DemoApiTest.request
    state = http.DemoApiTest.state
    answer = http.DemoApiTest.answer
    export = http.DemoApiTest.export
    close_server = http.DemoApiTest.close_server

    def open_profile(self, *, admitted=False, month=11, day=19):
        logs = patch.object(DemoHandler, 'log_message')
        logs.start()
        self.addCleanup(logs.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, month, day, 18, 0, tzinfo=SHANGHAI)
        self.db = Path(directory.name) / 'learner.sqlite3'
        self.start_server(admitted=admitted)
        self.addCleanup(self.close_server)
        state = self.state()
        self.assertEqual(state['profile_mode'], 'learner')
        self.assertTrue(all(t['score'] is None for t in state['topics']))

    def start_server(self, *, admitted=False):
        app = DemoApp(self.db, lambda: self.now, learner=True, admitted=admitted)
        self.server = DemoServer(('127.0.0.1', 0), app)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    @staticmethod
    def node(state, topic):
        return next(t for t in state['topics'] if t['id'] == topic)

    def preview(self, topic, horizon='week'):
        return self.request('POST', '/api/plans/preview', {'topic_ids': [topic], 'horizon': horizon}, 201)

    def publish(self, preview):
        return self.request('POST', '/api/plans/' + preview['id'] + '/publish', {})

    def issue(self, topic, expected=201, **options):
        return self.request('POST', '/api/quizzes', {'topic_id': topic, **options}, expected)

    def immediate(self, topic):
        tasks = {t['type']: t['id'] for t in self.state()['tasks']
                 if t['topic_id'] == topic and t['date'] == self.now.date().isoformat()}
        self.request('PATCH', '/api/tasks/' + tasks['study'], {'action': 'complete'})
        quiz = self.issue(topic, mode='daily', task_id=tasks['quiz'], formal=topic == 'K10')
        result = self.answer(quiz, K10_I if topic == 'K10' else K01)
        self.assertEqual((result['measurement'], result['correct']), ('immediate', 3))
        return quiz['id']

    def assert_metric(self, metric, correct, total, basis_id=None):
        self.assertEqual((metric['correct'], metric['questions']), (correct, total))
        self.assertEqual(metric['rate'], round(100 * correct / total, 1) if total else None)
        if basis_id is not None:
            self.assertEqual(metric['basis_ids'], [basis_id])

    def test_l1a_midnight_free_quizzes_never_grant_k02(self):
        self.open_profile()
        self.now = self.now.replace(hour=23, minute=59, second=59)
        for seq in range(2):
            if seq:
                self.now += timedelta(seconds=2)
            self.assertEqual(self.answer(self.issue('K01'), K01)['measurement'], 'practice')
        state = self.state()
        node = self.node(state, 'K01')
        plan = self.preview('K02')
        self.assert_metric(state['report']['learning']['practice_activity'], 6, 6)
        self.assertEqual((node['core_state'], node['score'], node['questions']), ('unassessed', None, 0))
        self.assertFalse(any(t['topic_id'] == 'K02' for t in plan['tasks']))
        self.assertTrue(any(row['knowledge_id'] == 'K02' for row in plan['backlog']))
        self.assertIsNone(self.node(self.request('GET', '/api/state?view=home'), 'K01')['score'])

    def test_l1b_early_review_does_not_postpone_legitimate_unlock(self):
        self.open_profile()
        self.immediate('K01')
        self.now += timedelta(hours=23, minutes=59)
        early = self.issue('K01', 409, mode='daily', review=True)
        self.assertNotIn('questions', early)
        self.now += timedelta(minutes=1)
        review = self.issue('K01', mode='daily', review=True)
        result = self.answer(review, K01)
        self.assertEqual(result['measurement'], 'delayed')
        self.assertEqual(self.answer(review, K01)['correct'], 3)
        self.answer(review, [0, 0, 2], expected=409)
        node = self.node(result['state'], 'K01')
        self.assertEqual((node['core_state'], node['questions'], node['score']), ('mastered', 6, 100))
        self.assert_metric(self.state()['report']['learning']['fixed_performance']['delayed'], 3, 3, review['id'])
        plan = self.publish(self.preview('K02'))
        self.assertTrue(any(t['topic_id'] == 'K02' and t['type'] == 'study' for t in plan['tasks']))

    def test_l1c_last_feedback_not_previous_midnight_controls_review(self):
        self.open_profile()
        self.immediate('K01')
        first = self.now
        self.now += timedelta(minutes=50)
        exercise = self.issue('K01')
        self.now += timedelta(minutes=10)
        self.assertEqual(self.answer(exercise, K01)['measurement'], 'practice')
        self.now = first + timedelta(days=1)
        self.issue('K01', 409, review=True, mode='daily')
        gate = self.state()['quiz_eligibility']['K01']
        self.assertEqual((gate['action'], gate['kind']), ('wait', 'fixed'))
        self.assertEqual(datetime.fromisoformat(gate['earliest_at']), first + timedelta(hours=25))
        self.assertEqual(self.request('GET', '/api/state?view=home')['quiz_eligibility']['K01'], gate)
        self.now += timedelta(minutes=50)
        self.issue('K01', 409, review=True, mode='daily')
        self.now += timedelta(minutes=10)
        delayed = self.answer(self.issue('K01', review=True, mode='daily'), K01)
        self.assertEqual(delayed['measurement'], 'delayed')
        self.assertEqual(self.node(delayed['state'], 'K01')['questions'], 6)
        self.assert_metric(delayed['state']['report']['learning']['practice_activity'], 3, 3, exercise['id'])

    def test_l1c_intervention_during_review_does_not_consume_planned_task(self):
        self.open_profile()
        self.immediate('K01')
        self.now += timedelta(days=1)
        plan = self.publish(self.preview('K01', 'day'))
        review = next(t['id'] for t in plan['tasks'] if t['topic_id'] == 'K01' and t['type'] == 'review')
        pending = self.issue('K01', task_id=review, mode='daily')
        self.now += timedelta(minutes=1)
        self.answer(self.issue('K01'), K01)
        self.now += timedelta(minutes=1)
        result = self.answer(pending, K01)
        self.assertEqual(result['measurement'], 'practice')
        state = result['state']
        task = next(t for t in state['tasks'] if t['id'] == review)
        self.assertNotEqual(task['status'], 'completed')
        self.assertEqual(self.node(state, 'K01')['questions'], 3)
        self.assertFalse(any(t['topic_id'] == 'K02' for t in self.preview('K02')['tasks']))

    def assert_sealed_export(self, month, live):
        # Restart the app on the same temp file before verifying its downloaded ZIP.
        self.close_server()
        self.start_server()
        seal = next(s for s in self.state()['report_history'] if s['month'] == month)
        observed = seal['observed']
        self.assertNotIn('basis_ids', json.dumps(observed))
        for series in ('formal_performance', 'fixed_performance'):
            for when in ('immediate', 'delayed'):
                metric = live[series][when]
                self.assert_metric(observed[series][when], metric['correct'], metric['questions'])
        practice = live['practice_activity']
        self.assert_metric(observed['practice_activity'], practice['correct'], practice['questions'])
        blob = self.request('GET', self.export()['download_url'])
        with ZipFile(io.BytesIO(blob)) as archive:
            reports = json.loads(archive.read('skillpath.json'))['reports']
            self.assertEqual(next(s for s in reports if s['month'] == month), seal)
            rows = csv.DictReader(io.StringIO(archive.read('reports.csv').decode('utf-8-sig')))
            self.assertEqual(json.loads(next(r for r in rows if r['month'] == month)['observed']), observed)

    def test_l2a_mixed_topics_keep_distinct_denominators_and_freeze_them(self):
        self.open_profile(admitted=True)
        k10_i = self.immediate('K10')
        self.publish(self.preview('K01', 'day'))
        self.now = self.now.replace(hour=20, minute=10)
        k01_i = self.immediate('K01')
        self.now += timedelta(days=2)
        k01_d = self.issue('K01', mode='daily', review=True)
        self.assertEqual(self.answer(k01_d, K01)['measurement'], 'delayed')
        k10_d = self.issue('K10', mode='daily', review=True, formal=True)
        self.answer(k10_d, K10_D)
        practice = self.issue('K10', practice_error='range_stop_included')
        self.answer(practice, [[12, 9, 6]])
        state = self.state()
        live = state['report']['learning']
        self.assert_metric(live['formal_performance']['immediate'], 3, 3, k10_i)
        self.assert_metric(live['formal_performance']['delayed'], 1, 3, k10_d['id'])
        self.assert_metric(live['practice_activity'], 1, 1, practice['id'])
        self.assert_metric(live['performance']['delayed'], 4, 6)
        self.assertIn('fixed_performance', tuple(live))
        self.assert_metric(live['fixed_performance']['immediate'], 3, 3, k01_i)
        self.assert_metric(live['fixed_performance']['delayed'], 3, 3, k01_d['id'])
        self.assert_metric(self.node(state, 'K10')['formal_evidence'], 4, 6)
        self.now = datetime(2026, 12, 1, 0, 4, 59, tzinfo=SHANGHAI)
        self.assertEqual(self.state()['report_history'], [])
        self.now += timedelta(seconds=1)
        self.assert_sealed_export('2026-11', live)

    def test_l2b_new_year_split_is_not_a_new_mastery_window(self):
        self.open_profile(admitted=True, month=12, day=31)
        k10_i = self.immediate('K10')
        december = self.state()['report']['learning']
        self.now += timedelta(days=1)
        k10_d = self.issue('K10', mode='daily', review=True, formal=True)
        self.answer(k10_d, K10_D)
        practice = self.issue('K10', practice_error='range_stop_included')
        self.answer(practice, [[12, 9, 6]])
        state = self.state()
        january = state['report']['learning']
        self.assert_metric(january['formal_performance']['immediate'], 0, 0)
        self.assert_metric(january['formal_performance']['delayed'], 1, 3, k10_d['id'])
        self.assert_metric(january['practice_activity'], 1, 1, practice['id'])
        window = self.node(state, 'K10')['formal_evidence']
        self.assert_metric(window, 4, 6)
        self.assertEqual(window['basis_ids'], [k10_i, k10_d['id']])
        self.assert_sealed_export('2026-12', december)
        self.now = datetime(2027, 2, 1, 0, 5, tzinfo=SHANGHAI)
        self.assert_sealed_export('2027-01', january)


if __name__ == '__main__':
    unittest.main(verbosity=2)
