"""Check the optional state views with temporary profiles, without running a load test."""
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_phase3_multi as pilot
from check_mixed_workload import attach_payload_metrics, payload_bytes
from demo_data import seed
from demo_server import DemoApp
from demo_workflows import state_view


class CompactStateTest(unittest.TestCase):
    def assert_screen(self, full, screen):
        self.assertEqual(full["view"], "full")
        projected = deepcopy(full)
        projected["view"] = "screen"
        month = full["report"]["month"]
        observed = set()
        for topic in projected["topics"]:
            self.assertIn("evidence", topic)
            for event in topic.pop("evidence_timeline"):
                if event["kind"] == "quiz" and event["source"] == "observed" and event["date"].startswith(month):
                    observed.add(topic["id"])
        self.assertEqual(screen, projected)
        self.assertEqual(screen["report"]["observed_topics_count"], len(observed))
        self.assertLess(payload_bytes(screen), payload_bytes(full))

    def assert_home(self, home, screen):
        projected = deepcopy(screen)
        projected["view"] = "home"
        for key in ("logs", "report", "report_history", "exports"):
            projected.pop(key)
        for topic in projected["topics"]:
            topic.pop("evidence")
        self.assertEqual(home, projected)
        self.assertLess(payload_bytes(home), payload_bytes(screen))

    def test_single_profile_and_legacy_views(self):
        with tempfile.TemporaryDirectory(prefix="skillpath-views-") as directory:
            app = DemoApp(Path(directory) / "empty.sqlite3", lambda: pilot.NOW, learner=True)
            home = app.route("PATCH", ("tasks", "intro-study"), {"view": ["home"]}, {"action": "complete"})
            full = app.route("GET", ("state",), {}, {})
            screen = app.route("GET", ("state",), {"view": ["screen"]}, {})
            self.assert_screen(full, screen)
            self.assert_home(home, screen)
            for values in (["full"], ["unknown"], ["home", "screen"]):
                self.assertEqual(app.route("GET", ("state",), {"view": values}, {}), full)

    def test_participation_counts_practice_once_and_filters_invalid_activity(self):
        now = pilot.NOW
        data = seed(now, learner=True)
        self.assertEqual(state_view(data, now, screen=True)["report"]["observed_topics_count"], 0)

        def add(topic, at=now, **extras):
            data["evidence"].append({
                "id": f"activity-{len(data['evidence'])}", "topic_id": topic,
                "date": at.date().isoformat(), "submitted_at": at.isoformat(),
                "planned_review": False, "correct": 1, "total": 3, "mode": "self",
                "measurement": "practice", "formal": False, **extras,
            })

        add("K10")
        add("K10", now - timedelta(hours=2))
        add("K09")
        add("K01", now + timedelta(seconds=1))
        add("K02", now.replace(day=1) - timedelta(days=1))
        add("K03", valid=False)
        add("K04", source="sample")
        add("K05", mode="sample")
        add("K06", id="sample-legacy")
        screen = state_view(data, now, screen=True)
        self.assert_screen(state_view(data, now), screen)
        self.assertEqual(screen["report"]["observed_topics_count"], 2)
        self.assertEqual(screen["report"]["quiz_batches"], 0)
        self.assertEqual(screen["report"]["learning"]["practice_activity"]["batches"], 3)

    def test_http_submissions_retries_and_scoped_history(self):
        with pilot.local_pilot(2, "compact") as (_, clock, base, names):
            pilot.Client(base).expect("GET", "/api/state?view=screen", status=401)
            owner, other = [pilot.login(base, name) for name in names]
            home = owner.expect("PATCH", "/api/tasks/sample-task-1?view=home", {"action": "complete"})
            self.assert_home(home, owner.expect("GET", "/api/state?view=screen"))
            clock[0] += timedelta(minutes=1)
            submitted = []
            for cohort, answers in (("immediate", pilot.K10_IMMEDIATE), ("delayed", pilot.K10_DELAYED)):
                delayed = cohort == "delayed"
                if delayed:
                    clock[0] += timedelta(hours=48)
                    owner, other = [pilot.login(base, name) for name in names]
                quiz = pilot.quiz_request(owner, review=delayed)
                path, body = pilot.answer_path(quiz), pilot.answer_body(quiz, answers)
                other.expect("POST", path + "?view=home", body, 404)
                result = owner.expect("POST", path + "?view=home", body)
                self.assertEqual(result["correct"], 3)
                self.assertTrue(result["formal"])
                full = owner.expect("GET", "/api/state")
                screen = owner.expect("GET", "/api/state?view=screen")
                self.assert_screen(full, screen)
                self.assert_home(result["state"], screen)
                self.assertEqual(screen["report"]["observed_topics_count"], 1)
                self.assertEqual(pilot.formal_basis(screen, cohort), [quiz["id"]])
                for suffix, expected in (("", full), ("?view=screen", screen), ("?view=home", result["state"])):
                    self.assertEqual(owner.expect("POST", path + suffix, body), {**result, "state": expected})
                owner.expect("POST", path + "?view=home", pilot.answer_body(quiz, [[], [], []]), 409)
                foreign = other.expect("GET", "/api/state?view=screen")
                self.assertEqual(foreign["report"]["observed_topics_count"], 0)
                self.assertEqual(pilot.formal_basis(foreign, cohort), [])
                submitted.append(quiz["id"])
                page = owner.expect("GET", "/api/topics/K10/history")
                ids = [row["id"] for row in page["items"] if row["kind"] == "quiz"]
                self.assertEqual(ids, submitted[::-1])

    def test_payload_statistics_use_utf8_and_skip_transport_failures(self):
        rows = [("read", "report", pilot.Reply(200, {"状态": "完成"}, 1.1)),
                ("read", "report", pilot.Reply(None, None, 1.2, "timeout")),
                ("read", "home", pilot.Reply(200, {}, 1.3))]
        metrics = {"read": {"by_operation": {"report": {}, "home": {}}}}
        attach_payload_metrics(metrics, rows)
        size = len('{"状态":"完成"}'.encode("utf-8"))
        self.assertEqual(metrics["read"]["response_bytes"],
                         {"count": 2, "total": size + 2, "p50": 2, "p95": size, "max": size})
        self.assertEqual(metrics["read"]["by_operation"]["report"]["response_bytes"]["count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
