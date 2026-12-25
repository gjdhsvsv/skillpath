"""Coach mode HTTP checks against a temporary SQLite database and a test clock."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer


class CoachApiTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.now = datetime(2026, 12, 25, 18, 30, tzinfo=SHANGHAI)
        self.db = Path(self.directory.name) / 'coach.sqlite3'
        self.app = DemoApp(self.db, lambda: self.now, coach=True)
        self.server = DemoServer(('127.0.0.1', 0), self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def request(self, method, path, body=None, expect=200):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            payload = error.read()
            status = error.code
        self.assertEqual(status, expect, payload[:400])
        return json.loads(payload)

    def profile(self):
        return self.app.run(lambda data, now, db: data)

    def start_immediate(self, topic='K10'):
        study, quiz = f'coach-{topic.lower()}-study', f'coach-{topic.lower()}-quiz'
        self.request('PATCH', f'/api/tasks/{study}', {'action': 'complete'})
        self.now += timedelta(minutes=1)
        return self.request('POST', '/api/quizzes',
                            {'topic_id': topic, 'formal': True, 'task_id': quiz, 'request_id': 'r-1'}, 201)

    def solutions(self, quiz_id):
        return {q['id']: q['solution'] for q in self.profile()['quizzes'][quiz_id]['questions']}

    def test_state_exposes_coach_fields_and_skills(self):
        state = self.request('GET', '/api/state')
        self.assertEqual(state['profile_mode'], 'coach')
        k10 = next(row for row in state['topics'] if row['id'] == 'K10')
        self.assertEqual(k10['evidence_rule'], 'coach-bkt-fsrs-v1')
        self.assertTrue(any(row['id'] == 'S10.1' for row in k10['skills']))
        self.assertEqual(state['quiz_eligibility']['K10']['action'], 'study')

    def test_issue_returns_public_items_only(self):
        quiz = self.start_immediate()
        self.assertEqual(quiz['scaffold'], 'L3')
        for question in quiz['questions']:
            for key in ('hidden_tests', 'solution', 'misconceptions'):
                self.assertNotIn(key, question)
            self.assertEqual(question['kind'], 'write_function')
            self.assertTrue(question['visible_tests'])
            self.assertTrue(question['skill_id'].startswith('S10.'))

    def test_request_id_is_idempotent_and_conflicts_on_change(self):
        quiz = self.start_immediate()
        again = self.request('POST', '/api/quizzes',
                             {'topic_id': 'K10', 'formal': True, 'task_id': 'coach-k10-quiz', 'request_id': 'r-1'}, 200)
        self.assertEqual(again['id'], quiz['id'])
        self.request('POST', '/api/quizzes',
                     {'topic_id': 'K10', 'formal': True, 'task_id': 'coach-k10-quiz', 'request_id': 'r-1', 'count': 2},
                     409)

    def test_run_does_not_write_evidence(self):
        quiz = self.start_immediate()
        question = quiz['questions'][0]
        before = len(self.profile()['evidence'])
        result = self.request('POST', f"/api/quizzes/{quiz['id']}/run",
                              {'question_id': question['id'], 'code': self.solutions(quiz['id'])[question['id']]})
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(len(self.profile()['evidence']), before)

    def test_run_is_rate_limited(self):
        quiz = self.start_immediate()
        question = quiz['questions'][0]
        code = self.solutions(quiz['id'])[question['id']]
        self.request('POST', f"/api/quizzes/{quiz['id']}/run", {'question_id': question['id'], 'code': code})
        error = self.request('POST', f"/api/quizzes/{quiz['id']}/run",
                             {'question_id': question['id'], 'code': code}, 429)
        self.assertEqual(error['error']['code'], 'rate_limited')

    def test_submit_correct_records_immediate_and_model_updates(self):
        quiz = self.start_immediate()
        result = self.request('POST', f"/api/quizzes/{quiz['id']}/submit",
                              {'answers': self.solutions(quiz['id'])})
        self.assertEqual((result['correct'], result['total'], result['measurement']), (3, 3, 'immediate'))
        self.assertTrue(result['formal'])
        state = self.request('GET', '/api/state?view=screen')
        skills = [row for row in state['report']['skills'] if row['attempts']]
        self.assertEqual(len(skills), 3)
        self.assertTrue(all(row['p'] > 0 for row in skills))

    def test_same_answer_retry_returns_first_result_and_change_conflicts(self):
        quiz = self.start_immediate()
        answers = self.solutions(quiz['id'])
        first = self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers})
        again = self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers})
        self.assertEqual(again['correct'], first['correct'])
        changed = dict(answers)
        changed[next(iter(changed))] = 'def range_list(s, e):\n    return []\n'
        error = self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': changed}, 409)
        self.assertEqual(error['error']['code'], 'conflict')

    def test_wrong_answers_give_explanation_and_open_remediation(self):
        quiz = self.start_immediate()
        answers = {q['id']: 'def range_list(start, stop, step=1):\n    return list(range(start, stop + 1, step))\n'
                   for q in quiz['questions']}
        result = self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers})
        self.assertLess(result['correct'], 3)
        self.assertTrue(result['remediation_id'])
        failing = [row for row in result['results'] if not row['correct']]
        self.assertTrue(all(row['explanation'] for row in failing))
        self.assertTrue(any(row['next_action'] for row in failing))
        rem = self.request('POST', f"/api/remediations/{result['remediation_id']}/start", {}, 201)
        self.assertTrue(rem['explanation'])
        self.assertGreaterEqual(len(rem['practice_quiz']['questions']), 2)

    def test_remediation_practice_and_retest_flow(self):
        quiz = self.start_immediate()
        answers = {q['id']: 'def f():\n    return []\n' for q in quiz['questions']}
        result = self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': answers})
        rem_id = result['remediation_id']
        self.assertTrue(rem_id)
        rem = self.request('POST', f'/api/remediations/{rem_id}/start', {}, 201)
        practice = rem['practice_quiz']
        # submit correct practice answers (short items)
        snapshot = self.profile()['quizzes'][practice['id']]
        practice_answers = {q['id']: q['answer'] for q in snapshot['questions']}
        practice_result = self.request('POST', f"/api/quizzes/{practice['id']}/submit",
                                       {'answers': practice_answers})
        self.assertEqual(practice_result['measurement'], 'practice')
        # retest: empty request creates the retest quiz (no grading yet)
        retest = self.request('POST', f'/api/remediations/{rem_id}/retest', {})
        self.assertIsNone(retest['remediation_resolved'])
        self.assertEqual(retest['status'], 'open')
        retest_quiz_id = retest['retest_quiz']['id']
        # wrong answer -> round 2, a new retest quiz is created on the next empty request
        wrong = {q['id']: 'def f():\n    return []\n' for q in retest['retest_quiz']['questions']}
        first = self.request('POST', f'/api/remediations/{rem_id}/retest', {'answers': wrong})
        self.assertFalse(first['remediation_resolved'])
        self.assertEqual((first['status'], first['round']), ('open', 2))
        second_quiz = self.request('POST', f'/api/remediations/{rem_id}/retest', {})
        self.assertEqual(second_quiz['round'], 2)
        self.assertNotEqual(second_quiz['retest_quiz']['id'], retest_quiz_id)
        # correct solution -> resolved
        retest_answers = self.solutions(second_quiz['retest_quiz']['id'])
        second = self.request('POST', f'/api/remediations/{rem_id}/retest', {'answers': retest_answers})
        self.assertTrue(second['remediation_resolved'])
        self.assertEqual(second['status'], 'resolved')

    def test_skill_endpoint(self):
        self.start_immediate()
        detail = self.request('GET', '/api/skills/S10.1')
        self.assertEqual(detail['id'], 'S10.1')
        self.assertEqual(detail['topic_id'], 'K10')
        self.assertTrue(detail['uncalibrated'])

    def test_24h_boundary_and_review_issue(self):
        quiz = self.start_immediate()
        self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': self.solutions(quiz['id'])})
        self.now += timedelta(hours=23, minutes=59)
        state = self.request('GET', '/api/state')
        gate = state['quiz_eligibility']['K10']
        self.assertEqual(gate['action'], 'wait')
        early = self.request('POST', '/api/quizzes', {'topic_id': 'K10', 'formal': True, 'review': True}, 409)
        self.assertEqual(early['error']['code'], 'review_interval_too_short')
        self.now += timedelta(minutes=2)
        state = self.request('GET', '/api/state')
        self.assertEqual(state['quiz_eligibility']['K10']['action'], 'review')
        review = self.request('POST', '/api/quizzes', {'topic_id': 'K10', 'formal': True, 'review': True}, 201)
        self.assertTrue(review['review_requested'])
        self.assertEqual(review['scaffold'], 'L3')

    def test_expired_quiz_returns_410_and_issue_requires_study(self):
        error = self.request('POST', '/api/quizzes', {'topic_id': 'K10', 'formal': True, 'task_id': 'coach-k10-quiz'}, 409)
        self.assertEqual(error['error']['code'], 'formal_study_required')
        quiz = self.start_immediate()
        self.now += timedelta(minutes=31)
        self.request('GET', f"/api/quizzes/{quiz['id']}", None, 410)

    def test_plan_preview_has_why_and_respects_capacity(self):
        self.request('PATCH', '/api/tasks/coach-k10-study', {'action': 'complete'})
        self.now += timedelta(minutes=1)
        preview = self.request('POST', '/api/plans/preview', {'horizon': 'week'}, 201)
        self.assertTrue(all(task.get('why') for task in preview['tasks']))
        self.assertIn('explanation', preview)

    def test_export_contains_coach_sections(self):
        quiz = self.start_immediate()
        self.request('POST', f"/api/quizzes/{quiz['id']}/submit", {'answers': self.solutions(quiz['id'])})
        export = self.request('POST', '/api/exports', {}, 202)
        import time
        for _ in range(50):
            status = self.request('GET', f"/api/exports/{export['id']}")
            if status['status'] == 'ready':
                break
            time.sleep(0.1)
        self.assertEqual(status['status'], 'ready')
        req = urllib.request.Request(self.base + status['download_url'])
        with urllib.request.urlopen(req) as response:
            blob = response.read()
        names = ZipFile(io.BytesIO(blob)).namelist()
        self.assertIn('skill_state.csv', names)
        self.assertIn('remediations.csv', names)

    def test_legacy_demo_mode_is_unchanged(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        legacy = DemoApp(Path(directory.name) / 'legacy.sqlite3', lambda: self.now, phase3_poc=True)
        state = legacy.run(lambda data, now, db: __import__('demo_workflows').state_view(data, now, home=True))
        self.assertEqual(state['profile_mode'], 'demo')
        self.assertNotIn('skills', state['topics'][0])
        self.assertEqual(state['quiz_eligibility']['K10']['action'], 'study')


if __name__ == '__main__':
    unittest.main()
