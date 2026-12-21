"""A4/A5 regressions with the real HTTP routes, a fixed clock and isolated SQLite profiles."""
import unittest
from datetime import timedelta

if __package__:
    from . import check_phase3_poc as poc
else:
    import check_phase3_poc as poc

from demo_data import admission_view, formal_task, seed
from demo_server import DemoApp
from demo_workflows import ApiError, make_preview, publish, update_task
from reference_rules import minute


class PlanPairingTest(unittest.TestCase):
    setUp = poc.PhaseThreePocTest.setUp
    close_server = poc.PhaseThreePocTest.close_server
    app = poc.PhaseThreePocTest.app
    request = poc.PhaseThreePocTest.request
    state = poc.PhaseThreePocTest.state
    answer = poc.demo_api.DemoApiTest.answer
    issue = poc.PhaseThreePocTest.issue

    def preview(self, **body):
        return self.request('POST', '/api/plans/preview', body, 201)

    def publish(self, draft, code=200):
        return self.request('POST', f"/api/plans/{draft['id']}/publish", {}, code)

    def edit(self, task, action='complete', code=200):
        return self.request('PATCH', '/api/tasks/' + task['id'], {'action': action}, code)

    def pair(self, state, topic):
        rows = sorted([row for row in state['tasks'] if row['topic_id'] == topic
                       and row['type'] in ('study', 'quiz')], key=lambda row: row['start'])
        self.assertEqual([row['type'] for row in rows], ['study', 'quiz'])
        study, quiz = rows
        self.assertTrue(study['formal_required'] and quiz['formal_required'])
        self.assertEqual(study['date'], quiz['date'])
        self.assertEqual(study['pair_id'], quiz['pair_id'])
        self.assertEqual(quiz['depends_on_task_ids'], [study['id']])
        self.assertEqual(study['end'], quiz['start'])
        self.assertEqual([minute(row['end']) - minute(row['start']) for row in rows], [25, 10])
        return rows

    def test_week_preview_publish_revert_and_unchanged_prior_snapshot(self):
        original = self.state()
        self.assertEqual(original['availability']['weekly']['1'], [['19:00', '20:30']])
        draft = self.preview(horizon='week')
        self.assertEqual(len(draft['replaced_task_ids']), 5)
        for topic in ('K09', 'K10'):
            self.pair(draft, topic)
        published = self.publish(draft)
        self.assertEqual(published['plan']['version'], 2)
        self.publish(draft, 409)
        reverted = self.request('POST', '/api/plans/revert', {})
        self.assertEqual(reverted['tasks'], original['tasks'])
        self.assertEqual(reverted['plan']['version'], 3)
        self.assertEqual(reverted['topics'], original['topics'])

    def test_insufficient_capacity_never_splits_a_pair(self):
        availability = self.state()['availability']
        for end, count in (('19:43', 0), ('19:44', 1), ('20:10', 1), ('20:30', 2)):
            with self.subTest(end=end):
                availability['exceptions'][self.now.date().isoformat()] = [['19:00', end]]
                self.request('PUT', '/api/availability', availability)
                draft = self.preview(horizon='day')
                topics = {task['topic_id'] for task in draft['tasks'] if task.get('formal_required')}
                self.assertEqual(len(topics), count)
                for topic in topics:
                    self.pair(draft, topic)
                for topic in {'K09', 'K10'} - topics:
                    reason = next(row['reason'] for row in draft['backlog'] if row['knowledge_id'] == topic)
                    self.assertIn('成组', reason)
                    self.assertIn('80%', reason)
                self.assertEqual(self.state()['availability'], availability)

    def test_completed_study_then_live_issue_freezes_the_original_pair(self):
        original = self.publish(self.preview())
        study, task = self.pair(original, 'K10')
        self.edit(study)
        before_issue = self.preview()
        self.assertNotIn(task['id'], before_issue['replaced_task_ids'])
        self.assertIn(task['id'], [item['id'] for item in before_issue['protected_quizzes']])
        paper = self.issue('K10', mode='daily', task_id=task['id'], formal=True)
        self.publish(before_issue, 409)
        self.edit(task, 'skip', 409)
        held = self.preview()
        self.assertIn('已发卷', held['explanation'])
        self.assertFalse({task['id'], study['id']} & set(held['replaced_task_ids']))
        published = self.publish(held)
        self.assertEqual(self.pair(published, 'K10')[1]['id'], task['id'])
        for _ in range(2):
            # Reverting again must not restore an older copy with a different ID.
            reverted = self.request('POST', '/api/plans/revert', {})
            self.assertEqual(self.pair(reverted, 'K10')[1]['id'], task['id'])
        result = self.answer(paper, poc.K10['immediate'])
        self.assertTrue(result['formal'])
        self.assertEqual(result['measurement'], 'immediate')
        self.assertEqual(self.pair(result['state'], 'K10')[1]['status'], 'completed')

    def test_elapsed_minutes_and_locked_pairs_still_consume_capacity(self):
        _, quiz = self.pair(self.state(), 'K10')
        self.edit(quiz, 'lock')
        self.now = self.now.replace(hour=19, minute=34)
        preview = self.preview(horizon='day')
        self.assertNotIn(quiz['id'], preview['replaced_task_ids'])
        self.assertEqual({row['topic_id'] for row in preview['tasks']}, {'K09'})
        today = [row for row in self.publish(preview)['tasks'] if row['date'] == self.now.date().isoformat()]
        self.assertEqual(sum(minute(row['end']) - minute(row['start']) for row in today), 70)

    def test_review_planned_after_exact_delay_and_cannot_be_manually_completed(self):
        self.now = self.now.replace(hour=19, minute=50, second=1)
        study, task = self.pair(self.state(), 'K10')
        self.edit(study)
        paper = self.issue('K10', mode='daily', task_id=task['id'], formal=True)
        self.answer(paper, poc.K10['immediate'])
        draft = self.preview()
        review = next(row for row in draft['tasks'] if row['topic_id'] == 'K10')
        self.assertEqual((review['type'], review['date'], review['start']), ('review', '2026-11-20', '19:51'))
        self.assertTrue(review['formal_required'])
        # Merely opening another exercise also postpones the earliest eligible review.
        self.now += timedelta(minutes=2)
        self.issue('K10')
        self.publish(draft, 409)
        draft = self.preview()
        review = next(row for row in draft['tasks'] if row['topic_id'] == 'K10')
        self.assertEqual(review['start'], '19:53')
        self.publish(draft)
        self.now += timedelta(days=1)
        self.edit(review, 'complete', 409)
        delayed = self.issue('K10', mode='daily', review=True, formal=True)
        self.assertEqual(delayed['task_id'], review['id'])
        self.edit(review, 'complete', 409)
        self.assertTrue(self.answer(delayed, poc.K10['delayed'])['formal'])

    def test_revert_when_prior_slot_occupied_and_expired_form_not_rescheduled(self):
        current = self.publish(self.preview())
        study, quiz = self.pair(current, 'K10')
        self.edit(study)
        paper = self.issue('K10', mode='daily', task_id=quiz['id'], formal=True)
        restored = self.request('POST', '/api/plans/revert', {})
        self.assertEqual(self.pair(restored, 'K10')[1]['id'], quiz['id'])
        self.assertIn('K09', [item['knowledge_id'] for item in restored['plan']['backlog']])
        self.now += timedelta(days=1)
        self.answer(paper, poc.K10['immediate'], 409)
        preview = self.preview()
        self.assertFalse(any(row['topic_id'] == 'K10' for row in preview['tasks']))
        self.assertTrue(any(row['knowledge_id'] == 'K10' and '新题' in row['reason'] for row in preview['backlog']))

    def test_ordinary_task_with_no_study_is_also_frozen_until_quiz_expiry(self):
        self.server.app = DemoApp(self.directory / 'ordinary.db', lambda: self.now)
        task = next(row for row in self.state()['tasks'] if row['id'] == 'sample-task-3')
        self.assertFalse(task.get('formal_required'))
        old = self.preview()
        quiz = self.issue('K10', mode='daily', task_id=task['id'])
        self.publish(old, 409)
        held = self.preview()
        self.assertNotIn(task['id'], held['replaced_task_ids'])
        self.publish(held)
        result = self.answer(quiz, [1, 0, 2])
        self.assertEqual(result['correct'], 3)
        self.assertNotIn('formal', result)

    def test_demo_and_clean_admission_support_both_orders_without_granting_mastery(self):
        for learner in (False, True):
            for first in ('K09', 'K10'):
                with self.subTest(learner=learner, first=first):
                    db = self.directory / f'{learner}-{first}.db'
                    self.server.app = DemoApp(db, lambda: self.now, learner=learner, admitted=learner, phase3_poc=not learner)
                    state = self.state()
                    self.assertTrue(state['admission']['active'])
                    if learner:
                        self.assertEqual(state['profile_mode'], 'learner')
                        self.assertEqual(state['admission']['source'], 'operator_confirmed')
                        self.assertEqual(state['logs'], [])
                        self.assertEqual(state['report']['quiz_batches'], 0)
                        self.assertTrue(all(row['score'] is None for row in state['topics']))
                    for topic in (first, 'K10' if first == 'K09' else 'K09'):
                        study, quiz = self.pair(state, topic)
                        self.edit(study)
                        paper = self.issue(topic, mode='daily', task_id=quiz['id'], formal=True)
                        key = poc.K09 if topic == 'K09' else poc.K10
                        state = self.answer(paper, key['immediate'])['state']
                        node = next(row for row in state['topics'] if row['id'] == topic)
                        self.assertEqual((node['score'], node['core_state']), (100, 'learning'))
                    self.assertEqual(state['report']['learning']['formal_performance']['immediate']['questions'], 6)

    def test_free_practice_cannot_replace_prerequisite_evidence(self):
        self.server.app = DemoApp(self.directory / 'practice.db', lambda: self.now, learner=True)
        for _ in range(2):
            self.answer(self.issue('K09'), [0, 2, 1])
            self.now += timedelta(days=1)
        state = self.state()
        k09 = next(row for row in state['topics'] if row['id'] == 'K09')
        self.assertEqual((k09['core_state'], k09['score']), ('unassessed', None))
        self.assertEqual(state['report']['learning']['formal_performance']['immediate']['questions'], 0)
        self.assertTrue(any(row['knowledge_id'] == 'K10' and 'K09' in row['reason']
                            for row in self.preview()['backlog']))

    def test_unadmitted_learner_can_reach_k10_by_real_prerequisite_work(self):
        self.server.app = DemoApp(self.directory / 'clean.db', lambda: self.now, learner=True)
        state = self.state()
        self.assertIsNone(state['admission'])
        self.assertEqual({row['topic_id'] for row in state['tasks']}, {'K01'})
        self.assertEqual(state['report']['quiz_batches'], 0)
        keys = {'K01': [1, 0, 2], 'K02': [2, 0, 1], 'K03': [0, 2, 1], 'K06': [0, 2, 1]}
        for _ in range(14):
            state = self.publish(self.preview(horizon='day'))
            today = [task for task in state['tasks'] if task['date'] == state['today']]
            for task in today:
                topic = task['topic_id']
                if task['type'] == 'study':
                    self.edit(task)
                    if topic == 'K10':
                        mastered = {node['id'] for node in state['topics'] if node['core_state'] == 'mastered'}
                        self.assertTrue({'K01', 'K02', 'K03', 'K06', 'K09'} <= mastered)
                        return
                else:
                    quiz = self.issue(topic, mode='daily', task_id=task['id'], formal=bool(task.get('formal_required')))
                    cohort = 'delayed' if task['type'] == 'review' else 'immediate'
                    answers = poc.K09[cohort] if topic == 'K09' else keys[topic]
                    self.answer(quiz, answers)
            self.now += timedelta(days=1)
        self.fail('The learner never reached K10 through the prerequisite path')

    def test_legacy_marker_and_scoped_expiring_admission(self):
        old = seed(self.now, phase3_poc=True)
        for key in ('profile_mode', 'formal_plan', 'admission'):
            del old[key]
        for task in old['tasks']:
            task.pop('formal_required', None)
            task.pop('pair_id', None)
        self.assertTrue(formal_task(old, old['tasks'][1]))
        self.assertFalse(formal_task(seed(self.now), old['tasks'][1]))
        self.assertEqual(admission_view(old, self.now)['source'], 'demo')
        update_task(old, old['tasks'][0], 'complete', self.now)
        self.assertNotIn('sample-task-3', make_preview(old, {}, self.now)['replaced_task_ids'])
        clean = seed(self.now, learner=True, admitted=True)
        k12 = make_preview(clean, {'topic_ids': ['K12']}, self.now)
        self.assertTrue(any(row['knowledge_id'] == 'K12' and 'K09' in row['reason'] for row in k12['backlog']))
        expired = self.now + timedelta(days=21)
        self.assertFalse(admission_view(clean, expired)['active'])
        for data in (clean, seed(self.now, phase3_poc=True)):
            with self.assertRaises(ApiError):
                update_task(data, data['tasks'][0], 'complete', expired)
        draft = make_preview(clean, {}, self.now)
        draft['tasks'].pop()
        with self.assertRaises(ApiError):
            publish(clean, draft, self.now)

    def test_restudy_keeps_first_completion_and_recovers_same_tick(self):
        study, quiz = self.pair(self.state(), 'K10')
        original = self.pair(self.edit(study), 'K10')[0]
        self.now += timedelta(minutes=2)
        self.answer(self.issue('K10'), [1, 0, 2])
        state = self.edit(study, 'restudy')
        refreshed = self.pair(state, 'K10')[0]
        self.assertEqual(refreshed['completed_at'], original['completed_at'])
        self.assertEqual(len(refreshed['restudy_events']), 1)
        self.assertEqual(state['quiz_eligibility']['K10']['action'], 'immediate')
        self.edit(study, 'restudy', 409)
        paper = self.issue('K10', mode='daily', task_id=quiz['id'], formal=True)
        self.assertTrue(self.answer(paper, poc.K10['immediate'])['formal'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
