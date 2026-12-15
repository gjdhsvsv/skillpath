"""Synthetic L1 evidence and upgrade checks. No profile files or external services."""

import sys
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI, seed
from demo_lifecycle import seal_reports
from demo_workflows import (
    ApiError, create_quiz, eligibility_for, history_page, make_preview, publish, state_view, submit_quiz, update_task,
)
from knowledge_tracking import observed_batches

START = datetime(2026, 12, 10, 18, 0, tzinfo=SHANGHAI)
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
ANSWERS = {
    'K01': [1, 0, 2], 'K02': [2, 0, 1], 'K03': [0, 2, 1], 'K04': [1, 0, 2],
    'K05': [1, 2, 0], 'K06': [0, 2, 1], 'K07': [1, 0, 2], 'K08': [1, 0, 2],
}


def issue(data, at, topic='K01', **entry):
    return create_quiz(data, {'topic_id': topic, **entry}, at)


def answer(data, paper, at, options=None):
    values = ANSWERS[paper['topic_id']] if options is None else options
    answers = {q['id']: value for q, value in zip(paper['questions'], values, strict=True)}
    return submit_quiz(data, data['quizzes'][paper['id']], answers, at)


def node(data, at, topic='K01'):
    return next(row for row in state_view(data, at, home=True)['topics'] if row['id'] == topic)


