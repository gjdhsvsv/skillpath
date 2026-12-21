"""Replay report decisions with synthetic answers, a test clock and isolated SQLite."""

import unittest
from datetime import timedelta

if __package__:
    from . import check_phase3_poc as poc
else:
    import check_phase3_poc as poc


class ReportDecisionTest(unittest.TestCase):
    def setUp(self):
        self.case = poc.PhaseThreePocTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def review(self, answers, topic="K10"):
        case = self.case
        immediate = case.start_immediate(topic)
        key = poc.K10 if topic == "K10" else poc.K09
        case.answer(immediate, key["immediate"])
        case.now += timedelta(hours=48)
        delayed = case.start_review(topic)
        return case.answer(delayed, answers)["state"]

    def test_practice_visible_but_cannot_replace_formal_results(self):
        case = self.case
        state = self.review(poc.K10["stop_errors"])
        before = case.official(state, "K10")
        self.assertEqual(before["recommendation"]["error_count"], 2)
        self.assertEqual(state["report"]["learning"]["practice_activity"]["questions"], 0)
        practice = case.issue(practice_error="range_stop_included")
        result = case.answer(practice, [[12, 9, 6]])
        self.assertEqual(case.answer(practice, [[12, 9, 6]]), result)
        activity = result["state"]["report"]["learning"]["practice_activity"]
        self.assertEqual((activity["correct"], activity["questions"], activity["basis_ids"]),
                         (1, 1, [practice["id"]]))
        self.assertEqual(case.topic_report(result["state"], "K10")["targeted_practice"], activity)
        original = case.issue()
        state = case.answer(original, [1, 0, 2])["state"]
        learning = state["report"]["learning"]
        self.assertEqual(learning["practice_activity"]["basis_ids"], [practice["id"], original["id"]])
        self.assertEqual(learning["practice_activity"]["questions"], 4)
        self.assertEqual(learning["performance"]["practice"]["questions"], 0)
        self.assertEqual(case.topic_report(state, "K10")["targeted_practice"], activity)
        self.assertEqual(case.official(state, "K10"), before)

    def test_one_matched_mistake_even_at_two_of_three(self):
        state = self.review([[4, 5, 6, 7, 8], [9, 6, 3], []])
        topic = self.case.topic_report(state, "K10")
        rec = topic["recommendation"]
        self.assertEqual(topic["formal_performance"]["delayed"]["correct"], 2)
        self.assertEqual((rec["kind"], rec["error_count"], rec["practice_error"]),
                         ("practice_error", 1, "range_stop_included"))
        self.assertEqual(rec["errors"][0]["id"], "K10-D01")
        self.assertEqual(state["quiz_eligibility"]["K10"]["action"], "exhausted")

    def test_mixed_errors_keep_separate_counts_and_first_tie_break(self):
        state = self.review([[4, 5, 6, 7, 8], [3, 6, 9], ""])
        rec = self.case.topic_report(state, "K10")["recommendation"]
        self.assertEqual(rec["error_counts"], {"range_stop_included": 1, "range_order_reversed": 1})
        self.assertEqual((rec["practice_error"], rec["error_count"]), ("range_stop_included", 1))
        self.assertEqual(len(rec["errors"]), 3)

    def test_blank_and_unclassified_are_not_stop_boundary_evidence(self):
        case = self.case
        state = self.review([" ", "?", None])
        rec = case.topic_report(state, "K10")["recommendation"]
        self.assertEqual((rec["kind"], rec["error_counts"]), ("review_answers", {}))
        self.assertNotIn("practice_error", rec)
        self.assertEqual([item["first_response"] for item in rec["errors"]], [" ", "?", None])
        for tag in ("no_response", "unclassified"):
            case.request("POST", "/api/quizzes", {"topic_id": "K10", "practice_error": tag}, 400)

    def test_k09_given_sequence_uses_its_own_exercise(self):
        case = self.case
        state = self.review([[5, 2], 7, 0], "K09")
        rec = case.topic_report(state, "K09")["recommendation"]
        self.assertEqual((rec["practice_error"], rec["error_count"]), ("for_drops_repeated_value", 1))
        quiz = case.issue("K09", practice_error=rec["practice_error"])
        self.assertEqual(quiz["form_id"], "K09-P01@v1")
        result = case.answer(quiz, [[9, 6, 9]])
        self.assertEqual(case.topic_report(result["state"], "K09")["targeted_practice"]["correct"], 1)

    def test_monthly_results_separate_from_mastery_window_and_prior_advice(self):
        case = self.case
        immediate = case.start_immediate("K10")
        case.answer(immediate, poc.K10["immediate"])
        case.now = case.now.replace(month=12, day=1)
        delayed = case.start_review()
        state = case.answer(delayed, poc.K10["stop_errors"])["state"]
        topic = case.topic_report(state, "K10")
        self.assertEqual([row["id"] for row in topic["formal_batches"]], [delayed["id"]])
        self.assertEqual([row["id"] for row in topic["window_batches"]], [delayed["id"], immediate["id"]])
        self.assertEqual(topic["formal_performance"]["immediate"]["questions"], 0)
        self.assertEqual(topic["formal_performance"]["delayed"]["questions"], 3)
        self.assertEqual(case.topic(state, "K10")["formal_evidence"]["questions"], 6)
        self.assertEqual(state["report_history"][0]["observed"]["formal_performance"]["immediate"]["questions"], 3)
        case.now = case.now.replace(year=2027, month=1)
        topic = case.topic_report(case.state(), "K10")
        self.assertEqual(topic["formal_batches"], [])
        self.assertEqual(topic["recommendation"]["batch"]["id"], delayed["id"])

    def test_valid_midnight_submission_counts_on_submission_date(self):
        case = self.case
        case.now = case.now.replace(day=30, hour=23, minute=55)
        case.server.app = case.app(case.directory / "november-30.sqlite3")
        quiz = case.start_immediate("K10")
        case.now += timedelta(minutes=5)
        result = case.answer(quiz, poc.K10["immediate"])
        case.assert_grade(result, "immediate", 3)
        batch, = case.topic_report(result["state"], "K10")["formal_batches"]
        self.assertTrue(batch["issued_at"].startswith("2026-11-30T23:56"))
        self.assertTrue(batch["submitted_at"].startswith("2026-12-01T00:01"))
        self.assertEqual(batch["date"], "2026-12-01")
        case.now += timedelta(minutes=4)
        state = case.state()
        self.assertEqual(state["report_history"][0]["observed"]["performance"]["immediate"]["questions"], 0)
        self.assertEqual(state["report"]["learning"]["formal_performance"]["immediate"]["questions"], 3)

    def test_pending_advice_uses_issue_eligibility(self):
        case = self.case
        case.answer(case.start_immediate("K10"), poc.K10["immediate"])

        def check_action(action, expected):
            state = case.state()
            self.assertEqual(case.topic(state, "K10")["review"]["state"], "due")
            self.assertEqual(state["quiz_eligibility"]["K10"]["action"], action)
            self.assertEqual(case.topic_report(state, "K10")["recommendation"], {"kind": expected, "basis": None})

        case.now += timedelta(hours=23, minutes=59)
        check_action("wait", "wait_for_review")
        case.now += timedelta(minutes=1)
        check_action("review", "start_review")
        case.start_review()
        check_action("resume", "resume")
        case.now += timedelta(minutes=31)
        check_action("exhausted", "exhausted")

    def test_poc_practice_never_supplies_formal_evidence_before_first_quiz(self):
        case = self.case
        initial = case.state()
        for key in ("K09", "K10"):
            node = case.topic(initial, key)
            self.assertEqual((node["score"], node["core_state"]), (None, "unassessed"))
            self.assertEqual(case.topic_report(initial, key)["recommendation"]["kind"], "study")
        for _ in range(2):
            case.answer(case.issue("K10"), [1, 0, 2])
            case.now += timedelta(days=1)
        state = case.state()
        node = case.topic(state, "K10")
        topic = case.topic_report(state, "K10")
        self.assertEqual((node["score"], node["core_state"]), (None, "unassessed"))
        self.assertNotIn("K10", state["report"]["strong_topics"])
        self.assertEqual((topic["trend"], topic["window_batches"]), ([], []))
        self.assertEqual(topic["recommendation"]["kind"], "blocked")
        activity = state["report"]["learning"]["practice_activity"]
        self.assertEqual((activity["correct"], activity["questions"]), (6, 6))
        case.now = case.now.replace(month=12, day=1)
        observed = case.state()["report_history"][0]["observed"]
        self.assertEqual(observed["performance"]["practice"]["questions"], 0)
        self.assertEqual(observed["formal_performance"]["immediate"]["questions"], 0)

    def test_first_study_distinguishes_practice_order_at_same_clock_tick(self):
        case = self.case
        study, task = poc.TASKS["K10"]
        path = f"/api/tasks/{study}"
        control = case.fork_profile("study-before-practice")
        case.answer(case.issue(), [1, 0, 2])
        state = case.request("PATCH", path, {"action": "complete"})
        self.assertEqual(state["quiz_eligibility"]["K10"]["action"], "immediate")
        self.assertEqual(case.topic_report(state, "K10")["recommendation"]["kind"], "immediate")
        quiz = case.issue(mode="daily", formal=True, task_id=task)
        result = case.answer(quiz, poc.K10["immediate"])
        case.assert_grade(result, "immediate", 3)
        batch, = case.topic_report(result["state"], "K10")["formal_batches"]
        self.assertEqual(batch["anchor_id"], study)

        case.server.app = control
        case.request("PATCH", path, {"action": "complete"})
        case.answer(case.issue(), [1, 0, 2])
        # A retry of the initial completion must not erase later practice.
        state = case.request("PATCH", path, {"action": "complete"})
        self.assertEqual(state["quiz_eligibility"]["K10"]["action"], "study")
        case.denied("formal_study_required", task_id=task, formal=True)

    def test_legacy_poc_keeps_a_previously_sealed_practice_count(self):
        case = self.case

        def legacy_profile(data, _now, _db):
            # Reproduce pre-enrollment filtering for one month in the temporary database.
            data["formal_plan"] = False
            data.pop("phase3_topics", None)
            data.pop("admission", None)
            for task in data["tasks"] + data["history"][0]["tasks"]:
                task.pop("formal_required", None)
                task.pop("pair_id", None)

        case.server.app.run(legacy_profile)
        case.answer(case.issue(), [1, 0, 2])
        case.now = case.now.replace(month=12, day=1)
        closed = case.state()["report_history"][0]
        self.assertEqual(closed["observed"]["performance"]["practice"]["questions"], 3)
        case.server.app.run(lambda data, _now, _db: data.pop("formal_plan"))
        case.server.app = case.app(case.db)
        state = case.state()
        self.assertEqual(case.topic(state, "K10")["core_state"], "unassessed")
        self.assertEqual(case.topic(state, "K09")["core_state"], "unassessed")
        self.assertEqual(state["report_history"][0], closed)

    def test_restudy_at_same_clock_tick_keeps_later_exposures(self):
        case = self.case
        study, task = poc.TASKS["K10"]
        path = f"/api/tasks/{study}"
        case.request("PATCH", path, {"action": "complete"})
        case.now += timedelta(minutes=1)
        case.answer(case.issue(), [1, 0, 2])
        old = case.issue()
        state = case.request("PATCH", path, {"action": "restudy"})
        timeline = case.topic(state, "K10")["evidence_timeline"]
        original, renewed = [event for event in timeline if event.get("task_id") == study]
        self.assertNotEqual(original["id"], renewed["id"])
        self.assertTrue(renewed["restudy"])
        self.assertEqual(state["quiz_eligibility"]["K10"]["action"], "immediate")
        quiz = case.issue(mode="daily", formal=True, task_id=task)
        control = case.fork_profile("after-restudy")
        pending = case.fork_profile("late-feedback")
        result = case.answer(quiz, poc.K10["immediate"])
        case.assert_grade(result, "immediate", 3)
        batch, = case.topic_report(result["state"], "K10")["formal_batches"]
        self.assertEqual(batch["anchor_id"], renewed["id"])

        case.server.app = control
        case.issue()
        result = case.answer(quiz, poc.K10["immediate"])
        case.assert_grade(result, "practice", 3, formal=False)
        self.assertEqual(result["measurement_reason"], "intervening_exposure")

        case.server.app = pending
        case.answer(old, [1, 0, 2])
        result = case.answer(quiz, poc.K10["immediate"])
        case.assert_grade(result, "practice", 3, formal=False)
        self.assertEqual(result["measurement_reason"], "intervening_exposure")


if __name__ == "__main__":
    unittest.main()
