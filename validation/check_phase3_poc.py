"""Exercise the SkillPath phase-three PoC through HTTP against temporary SQLite."""
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

if __package__:
    from . import check_demo_api as demo_api
    from . import check_phase3_multi as multi
else:
    import check_demo_api as demo_api
    import check_phase3_multi as multi

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer


# Independent copies of the frozen v1 scoring key in phase3/questions.md.
K10 = {
    "immediate": [[2, 3, 4, 5], [8, 6, 4], []],
    "delayed": [[4, 5, 6, 7], [9, 6, 3], []],
    "stop_errors": [[4, 5, 6, 7, 8], [9, 6, 3, 0], []],
}
K09 = {
    "immediate": [[7, 4, 7], 6, 0],
    "delayed": [[5, 2, 5], 7, 0],
}
TASKS = {
    "K10": ("sample-task-1", "sample-task-3"),
    "K09": ("poc-k09-study", "poc-k09-quiz"),
}


class PhaseThreePocTest(unittest.TestCase):
    request = demo_api.DemoApiTest.request
    concurrent_posts = demo_api.DemoApiTest.concurrent_posts
    close_server = demo_api.DemoApiTest.close_server
    export = demo_api.DemoApiTest.export

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.db = self.directory / "poc.sqlite3"
        self.now = datetime(2026, 11, 19, 18, 30, tzinfo=SHANGHAI)
        self.server = DemoServer(("127.0.0.1", 0), self.app(self.db))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.close_server)

    def app(self, path):
        return DemoApp(path, lambda: self.now, phase3_poc=True)

    def fork_profile(self, name):
        # SQLite's backup API copies the exact committed history while the test server is live.
        target = self.directory / (name + ".sqlite3")
        with closing(sqlite3.connect(self.db)) as source, closing(sqlite3.connect(target)) as destination:
            source.backup(destination)
        return self.app(target)

    def state(self):
        return self.request("GET", "/api/state")

    def gate(self, topic="K10"):
        return self.state()["quiz_eligibility"][topic]

    def issued(self):
        return self.server.app.run(lambda data, _now, _db: list(data["quizzes"]))

    def denied(self, code, topic="K10", **entry):
        error = self.request("POST", "/api/quizzes", {"topic_id": topic, **entry}, 409)
        self.assertEqual(error["error"]["code"], code)
        self.assertNotIn("questions", error)
        return error["error"]["message"]

    def issue(self, topic="K10", **entry):
        return self.request("POST", "/api/quizzes", {"topic_id": topic, **entry}, 201)

    def start_immediate(self, topic):
        study_task, quiz_task = TASKS[topic]
        self.request("PATCH", f"/api/tasks/{study_task}", {"action": "complete"})
        self.now += timedelta(minutes=1)
        return self.issue(topic, mode="daily", task_id=quiz_task, formal=True)

    def start_review(self, topic="K10"):
        return self.issue(topic, mode="daily", review=True, formal=True)

    def submit_path(self, quiz):
        return f"/api/quizzes/{quiz['id']}/submit"

    def answer_body(self, quiz, answers):
        return {"answers": dict(zip((row["id"] for row in quiz["questions"]), answers, strict=True))}

    def answer(self, quiz, answers, code=200):
        return self.request("POST", self.submit_path(quiz), self.answer_body(quiz, answers), code)

    def topic(self, state, key):
        return next(row for row in state["topics"] if row["id"] == key)

    def topic_report(self, state, key):
        return next(row for row in state["report"]["learning"]["topics"] if row["topic_id"] == key)

    def assert_grade(self, result, measurement, correct, total=3, *, formal=True):
        self.assertEqual((result["measurement"], result["correct"], result["total"]), (measurement, correct, total))
        self.assertIs(result["formal"], formal)

    def assert_form(self, quiz, form, question_ids, kinds):
        self.assertEqual(quiz["form_id"], form)
        self.assertEqual([row["id"] for row in quiz["questions"]], question_ids)
        self.assertEqual([row["version"] for row in quiz["questions"]], ["v1"] * len(question_ids))
        self.assertEqual([row["answer_kind"] for row in quiz["questions"]], kinds)
        for row in quiz["questions"]:
            self.assertFalse({"answer", "signals", "expected", "mistakes", "errors", "wrong_answers"} & row.keys())

    def assert_formal_counts(self, cohorts, immediate_correct, delayed_correct):
        for name, correct in (("immediate", immediate_correct), ("delayed", delayed_correct)):
            row = cohorts[name]
            self.assertEqual((row["batches"], row["correct"], row["questions"]), (1, correct, 3))

    def official(self, state, key):
        node = self.topic(state, key)
        report = self.topic_report(state, key)
        return {
            "mastery": (node["score"], node["core_state"], node["formal_evidence"], node["evidence"]),
            "trend": report["trend"],
            "formal_batches": report["formal_batches"],
            "recommendation": report["recommendation"],
            "cohorts": report["formal_performance"],
            "monthly": state["report"]["learning"]["formal_performance"],
        }

    def test_k10_p0_practice_does_not_change_formal_evidence_or_seal(self):
        immediate = self.start_immediate("K10")
        self.assert_form(immediate, "K10-I@v1", ["K10-I01", "K10-I02", "K10-I03"], ["integer_list"] * 3)
        self.assert_grade(self.answer(immediate, K10["immediate"]), "immediate", 3)

        self.now += timedelta(hours=48)
        delayed = self.start_review()
        self.assert_form(delayed, "K10-D@v1", ["K10-D01", "K10-D02", "K10-D03"], ["integer_list"] * 3)
        result = self.answer(delayed, K10["stop_errors"])
        self.assert_grade(result, "delayed", 1)
        self.assertEqual(self.answer(delayed, K10["stop_errors"]), result)
        before = self.official(result["state"], "K10")
        self.assertEqual(before["mastery"][:2], (66.7, "learning"))
        self.assertEqual((before["mastery"][2]["correct"], before["mastery"][2]["questions"]), (4, 6))
        self.assertEqual(before["trend"][-1]["batch_id"], delayed["id"])
        self.assert_formal_counts(before["cohorts"], 3, 1)
        self.assert_formal_counts(before["monthly"], 3, 1)
        rec = before["recommendation"]
        self.assertEqual((rec["kind"], rec["basis"], rec["practice_error"]),
                         ("practice_error", delayed["id"], "range_stop_included"))
        batch = next(row for row in before["formal_batches"] if row["id"] == delayed["id"])
        self.assertIs(batch["seen_before"], False)
        self.assertIs(batch["hinted"], False)
        self.assertEqual(batch["form_id"], "K10-D@v1")
        self.assertEqual(
            [(item["id"], item["version"], item["first_response"], item["error_tag"])
             for item in batch["items"] if not item["correct"]],
            [("K10-D01", "v1", [4, 5, 6, 7, 8], "range_stop_included"),
             ("K10-D02", "v1", [9, 6, 3, 0], "range_stop_included")],
        )

        comparison = self.fork_profile("seal-without-practice")
        self.now += timedelta(hours=1)
        # The study's paper original stays offline. Use the public legacy self-quiz
        # here as an additional regression for a same-day 3/3 actually submitted.
        original = self.issue()
        rebrush = self.answer(original, [1, 0, 2])
        self.assertEqual((rebrush["measurement"], rebrush["correct"], rebrush["total"]), ("practice", 3, 3))
        self.assertNotIn("formal", rebrush)
        self.assertEqual(self.official(self.state(), "K10"), before)
        practice = self.issue(practice_error=rec["practice_error"])
        self.assert_form(practice, "K10-P01@v1", ["K10-P01"], ["integer_list"])
        self.assert_grade(self.answer(practice, [[12, 9, 6]]), "practice", 1, 1, formal=False)
        self.assertEqual(self.official(self.state(), "K10"), before)

        self.now = datetime(2026, 12, 1, 0, 5, tzinfo=SHANGHAI)
        with_practice = self.state()["report_history"][0]
        original_app = self.server.app
        self.server.app = comparison
        try:
            without_practice = self.state()["report_history"][0]
        finally:
            self.server.app = original_app
        self.assertEqual(with_practice["month"], "2026-11")
        self.assert_formal_counts(with_practice["observed"]["performance"], 3, 1)
        self.assert_formal_counts(with_practice["observed"]["formal_performance"], 3, 1)
        # Only the separate activity counters may change in a version 2 seal.
        self.assertEqual(with_practice["observed"].pop("practice_activity"),
                         {"correct": 4, "questions": 4, "batches": 2, "rate": 100})
        self.assertEqual(without_practice["observed"].pop("practice_activity"),
                         {"correct": 0, "questions": 0, "batches": 0, "rate": None})
        self.assertNotIn("basis_ids", json.dumps(with_practice["observed"]))
        self.assertEqual(with_practice, without_practice)
        print(
            f"P0: {immediate['form_id']} {immediate['id']} 3/3, {delayed['form_id']} {delayed['id']} 1/3; "
            f"mastery {before['mastery'][0]}, formal 4/6, sealed 2 batches/6 questions, "
            f"{rec['practice_error']} -> {practice['form_id']}",
            flush=True,
        )

    def test_k09_independent_high_recall_preserves_sequence_and_integer_answers(self):
        immediate = self.start_immediate("K09")
        self.assert_form(immediate, "K09-I@v1", ["K09-I01", "K09-I02", "K09-I03"],
                         ["integer_list", "integer", "integer"])
        self.assert_grade(self.answer(immediate, K09["immediate"]), "immediate", 3)
        order_control = self.fork_profile("k09-order-control")
        self.now += timedelta(hours=48)
        delayed = self.start_review("K09")
        self.assert_form(delayed, "K09-D@v1", ["K09-D01", "K09-D02", "K09-D03"],
                         ["integer_list", "integer", "integer"])
        result = self.answer(delayed, ["5，2，5", K09["delayed"][1], K09["delayed"][2]])
        self.assert_grade(result, "delayed", 3)
        report = self.topic_report(result["state"], "K09")
        self.assert_formal_counts(report["formal_performance"], 3, 3)
        self.assertEqual((report["recommendation"]["kind"], report["recommendation"]["basis"]),
                         ("consolidate", delayed["id"]))
        self.assertEqual(report["delayed_evidence"], "observed")
        self.assertEqual(self.topic(result["state"], "K09")["core_state"], "mastered")
        self.assertEqual(result["results"][0]["first_response"], "5，2，5")

        self.server.app = order_control
        reordered = self.start_review("K09")
        result = self.answer(reordered, [[5, 5, 2], 7, 0])
        self.assert_grade(result, "delayed", 2)
        wrong = result["results"][0]
        self.assertEqual((wrong["first_response"], wrong["expected"]), ([5, 5, 2], [5, 2, 5]))
        self.assertIs(wrong["correct"], False)

    def test_fixed_papers_cannot_take_the_formal_task_and_restudy_recovers_it(self):
        study, task = TASKS["K10"]
        self.assertEqual((self.gate()["action"], self.gate()["task_id"]), ("study", study))
        self.denied("formal_immediate_required", formal=True, review=True)
        self.denied("formal_study_required", formal=True, task_id=task)
        self.assertEqual(self.issued(), [])
        self.request("PATCH", f"/api/tasks/{study}", {"action": "complete"})
        self.assertEqual((self.gate()["action"], self.gate()["task_id"]), ("immediate", task))
        for mode in ("daily", "stage", "self"):
            self.denied("formal_task_required", task_id=task, mode=mode)
        self.assertEqual(self.issued(), [])
        for mode in ("daily", "stage", "self"):
            self.now += timedelta(seconds=1)
            fixed = self.issue(mode=mode)
            result = self.answer(fixed, [1, 0, 2])
            self.assertEqual((result["correct"], result["measurement"]), (3, "practice"))
            scheduled = next(t for t in result["state"]["tasks"] if t["id"] == task)
            self.assertEqual(scheduled["status"], "planned")
            self.assertNotIn("completed_at", scheduled)
        self.assertEqual((self.gate()["action"], self.gate()["task_id"]), ("study", study))
        self.denied("formal_study_required", task_id=task, formal=True, restudy=True)
        self.now += timedelta(minutes=2)
        state = self.request("PATCH", f"/api/tasks/{study}", {"action": "restudy"})
        new_event = next(t for t in state["tasks"] if t["id"] == study)["restudy_events"][-1]
        self.assertEqual(state["quiz_eligibility"]["K10"]["action"], "immediate")
        quiz = self.issue(mode="daily", formal=True, task_id=task)
        result = self.answer(quiz, K10["immediate"])
        self.assert_grade(result, "immediate", 3)
        node = self.topic(result["state"], "K10")
        self.assertEqual(node["formal_evidence"]["basis_ids"], [quiz["id"]])
        event = next(e for e in node["evidence_timeline"] if e["id"] == quiz["id"])
        self.assertEqual((event["anchor_id"], event["task_id"]), (new_event["id"], task))

    def test_old_poc_marker_protects_existing_fixed_snapshot_when_submitted(self):
        study, task = TASKS["K10"]
        self.request("PATCH", f"/api/tasks/{study}", {"action": "complete"})
        old = self.issue(mode="daily")

        def old_profile(data, _now, _db):
            data.pop("formal_plan", None)
            for row in data["tasks"] + data["history"][0]["tasks"]:
                row.pop("formal_required", None)
                row.pop("pair_id", None)
            data["quizzes"][old["id"]]["task_id"] = task

        self.server.app.run(old_profile)
        self.server.app = self.app(self.db)
        result = self.answer(old, [1, 0, 2])
        self.assertEqual(result["measurement"], "practice")
        self.assertEqual(next(t for t in result["state"]["tasks"] if t["id"] == task)["status"], "planned")
        self.assertEqual(self.gate()["action"], "study")

    def test_intro_quiz_needs_its_own_study_for_explicit_and_automatic_links(self):
        for entry in ({"task_id": "intro-quiz"}, {}):
            with self.subTest(entry=entry):
                db = self.directory / ("explicit.db" if entry else "automatic.db")
                self.server.app = DemoApp(db, lambda: self.now, learner=True)
                self.denied("study_required", topic="K01", mode="daily", **entry)
                self.assertEqual(self.issued(), [])
                practice = self.issue("K01", mode="self")
                result = self.answer(practice, [1, 0, 2])
                self.assertEqual(result["measurement"], "practice")
                task = next(t for t in result["state"]["tasks"] if t["id"] == "intro-quiz")
                self.assertEqual((task["depends_on_task_ids"], task["status"]), (["intro-study"], "planned"))
                self.now += timedelta(minutes=1)
                self.request("PATCH", "/api/tasks/intro-study", {"action": "complete"})
                quiz = self.issue("K01", mode="daily", **entry)
                result = self.answer(quiz, [1, 0, 2])
                self.assertEqual((result["measurement"], result["correct"]), ("immediate", 3))
                task = next(t for t in result["state"]["tasks"] if t["id"] == "intro-quiz")
                self.assertEqual(task["status"], "completed")

    def test_intro_legacy_papers_issued_before_study_cannot_complete_it_retroactively(self):
        self.server.app = DemoApp(self.directory / "early.db", lambda: self.now, learner=True)
        explicit, automatic = self.issue("K01"), self.issue("K01")

        def old_issue(data, _now, _db):
            # Recreate the old, unguarded issue shape. Only submit via HTTP.
            data["quizzes"][explicit["id"]].update(mode="daily", task_id="intro-quiz")
            data["quizzes"][automatic["id"]].update(mode="daily")

        self.server.app.run(old_issue)
        self.now += timedelta(minutes=1)
        self.request("PATCH", "/api/tasks/intro-study", {"action": "complete"})
        denied = self.answer(explicit, [1, 0, 2], 409)
        self.assertEqual(denied["error"]["code"], "study_required")
        result = self.answer(automatic, [1, 0, 2])
        self.assertEqual(result["measurement"], "practice")
        task = next(t for t in result["state"]["tasks"] if t["id"] == "intro-quiz")
        self.assertEqual(task["status"], "planned")

    def test_intervention_while_immediate_is_open_does_not_complete_task(self):
        quiz = self.start_immediate("K10")
        self.issue(mode="self")
        self.assertIn("练习", self.gate()["reason"])
        result = self.answer(quiz, K10["immediate"])
        self.assert_grade(result, "practice", 3, formal=False)
        self.assertEqual(result["measurement_reason"], "intervening_exposure")
        task = next(t for t in result["state"]["tasks"] if t["id"] == quiz["task_id"])
        self.assertEqual(task["status"], "planned")
        self.assertEqual(self.gate()["action"], "exhausted")
        self.denied("formal_items_seen", task_id=task["id"], formal=True)

    def test_intervening_self_practice_moves_review_to_24h_after_feedback(self):
        self.answer(self.start_immediate("K10"), K10["immediate"])
        self.now += timedelta(hours=23, minutes=59)
        practice = self.issue(mode="self")
        self.assertEqual(self.gate()["earliest_at"], (self.now + timedelta(hours=24)).isoformat())
        self.now += timedelta(minutes=2)
        self.answer(practice, [1, 0, 2])
        earliest = self.now + timedelta(hours=24)
        self.assertEqual(self.gate()["earliest_at"], earliest.isoformat())
        self.now = earliest - timedelta(seconds=1)
        self.denied("review_interval_too_short", formal=True, review=True)
        self.now = earliest
        self.assertEqual(self.gate()["action"], "review")
        self.assert_grade(self.answer(self.start_review(), K10["delayed"]), "delayed", 3)

    def test_boundary_uses_same_stored_history_at_23h59_and_24h(self):
        immediate = self.start_immediate("K10")
        self.assert_grade(self.answer(immediate, K10["immediate"]), "immediate", 3)
        exact = self.fork_profile("boundary-exact")

        self.now += timedelta(hours=23, minutes=59)
        early = self.state()
        gate = early["quiz_eligibility"]["K10"]
        earliest = (self.now + timedelta(minutes=1)).isoformat()
        self.assertEqual((gate["action"], gate["remaining"], gate["earliest_at"]), ("wait", 1, earliest))
        self.assertNotIn("K10-D01", json.dumps(early))
        self.assertIn(earliest, self.denied("review_interval_too_short", review=True, formal=True))
        self.assertEqual(self.state(), early)
        self.assertEqual(self.issued(), [immediate["id"]])
        early_report = self.topic_report(early, "K10")
        self.assertEqual(early_report["formal_performance"]["delayed"]["questions"], 0)
        self.assertEqual(early_report["delayed_evidence"], "missing")
        self.assertEqual(early_report["recommendation"]["kind"], "wait_for_review")

        self.now += timedelta(minutes=1)
        ready = self.state()
        self.assertEqual(ready["quiz_eligibility"]["K10"]["action"], "review")
        self.assertEqual(self.topic_report(ready, "K10")["recommendation"]["kind"], "start_review")
        self.server.app = exact
        self.assertEqual(self.state(), ready)  # The rejected branch caused no exposure.
        eligible = self.start_review()
        self.assert_form(eligible, "K10-D@v1", ["K10-D01", "K10-D02", "K10-D03"], ["integer_list"] * 3)
        result = self.answer(eligible, K10["delayed"])
        self.assert_grade(result, "delayed", 3)
        self.assert_formal_counts(self.topic_report(result["state"], "K10")["formal_performance"], 3, 3)
        print(
            f"Delay boundary from {immediate['id']}: 23h59 wait, 409 without issue, "
            f"24h {eligible['id']} {eligible['form_id']} delayed 3/3 "
            f"({result['measurement_reason']})",
            flush=True,
        )

    def test_abandoned_delayed_form_is_already_seen_and_archive_hides_its_key(self):
        immediate = self.start_immediate("K10")
        self.assert_grade(self.answer(immediate, K10["immediate"]), "immediate", 3)
        self.now += timedelta(hours=48)
        abandoned = self.start_review()
        self.assertEqual(abandoned["form_id"], "K10-D@v1")

        job = self.export()
        with ZipFile(io.BytesIO(self.request("GET", job["download_url"]))) as archive:
            saved = json.loads(archive.read("skillpath.json"))
        snapshot = next(row for row in saved["quizzes"] if row["id"] == abandoned["id"])
        self.assertNotIn("result", snapshot)
        self.assertNotIn("answers", snapshot)
        for row in snapshot["questions"]:
            self.assertLessEqual(row.keys(), {"id", "version", "text", "answer_kind", "options", "concept", "rubric_version"})

        self.now += timedelta(hours=24)
        expired = self.answer(abandoned, K10["delayed"], 409)
        self.assertEqual(expired["error"]["code"], "quiz_expired")
        gone = self.request("GET", f"/api/quizzes/{abandoned['id']}", expected=410)
        self.assertEqual(gone["error"]["code"], "quiz_expired")
        self.assertNotIn("questions", gone)
        self.denied("formal_items_seen", review=True, formal=True)
        self.assertEqual(self.issued(), [immediate["id"], abandoned["id"]])
        gate = self.gate()
        self.assertEqual((gate["action"], gate["remaining"], gate["quiz_id"]), ("exhausted", 0, None))
        result = self.answer(self.issue(mode="self"), [1, 0, 2])
        self.assertEqual((result["measurement"], result["correct"]), ("practice", 3))
        self.assertEqual(self.topic_report(result["state"], "K10")["formal_performance"]["delayed"]["questions"], 0)

    def test_second_same_topic_issue_disqualifies_pending_delayed_batch(self):
        immediate = self.start_immediate("K10")
        self.assert_grade(self.answer(immediate, K10["immediate"]), "immediate", 3)
        self.now += timedelta(hours=48)
        delayed = self.start_review()
        self.assertIs(delayed["formal"], True)

        self.now += timedelta(minutes=1)
        self.issue()
        result = self.answer(delayed, K10["delayed"])
        self.assert_grade(result, "practice", 3, formal=False)
        self.assertEqual(result["measurement_reason"], "intervening_exposure")
        report = self.topic_report(result["state"], "K10")
        self.assertEqual(report["formal_performance"]["delayed"]["questions"], 0)
        self.assertEqual(report["recommendation"]["kind"], "exhausted")
        self.assertEqual(self.gate()["action"], "exhausted")

    def test_five_parallel_same_snapshot_submissions_store_one_grade_and_conflict_on_change(self):
        quiz = self.start_immediate("K10")
        body = self.answer_body(quiz, K10["immediate"])
        results = self.concurrent_posts(self.submit_path(quiz), [body] * 5)
        self.assertEqual([code for code, _ in results], [200] * 5)
        first = results[0][1]
        for _, result in results:
            self.assertEqual(result, first)
        self.assert_grade(first, "immediate", 3)
        self.answer(quiz, [[2, 3, 4, 5, 6], [8, 6, 4], []], 409)
        self.assertEqual(self.state(), first["state"])

        def persisted(data, _now, _db):
            evidence = [row for row in data["evidence"] if row["id"] == quiz["id"]]
            task = next(row for row in data["tasks"] if row["id"] == TASKS["K10"][1])
            return evidence, task

        evidence, task = self.server.app.run(persisted)
        self.assertEqual(len(evidence), 1)
        self.assertEqual((evidence[0]["correct"], evidence[0]["total"]), (3, 3))
        self.assertEqual(task["status"], "completed")
        self.assertIsNotNone(task.get("completed_at"))

    def test_formal_issue_invalidates_preview_and_retry_retains_original_expiry(self):
        study, task = TASKS["K10"]
        self.request("PATCH", f"/api/tasks/{study}", {"action": "complete"})
        preview = self.request("POST", "/api/plans/preview", {"horizon": "week"}, 201)
        before = self.state()["revision"]
        entry = {"formal": True, "mode": "daily", "task_id": task, "request_id": "immediate-a"}
        quiz = self.issue(**entry)
        self.assertEqual((quiz["task_id"], quiz["mode"]), (task, "daily"))
        self.assertEqual(quiz["expires_at"], (self.now + timedelta(minutes=30)).isoformat())
        self.request("POST", f"/api/plans/{preview['id']}/publish", {}, 409)
        self.now += timedelta(minutes=29)
        self.server.app = self.app(self.db)
        self.assertEqual(self.issue(**entry), quiz)
        self.assertEqual(self.issue(**{**entry, "request_id": "immediate-b"}), quiz)
        self.assertEqual(self.request("GET", f"/api/quizzes/{quiz['id']}"), quiz)
        self.assertEqual(self.state()["revision"], before + 1)
        self.assertEqual(self.issued(), [quiz["id"]])
        self.now += timedelta(minutes=1)
        self.assertEqual(self.gate()["action"], "resume")
        self.assert_grade(self.answer(quiz, K10["immediate"]), "immediate", 3)

    def test_scheduled_review_and_report_share_one_protected_paper(self):
        self.answer(self.start_immediate("K10"), K10["immediate"])
        self.now += timedelta(hours=24)
        draft = self.request("POST", "/api/plans/preview", {"horizon": "day", "topic_ids": ["K10"]}, 201)
        state = self.request("POST", f"/api/plans/{draft['id']}/publish", {})
        task = next(t for t in state["tasks"] if t["topic_id"] == "K10" and t["date"] == state["today"]
                    and t["type"] == "review")
        self.assertEqual(self.gate()["task_id"], task["id"])
        self.denied("formal_task_required", task_id=task["id"])
        self.request("PATCH", f"/api/tasks/{task['id']}", {"action": "complete"}, 409)
        paper = self.start_review()
        self.assertEqual(paper["task_id"], task["id"])
        self.assertEqual(self.issue(mode="daily", formal=True, task_id=task["id"]), paper)
        self.request("PATCH", f"/api/tasks/{task['id']}", {"action": "complete"}, 409)
        self.assertEqual(self.gate()["quiz_id"], paper["id"])
        result = self.answer(paper, K10["delayed"])
        self.assert_grade(result, "delayed", 3)
        completed = next(t for t in result["state"]["tasks"] if t["id"] == task["id"])
        self.assertEqual(completed["status"], "completed")

    def test_five_parallel_issues_resume_one_paper_and_lookup_committed_grade(self):
        immediate = self.start_immediate("K10")
        self.answer(immediate, K10["immediate"])
        self.now += timedelta(hours=24)
        before = self.state()["revision"]
        body = {"topic_id": "K10", "formal": True, "review": True, "mode": "daily"}
        requests = [{**body, "request_id": key} for key in ("same", "same", "other", "third")] + [body]
        responses = self.concurrent_posts("/api/quizzes", requests)
        self.assertEqual([status for status, _ in responses], [201] * 5)
        quiz = responses[0][1]
        self.assert_form(quiz, "K10-D@v1", ["K10-D01", "K10-D02", "K10-D03"], ["integer_list"] * 3)
        self.assertTrue(all(q == quiz for _, q in responses))
        self.now += timedelta(seconds=1)
        self.assertEqual(self.start_review(), quiz)
        self.denied("request_id_conflict", request_id="other", mode="self")
        self.assertEqual(self.state()["revision"], before + 1)
        self.assertEqual(self.issued(), [immediate["id"], quiz["id"]])
        gate = self.gate()
        self.assertEqual((gate["action"], gate["quiz_id"], gate["expires_at"], gate["remaining"]),
                         ("resume", quiz["id"], quiz["expires_at"], 0))
        path = f"/api/quizzes/{quiz['id']}"
        self.assertEqual(self.request("GET", path), quiz)
        results = self.concurrent_posts(self.submit_path(quiz), [self.answer_body(quiz, K10["stop_errors"])] * 5)
        self.assertEqual([code for code, _ in results], [200] * 5)
        result = results[0][1]
        self.assertTrue(all(r == result for _, r in results))
        self.assert_grade(result, "delayed", 1)
        self.assertEqual(self.topic(result["state"], "K10")["formal_evidence"]["basis_ids"],
                         [immediate["id"], quiz["id"]])
        self.now += timedelta(hours=1)
        recovered = self.request("GET", path)
        self.assertEqual(recovered, {**quiz, "result": {k: v for k, v in result.items() if k != "state"}})
        for entry in requests[:-1]:
            self.assertEqual(self.request("POST", "/api/quizzes", entry, 201), recovered)
        self.assert_grade(self.answer(quiz, K10["stop_errors"]), "delayed", 1)
        self.answer(quiz, K10["delayed"], 409)
        self.assertEqual(self.state()["revision"], before + 2)
        self.assertEqual(self.issued(), [immediate["id"], quiz["id"]])
        print(f"A3: 5 requests -> {quiz['id']} expires {quiz['expires_at']}, 5 submits -> 1 grade, 4/6",
              flush=True)

    def test_same_request_key_and_quiz_lookup_are_scoped_to_signed_in_owner(self):
        with multi.local_pilot(2, "quiz-key") as (_, clock, base, names):
            a, b = [multi.login(base, name) for name in names]
            for client in (a, b):
                client.expect("PATCH", "/api/tasks/sample-task-1", {"action": "complete"})
            clock[0] += timedelta(minutes=1)
            body = {"topic_id": "K10", "mode": "daily", "formal": True,
                    "task_id": "sample-task-3", "request_id": "same-key-two-owners"}
            qa, qb = [client.expect("POST", "/api/quizzes", body, 201) for client in (a, b)]
            self.assertNotEqual(qa["id"], qb["id"])
            path = f"/api/quizzes/{qa['id']}"
            multi.Client(base).expect("GET", path, status=401)
            b.expect("GET", path, status=404)
            a.expect("POST", path + "/submit", self.answer_body(qa, K10["immediate"]))
            self.assert_grade(a.expect("GET", path)["result"], "immediate", 3)
            b.expect("GET", path, status=404)
            self.assertEqual(b.expect("POST", "/api/quizzes", body, 201), qb)

    def test_legacy_quiz_keeps_multiple_choice_payload_and_old_grading(self):
        quiz = self.issue()
        self.assertEqual([row["id"] for row in quiz["questions"]], ["K10-1", "K10-2", "K10-3"])
        self.assertTrue(all(row.get("options") for row in quiz["questions"]))
        self.assertTrue(all("answer" not in row for row in quiz["questions"]))
        result = self.answer(quiz, [1, 0, 2])
        self.assertEqual((result["correct"], result["total"], result["measurement"]), (3, 3, "practice"))
        self.assertEqual([row["correct_option"] for row in result["results"]], [1, 0, 2])
        self.assertEqual(self.answer(quiz, [1, 0, 2]), result)
        learning = result["state"]["report"]["learning"]
        self.assertEqual(learning["practice_activity"]["questions"], 3)
        self.assertEqual(learning["performance"]["practice"]["questions"], 0)
        self.assertEqual(self.topic(result["state"], "K10")["core_state"], "unassessed")
        self.assertNotIn("formal_evidence", self.topic(result["state"], "K10"))

        # Reopen the same SQLite profile. The earlier fixed batch remains practice.
        self.server.app = self.app(self.db)
        self.now += timedelta(minutes=1)
        immediate = self.start_immediate("K10")
        after = self.answer(immediate, K10["immediate"])
        self.assert_grade(after, "immediate", 3)
        node = self.topic(after["state"], "K10")
        self.assertEqual(node["formal_evidence"]["basis_ids"], [immediate["id"]])
        previous = next(row for row in node["evidence_timeline"] if row["id"] == quiz["id"])
        self.assertEqual((previous["measurement"], previous["correct"], previous["total"]), ("practice", 3, 3))
        self.assertIs(previous["formal"], False)
        cohorts = after["state"]["report"]["learning"]["performance"]
        self.assertEqual(cohorts["practice"]["questions"], 0)
        self.assertEqual(cohorts["immediate"]["basis_ids"], [immediate["id"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