class FoundationTest(unittest.TestCase):
    def setUp(self):
        self.data = seed(START, learner=True)
        self.study, self.quiz = self.data['tasks']

    def immediate(self):
        update_task(self.data, self.study, 'complete', START - MINUTE)
        paper = issue(self.data, START, task_id=self.quiz['id'])
        self.assertEqual(answer(self.data, paper, START)['measurement'], 'immediate')
        return paper

    def reject(self, when, code, **entry):
        previous = deepcopy(self.data)
        with self.assertRaises(ApiError) as error:
            issue(self.data, when, **entry)
        self.assertEqual((error.exception.status, error.exception.code), (409, code))
        self.assertEqual(self.data, previous)

    def test_l1a_midnight_practice_is_visible_but_never_unlocks(self):
        before = START.replace(hour=23, minute=59, second=59)
        after = before + timedelta(seconds=2)
        for topic in ANSWERS:
            for when in (before, after):
                result = answer(self.data, issue(self.data, when, topic), when)
                self.assertEqual((result['correct'], result['measurement']), (3, 'practice'))
            view = node(self.data, after, topic)
            self.assertEqual((view['core_state'], view['score'], view['questions']), ('unassessed', None, 0))
        self.assertEqual(self.quiz['status'], 'planned')
        self.assertEqual(observed_batches(self.data, after), [])
        self.reject(after + DAY, 'foundation_immediate_required', review=True)
        state = state_view(self.data, after)
        self.assertEqual(state['report']['quiz_batches'], 0)
        self.assertEqual(state['report']['learning']['practice_activity']['questions'], 48)
        self.assertFalse(any(t['trend'] for t in state['report']['learning']['topics']))
        events = history_page(self.data, 'K01', after, {}, 1)['items']
        self.assertEqual([e['score'] for e in events], [None, None])
        plan = make_preview(self.data, {'topic_ids': ['K02']}, after)
        self.assertFalse(any(t['topic_id'] == 'K02' for t in plan['tasks']))
        self.assertTrue(any(t['knowledge_id'] == 'K02' for t in plan['backlog']))

    def test_l1b_all_review_entries_wait_then_share_the_first_paper(self):
        first = self.immediate()
        ready = START + DAY
        early = ready - MINUTE
        plan = make_preview(self.data, {'topic_ids': ['K01'], 'horizon': 'day'}, early)
        publish(self.data, plan, early)
        review = next(t for t in self.data['tasks'] if t['type'] == 'review')
        for entry in ({'review': True}, {'task_id': review['id']}, {'mode': 'daily'}):
            self.reject(early, 'review_interval_too_short', **entry)
        self.assertEqual(eligibility_for(self.data, 'K01', early)['earliest_at'], ready.isoformat())
        paper = issue(self.data, ready, review=True)
        self.assertEqual(paper, issue(self.data, ready + MINUTE, task_id=review['id']))
        self.assertEqual(first['questions'], paper['questions'])
        self.assertEqual(answer(self.data, paper, ready + MINUTE)['measurement'], 'delayed')
        self.assertEqual(review['status'], 'completed')
        view = node(self.data, ready + MINUTE)
        self.assertEqual((view['core_state'], view['score'], view['evidence_kind']), ('mastered', 100, 'fixed'))
        self.assertEqual(view['foundation_evidence']['basis_ids'], [first['id'], paper['id']])
        self.assertNotIn('formal_evidence', view)
        draft = make_preview(self.data, {'topic_ids': ['K02']}, ready + MINUTE)
        self.assertTrue(any(t['topic_id'] == 'K02' and t['type'] == 'study' for t in draft['tasks']))
        # After success the next review date is later than the 24-hour threshold.
        self.reject(ready + DAY + MINUTE, 'review_interval_too_short', review=True)
        gate = eligibility_for(self.data, 'K01', ready + DAY + MINUTE)
        self.assertEqual(gate['earliest_at'], (ready + 3 * DAY).replace(hour=0).isoformat())

    def test_l1c_feedback_postpones_review_and_skips_a_stale_plan(self):
        first = self.immediate()
        draft = make_preview(self.data, {'topic_ids': ['K01']}, START)
        self.assertEqual(draft['tasks'][0]['type'], 'review')
        practice = issue(self.data, START + timedelta(minutes=70))
        with self.assertRaises(ApiError):
            publish(self.data, draft, START + timedelta(minutes=70))
        feedback = START + timedelta(minutes=80)
        answer(self.data, practice, feedback)
        gate = eligibility_for(self.data, 'K01', START + DAY)
        self.assertEqual((gate['kind'], gate['action'], gate['earliest_at']), ('fixed', 'wait', (feedback + DAY).isoformat()))
        self.reject(feedback + DAY - MINUTE, 'review_interval_too_short', review=True)
        delayed = issue(self.data, feedback + DAY, review=True)
        answer(self.data, delayed, feedback + DAY)
        self.assertEqual([r['id'] for r in observed_batches(self.data, feedback + DAY)], [first['id'], delayed['id']])

    def test_l1c_restudy_recovers_an_interrupted_immediate_without_erasing_learning(self):
        update_task(self.data, self.study, 'complete', START)
        first_completion = self.study['completed_at']
        pending = issue(self.data, START, mode='daily')
        answer(self.data, issue(self.data, START), START)
        downgraded = answer(self.data, pending, START)
        self.assertEqual((downgraded['measurement'], downgraded['measurement_reason']),
                         ('practice', 'intervening_exposure'))
        self.assertEqual(self.quiz['status'], 'planned')
        self.reject(START, 'study_required', task_id=self.quiz['id'])
        gate = eligibility_for(self.data, 'K01', START)
        self.assertEqual((gate['action'], gate['task_id']), ('study', self.study['id']))
        update_task(self.data, self.study, 'restudy', START)
        self.assertEqual(self.study['completed_at'], first_completion)
        second = issue(self.data, START, task_id=self.quiz['id'])
        self.assertEqual(answer(self.data, second, START)['measurement'], 'immediate')
        row, = observed_batches(self.data, START)
        self.assertEqual(row['anchor_id'], self.study['restudy_events'][0]['id'])
        self.assertEqual(row['task_id'], self.quiz['id'])

    def test_l1d_old_practice_only_profile_reprojects_without_changing_a_seal_or_started_work(self):
        # The demo's retained fixed-paper rules reproduce the earlier projection on a copy.
        old = seed(START, learner=True)
        old['profile_mode'] = 'demo'
        for at in (START, START + DAY):
            answer(old, issue(old, at), at)
        now = datetime(2027, 1, 2, 10, tzinfo=SHANGHAI)
        seal_reports(old, now)
        sealed = old['report_history']['2026-12']
        sealed['version'] = 1
        for key in ('fixed_performance', 'practice_activity'):
            sealed['observed'].pop(key, None)
        self.assertEqual(node(old, now)['core_state'], 'mastered')
        publish(old, make_preview(old, {'topic_ids': ['K02'], 'horizon': 'day'}, now), now)
        pair = [t for t in old['tasks'] if t['topic_id'] == 'K02']
        self.assertEqual(len(pair), 2)
        for action in (None, 'start', 'lock'):
            with self.subTest(action=action):
                copy = deepcopy(old)
                study = next(t for t in copy['tasks'] if t['topic_id'] == 'K02' and t['type'] == 'study')
                if action:
                    update_task(copy, study, action, now)
                copy['profile_mode'] = 'learner'
                snapshot = deepcopy(copy)
                from preview_upgrade import differences
                diff = differences(copy, now)
                self.assertEqual(diff["changes"]["K01"]["before"]["core_state"], "mastered")
                self.assertEqual(diff["changes"]["K01"]["after"]["core_state"], "unassessed")
                self.assertEqual(diff["future"][0]["protected"], bool(action))
                self.assertEqual(node(copy, now)['core_state'], 'unassessed')
                seal_reports(copy, now)
                self.assertEqual(copy, snapshot)
                draft = make_preview(copy, {'topic_ids': ['K02']}, now)
                self.assertEqual(copy['tasks'], snapshot['tasks'])
                self.assertEqual(copy['history'], snapshot['history'])
                publish(copy, draft, now)
                held = [t for t in snapshot['tasks'] if t['topic_id'] == 'K02']
                self.assertEqual([t for t in copy['tasks'] if t['topic_id'] == 'K02'], held if action else [])
                self.assertEqual(copy['report_history'], old['report_history'])
                self.assertEqual(copy['evidence'], old['evidence'])

    def test_l1d_legacy_linked_pair_survives_but_orphan_review_does_not_unlock(self):
        for linked in (True, False):
            with self.subTest(linked=linked):
                old = seed(START, learner=True)
                old['profile_mode'] = 'demo'
                if linked:
                    update_task(old, old['tasks'][0], 'complete', START - MINUTE)
                first = issue(old, START, **({'task_id': 'intro-quiz'} if linked else {}))
                answer(old, first, START)
                paper = issue(old, START + DAY, review=True)
                # Check both an already graded record (without issued_at) and an open old paper.
                for pending in (True, False):
                    copy = deepcopy(old)
                    if pending:
                        copy['profile_mode'] = 'learner'
                    result = answer(copy, paper, START + DAY)
                    if pending:
                        self.assertEqual(result['measurement'], 'delayed' if linked else 'practice')
                    copy['profile_mode'] = 'learner'
                    view = node(copy, START + DAY)
                    self.assertEqual(view['core_state'], 'mastered' if linked else 'unassessed')
                    self.assertEqual(view['questions'], 6 if linked else 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
