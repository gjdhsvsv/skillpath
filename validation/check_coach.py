"""Coach core checks: generators, BKT/FSRS model, remediation state machine."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

import item_generators as ig
import mastery_model as mm
import remediation as rm
from demo_data import SHANGHAI

NOW = datetime(2026, 12, 25, 18, 30, tzinfo=SHANGHAI)


class GeneratorTest(unittest.TestCase):
    def test_fingerprints_unique_for_100_seeds(self):
        seen = {ig.generate('range_stop_pos', seed, scaffold='L3')['fingerprint'] for seed in range(100)}
        self.assertEqual(len(seen), 100)

    def test_next_unseen_skips_issued(self):
        issued = {ig.generate('range_stop_pos', seed, scaffold='L3')['fingerprint'] for seed in range(10)}
        item = ig.next_unseen('range_stop_pos', 0, issued, scaffold='L3')
        self.assertNotIn(item['fingerprint'], issued)

    def test_scaffold_mapping(self):
        short = ig.generate('range_stop_pos', 1, scaffold='L0')
        code = ig.generate('range_stop_pos', 1, scaffold='L3')
        self.assertEqual(short['kind'], 'predict_output')
        self.assertEqual(code['kind'], 'write_function')
        self.assertIn('____', ig.generate('range_stop_pos', 1, scaffold='L2')['starter'])

    def test_short_answer_grading_and_error_tag(self):
        item = ig.generate('range_stop_pos', 3, scaffold='L0')
        correct = ig.grade_short(item, str(item['answer']))
        self.assertTrue(correct['correct'])
        wrong = item['misconceptions'].get(str([*item['answer'], item['answer'][-1] + 1]))
        if wrong:
            graded = ig.grade_short(item, wrong)
            self.assertFalse(graded['correct'])

    def test_k11_to_k24_have_no_template(self):
        import coach
        for topic in ('K11', 'K15', 'K24'):
            self.assertEqual(coach.skills_for_topic(topic), [])

    def test_visible_and_hidden_tests_differ(self):
        for template_id in ig.TEMPLATES:
            item = ig.generate(template_id, 5, scaffold='L3')
            if item['kind'] == 'predict_output':
                continue
            visible = {t['input'] for t in item['visible_tests']}
            hidden = {t['input'] for t in item['hidden_tests']}
            with self.subTest(template=template_id):
                self.assertTrue(hidden - visible)


class MasteryModelTest(unittest.TestCase):
    def test_bkt_monotonic_on_correct(self):
        states = {}
        p = 0.0
        for index in range(5):
            at = NOW + timedelta(days=index)
            mm.update_skill(states, 'S10.1', True, scaffold='L3', weight=1.0, at=at,
                            formal_independent=True, evidence_day=at.date().isoformat())
            self.assertGreaterEqual(states['S10.1']['p_learned'], p)
            p = states['S10.1']['p_learned']

    def test_mastered_requires_independent_success(self):
        state = mm.new_state()
        state['p_learned'] = 0.99
        state['attempts'] = 1
        self.assertEqual(mm.state_of(state, NOW), 'learning')
        state['independent_success_at'] = NOW.isoformat()
        state['evidence_days'] = [NOW.date().isoformat()]
        self.assertEqual(mm.state_of(state, NOW), 'mastered')

    def test_independent_failure_weakens(self):
        states = {}
        for day in range(3):
            at = NOW + timedelta(days=day)
            mm.update_skill(states, 'S10.1', True, scaffold='L3', weight=1.0, at=at,
                            formal_independent=True, evidence_day=at.date().isoformat())
        self.assertEqual(mm.state_of(states['S10.1'], NOW + timedelta(days=2)), 'mastered')
        at = NOW + timedelta(days=3)
        mm.update_skill(states, 'S10.1', False, scaffold='L3', weight=1.0, at=at,
                        error_tag='range_stop_included', formal_independent=True,
                        evidence_day=at.date().isoformat())
        self.assertEqual(mm.state_of(states['S10.1'], at), 'weakened')

    def test_practice_never_unlocks(self):
        states = {}
        for index in range(10):
            at = NOW + timedelta(minutes=index)
            mm.update_skill(states, 'S10.1', True, scaffold='L0', weight=0.3, at=at,
                            formal_independent=False, evidence_day=at.date().isoformat())
        self.assertNotEqual(mm.state_of(states['S10.1'], NOW), 'mastered')

    def test_fsrs_success_and_failure(self):
        self.assertGreater(mm.fsrs_update(1.0, True, 1.0), 1.0)
        self.assertEqual(mm.fsrs_update(1.0, False, 1.0), 0.5)

    def test_next_review_has_24h_floor(self):
        entry = mm.new_state()
        entry.update(attempts=1, last_attempt_at=NOW.isoformat(), stability=0.1)
        self.assertEqual(mm.next_review_at(entry, NOW), NOW + timedelta(hours=24))

    def test_predicted_recall_formula(self):
        # R(t) = (1 + t / (9S))^-1 ; at t = S the target recall is 0.9.
        self.assertAlmostEqual(mm.predicted_recall(2.0, 2.0), 0.9, places=6)
        self.assertAlmostEqual(mm.predicted_recall(1.0, 9.0), 0.5, places=6)


class RemediationTest(unittest.TestCase):
    def open(self, data):
        return rm.open_remediation(data, error_tag='range_stop_included', skill_id='S10.1',
                                   quiz_id='q1', now=NOW)

    def test_open_and_reuse(self):
        data = {}
        first = self.open(data)
        second = self.open(data)
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(first['status'], 'open')

    def test_pass_resolves(self):
        data = {}
        remediation = self.open(data)
        rm.submit_retest(data, remediation, True, NOW)
        self.assertEqual(remediation['status'], 'resolved')
        self.assertTrue(rm.resolved(data, remediation['id']))

    def test_two_failures_escalate(self):
        data = {}
        remediation = self.open(data)
        rm.submit_retest(data, remediation, False, NOW)
        self.assertEqual((remediation['status'], remediation['round']), ('open', 2))
        rm.submit_retest(data, remediation, False, NOW)
        self.assertEqual(remediation['status'], 'escalated')


if __name__ == '__main__':
    unittest.main()
