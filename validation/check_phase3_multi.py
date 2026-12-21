"""Verify local synthetic course-pilot isolation and measure its HTTP requests."""
import argparse
import io
import json
import math
import platform
import sqlite3
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "design"))

from demo_data import QUESTION_BANK_VERSION, QUESTIONS, SHANGHAI, TOPICS
from demo_server import DemoApp, DemoServer
from demo_workflows import fixed_questions, mark_answers

NOW = datetime(2026, 12, 9, 18, 30, tzinfo=SHANGHAI)
PASSWORD = "Synthetic-local-2026"
K10_IMMEDIATE = [[2, 3, 4, 5], [8, 6, 4], []]
K10_DELAYED = [[4, 5, 6, 7], [9, 6, 3], []]
WORKLOAD = {"sessions": 20, "topics_per_session": 24, "plan_days_per_session": 31, "quiz_history_per_session": 500}
P95_LIMIT_MS = 2000


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@dataclass
class Reply:
    status: int | None
    body: object
    ms: float
    error: str | None = None


class Client:
    def __init__(self, base):
        self.base = base
        self.cookies = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))

    def request(self, method, path, body=None, headers=None):
        request_headers = {"Accept": "application/json", **(headers or {})}
        raw = None
        if method != "GET":
            request_headers.update(Origin=self.base, **{"Content-Type": "application/json"})
            raw = json.dumps(body if body is not None else {}).encode()
        request = Request(self.base + path, method=method, data=raw, headers=request_headers)
        clock = time.perf_counter()
        try:
            try:
                handle = self.opener.open(request, timeout=12)
            except HTTPError as error:
                handle = error
            with handle:
                data = handle.read()
                body = json.loads(data) if handle.headers.get_content_type() == "application/json" else data
                error = body.get("error", {}).get("code") if isinstance(body, dict) else None
                return Reply(handle.status, body, (time.perf_counter() - clock) * 1000, error)
        except (OSError, URLError, ValueError) as error:
            return Reply(None, None, (time.perf_counter() - clock) * 1000, type(error).__name__)

    def expect(self, method, path, body=None, status=200, *, headers=None):
        response = self.request(method, path, body, headers=headers)
        require(response.status == status, f"{method} {path}: expected HTTP {status}, "
                                        f"got {response.status} ({response.error or 'success'})")
        return response.body


@contextmanager
def local_pilot(count, prefix, setup=None):
    with tempfile.TemporaryDirectory(prefix="skillpath-pilot-") as directory:
        clock = [NOW]
        path = Path(directory)
        app = DemoApp(path / "pilot.sqlite3", lambda: clock[0], multi_pilot=True, deletion_log=path / "deletions.jsonl")
        names = [f"{prefix}-{number:02}" for number in range(1, count + 1)]
        for name in names:
            account_id = app.invite(name, PASSWORD, phase3_poc=True)
            if setup:
                app.run(setup, account_id=account_id)
        server = DemoServer(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            yield app, clock, base, names
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


def login(base, name):
    client = Client(base)
    session = client.expect("POST", "/api/session", {"username": name, "password": PASSWORD})
    require(session == {"required": True, "authenticated": True, "username": name}, "Unexpected signed-in identity")
    cookie = next((cookie for cookie in client.cookies if cookie.name == "skillpath_session"), None)
    require(cookie is not None and cookie.path == "/api" and cookie.has_nonstandard_attr("HttpOnly")
            and cookie.get_nonstandard_attr("SameSite") == "Strict", "Session cookie was missing or not scoped to the API")
    return client


def quiz_request(client, *, review=False):
    entry = {"review": True} if review else {"task_id": "sample-task-3"}
    return client.expect("POST", "/api/quizzes", {"topic_id": "K10", "mode": "daily", "formal": True, **entry}, 201)


def answer_path(quiz):
    return f"/api/quizzes/{quiz['id']}/submit"


def answer_body(quiz, answers):
    return {"answers": dict(zip((question["id"] for question in quiz["questions"]), answers, strict=True))}


def formal_basis(state, name):
    performance = state["report"]["learning"]["formal_performance"][name]
    return performance["basis_ids"]


def own_journal(client, message):
    state = client.expect("POST", "/api/journals", {"text": message, "minutes": 12, "topic_ids": ["K10"]})
    return next(row for row in state["logs"] if row["text"] == message)


def preview(client, clock):
    start = clock.date() + timedelta(days=1)
    return client.expect("POST", "/api/plans/preview", {"start": start.isoformat(), "horizon": "week"}, 201)


def download(client, export_id):
    stop = time.monotonic() + 8
    path = f"/api/exports/{export_id}"
    while time.monotonic() < stop:
        state = client.expect("GET", path)
        require(state["status"] != "failed", "Export worker failed")
        if state["status"] == "ready":
            with ZipFile(io.BytesIO(client.expect("GET", state["download_url"]))) as archive:
                return json.loads(archive.read("skillpath.json"))
        time.sleep(0.05)
    raise RuntimeError("Export worker did not finish in eight seconds")


def isolation():
    with local_pilot(2, "isolation") as (_app, clock, base, names):
        unsigned = Client(base)
        denied = unsigned.expect("GET", "/api/state", status=401)
        require(denied["error"]["code"] == "sign_in_required", "Wrong unauthenticated response")
        unsigned.expect("POST", "/api/session", {"username": names[0], "password": "wrong-password-123"}, 401)
        a, b = [login(base, name) for name in names]
        for client in (a, b):
            client.expect("PATCH", "/api/tasks/sample-task-1", {"action": "complete"})

        clock[0] += timedelta(minutes=1)
        i_a, i_b = [quiz_request(client) for client in (a, b)]
        require(i_a["form_id"] == i_b["form_id"] == "K10-I@v1" and i_a["id"] != i_b["id"],
                "Two accounts did not receive independent immediate snapshots")
        b.expect("POST", answer_path(i_a), answer_body(i_a, K10_IMMEDIATE), 404)
        b.expect("GET", f"/api/quizzes/{i_a['id']}", status=404)
        require(a.expect("GET", f"/api/quizzes/{i_a['id']}") == i_a,
                "Resume did not return the owner's public snapshot")
        for client, quiz in ((a, i_a), (b, i_b)):
            result = client.expect("POST", answer_path(quiz), answer_body(quiz, K10_IMMEDIATE))
            require(result["formal"] and result["correct"] == 3, "Immediate result was not formal 3/3")
            require(formal_basis(result["state"], "immediate") == [quiz["id"]], "Immediate report ownership failed")
        clock[0] += timedelta(hours=48)
        a = login(base, names[0])
        abandoned = quiz_request(a, review=True)
        require(abandoned["formal"], "First delayed form should be reserved")
        clock[0] += timedelta(hours=24)
        a, b = [login(base, name) for name in names]
        a.expect("GET", f"/api/quizzes/{abandoned['id']}", status=410)
        seen = a.expect("POST", "/api/quizzes", {"topic_id": "K10", "mode": "daily", "formal": True,
                                                "review": True}, 409)
        d_b = quiz_request(b, review=True)
        require(seen["error"]["code"] == "formal_items_seen" and
                a.expect("GET", "/api/state?view=home")["quiz_eligibility"]["K10"]["action"] == "exhausted",
                "Abandoned issue did not become seen for account A")
        require(d_b["form_id"] == abandoned["form_id"] == "K10-D@v1" and not d_b["seen_before"] and d_b["formal"],
                "Account A's exposure affected account B's first delayed eligibility")
        a.expect("POST", answer_path(d_b), answer_body(d_b, K10_DELAYED), 404)
        body = answer_body(d_b, K10_DELAYED)
        completed = b.expect("POST", answer_path(d_b), body)
        duplicate = b.expect("POST", answer_path(d_b), body)
        require(duplicate == completed and completed["correct"] == 3, "Same account re-submit changed the grade")
        b.expect("POST", answer_path(d_b), answer_body(d_b, [[], [9, 6, 3], []]), 409)
        require(formal_basis(a.expect("GET", "/api/state"), "delayed") == [], "Account B delayed evidence appeared for A")
        require(formal_basis(b.expect("GET", "/api/state"), "delayed") == [d_b["id"]], "Account B's report counted a retry")
        history = "/api/topics/K10/history?limit=1"
        page = b.expect("GET", history)
        require(page["items"][0]["id"] == d_b["id"], "Latest delayed evidence missing in history")
        next_page = history + "&offset=1&snapshot=" + page["snapshot"]
        require(b.expect("GET", next_page)["items"][0]["id"] == i_b["id"], "History page repeated or skipped")
        a.expect("GET", next_page, status=409)
        unsigned.expect("GET", history, status=401)
        b.expect("GET", "/api/topics/K10/history?limit=1000", status=400)

        j_a = own_journal(a, "isolation-A-journal")
        j_b = own_journal(b, "isolation-B-journal")
        j_path = f"/api/journals/{j_a['id']}"
        b.expect("PATCH", j_path, {"text": "cross-account change"}, 404)
        b.expect("PATCH", j_path + "/tags", {"topic_ids": ["K09"]}, 404)
        b.expect("POST", j_path + "/delete-preview", {}, 404)
        b.expect("DELETE", j_path, status=404)
        require(j_a in a.expect("GET", "/api/state")["logs"], "Foreign request changed the owner's journal")
        require(all(row["id"] != j_a["id"] for row in b.expect("GET", "/api/state")["logs"]), "Foreign journal leaked")

        p_a = preview(a, clock[0])
        p_b = preview(b, clock[0])
        a_path = f"/api/plans/{p_a['id']}/publish"
        b.expect("POST", a_path, {}, 404)
        a.expect("POST", f"/api/plans/{p_b['id']}/publish", {}, 404)
        published = a.expect("POST", a_path, {})
        b_state = b.expect("GET", "/api/state")
        require(published["plan"]["version"] == 2 and b_state["plan"]["version"] == 1,
                "Publishing one account changed the other plan version")
        availability = b_state["availability"]
        availability["exceptions"][(clock[0].date() + timedelta(days=1)).isoformat()] = []
        b.expect("PUT", "/api/availability", availability)
        b.expect("POST", f"/api/plans/{p_b['id']}/publish", {}, 409)

        e_a, e_b = [client.expect("POST", "/api/exports", {}, 202) for client in (a, b)]
        for foreign, export in ((b, e_a), (a, e_b)):
            foreign.expect("GET", f"/api/exports/{export['id']}", status=404)
            foreign.expect("GET", f"/api/exports/{export['id']}/download", status=404)
        for client, mine, other, export, immediate in ((a, j_a, j_b, e_a, i_a), (b, j_b, j_a, e_b, i_b)):
            archive = download(client, export["id"])
            journal_ids = {row["id"] for row in archive["journals"]}
            evidence_ids = {row["id"] for row in archive["quiz_evidence"] if row.get("formal")}
            require(mine["id"] in journal_ids and other["id"] not in journal_ids, "Foreign journal leaked in export")
            expected = {immediate["id"], d_b["id"]} if client is b else {immediate["id"]}
            require(evidence_ids == expected, "Foreign evidence leaked in export")
        b.expect("GET", f"/api/exports/{e_a['id']}/download", status=404)

        clock[0] = datetime(2027, 1, 1, 0, 5, tzinfo=SHANGHAI)
        a, b = [login(base, name) for name in names]
        for client, delayed in ((a, 0), (b, 3)):
            report = next(row for row in client.expect("GET", "/api/state")["report_history"] if row["month"] == "2026-12")
            cohorts = report["observed"]["formal_performance"]
            require(cohorts["immediate"]["correct"] == cohorts["immediate"]["questions"] == 3
                    and cohorts["delayed"]["correct"] == cohorts["delayed"]["questions"] == delayed
                    and "basis_ids" not in json.dumps(report["observed"]),
                    "Sealed report must retain only this account's counts, without answer IDs")
        cookie = next(cookie for cookie in a.cookies if cookie.name == "skillpath_session")
        a.expect("DELETE", "/api/session")
        a.expect("GET", "/api/state", status=401)
        unsigned.expect("GET", "/api/state", status=401, headers={"Cookie": f"{cookie.name}={cookie.value}"})
        b.expect("GET", "/api/state")

        return {"passed": True, "accounts": 2, "formal_delayed_batches": {"a": 0, "b": 1},
                "checked": ["session", "resume", "quiz submission", "seen history", "same-account retry", "history snapshot",
                            "journals", "plan preview/publish", "stale plan version conflict", "live and sealed reports", "export status/download"]}


def mixed_five():
    with local_pilot(5, "mixed") as (_app, clock, base, names):
        clients = [login(base, name) for name in names]
        for client in clients:
            client.expect("PATCH", "/api/tasks/sample-task-1", {"action": "complete"})
        clock[0] += timedelta(minutes=1)
        quizzes = [quiz_request(client) for client in clients]
        barrier = threading.Barrier(len(clients), timeout=15)

        def exercise(index):
            client, quiz = clients[index], quizzes[index]

            def submit():
                result = client.expect("POST", answer_path(quiz), answer_body(quiz, K10_IMMEDIATE))
                require(result["formal"] and result["correct"] == 3, "Mixed run immediate submit failed")

            def report():
                state = client.expect("GET", "/api/state")
                require(len(state["report"]["learning"]["topics"]) == len(TOPICS), "Mixed run report was incomplete")

            def plan():
                draft = preview(client, clock[0])
                result = client.expect("POST", f"/api/plans/{draft['id']}/publish", {})
                require(result["plan"]["version"] == 2, "Mixed run plan did not advance")

            operations = (submit, report, plan)
            barrier.wait()
            for offset in range(len(operations)):
                operations[(index + offset) % len(operations)]()
            state = client.expect("GET", "/api/state")
            require(formal_basis(state, "immediate") == [quiz["id"]], "Mixed run report used another quiz")
            return state["plan"]["version"]

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=len(clients)) as pool:
            versions = list(pool.map(exercise, range(len(clients))))
        return {"passed": True, "sessions": len(clients), "formal_submissions": len(clients),
                "report_reads": len(clients), "plan_versions": versions, "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}


def seed_load(data, now, _db):
    topics = list(TOPICS)
    tasks = []
    for index in range(WORKLOAD["plan_days_per_session"]):
        topic = topics[index % len(topics)]
        tasks.append({
            "id": f"load-plan-{index:02}", "topic_id": topic, "type": "review", "status": "planned",
            "date": (now.date() + timedelta(days=index)).isoformat(), "start": "19:00", "end": "19:12",
            "locked": False, "reason": "Synthetic benchmark task", "conditional": False, "depends_on_task_ids": [],
            "resource_id": TOPICS[topic]["resource_id"],
        })
    data["tasks"] = tasks
    data["history"][-1]["tasks"] = tasks
    keys = list(QUESTIONS)
    questions = {topic: fixed_questions(topic) for topic in keys}
    data["evidence"] = []
    for index in range(WORKLOAD["quiz_history_per_session"]):
        topic = keys[index % len(keys)]
        key = f"load-quiz-{index:03}"
        at = now - timedelta(minutes=(index + 1) * 11)
        items = questions[topic]
        answers = {row["id"]: (row["answer"] if (index + slot) % 4 else (row["answer"] + 1) % len(row["options"]))
                   for slot, row in enumerate(items)}
        results = mark_answers({"questions": items}, answers)
        correct = sum(row["correct"] for row in results)
        result = {"correct": correct, "total": len(items), "results": results, "measurement": "practice"}
        data["quizzes"][key] = {"id": key, "topic_id": topic, "mode": "self", "created_at": at.isoformat(),
                                 "questions": items, "answers": answers, "result": result,
                                 "bank_version": QUESTION_BANK_VERSION, "task_id": None, "review_requested": False}
        data["evidence"].append({
            "id": key, "topic_id": topic, "date": at.date().isoformat(), "submitted_at": at.isoformat(),
            "correct": correct, "total": len(items), "mode": "self", "planned_review": False,
            "bank_version": QUESTION_BANK_VERSION, "measurement": "practice",
        })


def nearest_rank(values, percentile):
    if not values:
        return None
    return round(sorted(values)[math.ceil(len(values) * percentile) - 1], 2)


def duration_metrics(values):
    return {"count": len(values), "p50_ms": nearest_rank(values, 0.5), "p95_ms": nearest_rank(values, 0.95),
            "max_ms": round(max(values), 2) if values else None}


def summarize(samples, lock_times):
    report = {}
    for metric in ("read", "write"):
        selected = [(operation, reply) for category, operation, reply in samples if category == metric]
        replies = [reply for _, reply in selected]
        operations = sorted({operation for operation, _ in selected})
        errors = Counter(reply.error or f"http_{reply.status}" for reply in replies
                         if reply.status is None or not 200 <= reply.status < 300)
        report[metric] = {
            **duration_metrics([reply.ms for reply in replies]),
            "successes": sum(reply.status is not None and 200 <= reply.status < 300 for reply in replies),
            "status": dict(Counter(str(reply.status) if reply.status is not None else "transport" for reply in replies)),
            "errors_by_code": dict(errors), "conflicts": sum(reply.status == 409 for reply in replies),
            "plan_publish_conflicts": sum(operation == "plan_publish" and reply.status == 409
                                          for operation, reply in selected),
            "error_rate": round(sum(errors.values()) / len(replies), 5) if replies else None,
            "profile_admission_wait": duration_metrics(lock_times[metric + "_wait"]),
            "sqlite_transaction_entry": {
                "statement": "BEGIN" if metric == "read" else "BEGIN IMMEDIATE",
                **duration_metrics(lock_times[metric]),
            },
            "by_operation": {
                operation: duration_metrics([reply.ms for key, reply in selected if key == operation])
                for operation in operations
            },
        }
    report["write"]["process_writer_queue"] = duration_metrics(lock_times["write_queue"])
    return report


def load_twenty():
    with local_pilot(WORKLOAD["sessions"], "load", seed_load) as (app, clock, base, names):
        clients = [login(base, name) for name in names]
        for client in clients:
            state = client.expect("GET", "/api/state")
            require(
                len(state["topics"]) == WORKLOAD["topics_per_session"]
                and len({task["date"] for task in state["tasks"]}) == WORKLOAD["plan_days_per_session"]
                and state["report"]["learning"]["practice_activity"]["batches"] == WORKLOAD["quiz_history_per_session"],
                "Load fixture did not reach the required 24 skills, 31 plan days, and 500 history rows",
            )
        app.lock_metrics(reset=True)
        barrier = threading.Barrier(len(clients), timeout=30)
        plan_start = (clock[0].date() + timedelta(days=7)).isoformat()

        def exercise(index):
            client = clients[index]
            samples = []

            def take(category, operation, method, path, body=None):
                barrier.wait()
                response = client.request(method, path, body)
                samples.append((category, operation, response))
                return response

            def read():
                take("read", "state_report", "GET", "/api/state")

            def journal(suffix):
                take("write", "journal_post", "POST", "/api/journals", {"text": f"Synthetic load {index}-{suffix}", "minutes": 7})

            read()
            journal("A")
            read()
            quiz = take("write", "quiz_issue", "POST", "/api/quizzes", {"topic_id": "K10"})
            read()
            if quiz.status == 201:
                take("write", "quiz_submit", "POST", answer_path(quiz.body), answer_body(quiz.body, [1, 0, 2]))
            else:
                journal("fallback-quiz")
            read()
            draft = take("write", "plan_preview", "POST", "/api/plans/preview", {"start": plan_start, "horizon": "day"})
            read()
            if draft.status == 201:
                take("write", "plan_publish", "POST", f"/api/plans/{draft.body['id']}/publish", {})
            else:
                journal("fallback-plan")
            return samples

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=len(clients)) as pool:
            samples = [sample for result in pool.map(exercise, range(len(clients))) for sample in result]
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        metrics = summarize(samples, app.lock_metrics(reset=True))
        passed = all(
            row["count"] >= 100 and row["successes"] == row["count"] and row["p95_ms"] <= P95_LIMIT_MS
            and row["sqlite_transaction_entry"]["count"] == row["count"]
            for row in metrics.values()
        ) and metrics["write"]["process_writer_queue"]["count"] == metrics["write"]["count"]
        return {"passed": passed, "workload": WORKLOAD, "p95_limit_ms": P95_LIMIT_MS, "elapsed_ms": elapsed_ms,
                "writes_per_client": ["journal", "quiz issue", "quiz submit", "plan preview", "plan publish"],
                "reads_per_client": "five GET /api/state requests including current learning report",
                "client_latency": "HTTP request through full response decode on loopback",
                "start_pattern": "barrier before every round; 20 concurrent clients submit the same operation",
                "percentile": "nearest rank",
                "sqlite_metrics": {
                    "read": "Elapsed for deferred BEGIN; does not measure read-lock wait",
                    "write": "Elapsed for BEGIN IMMEDIATE; approximates write-lock acquisition plus call overhead",
                    "write_queue": "Elapsed waiting for the local process writer gate before BEGIN IMMEDIATE",
                },
                "runtime": {"os": platform.system(), "python": platform.python_version(), "sqlite": sqlite3.sqlite_version},
                "metrics": metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("all", "verify", "load"), default="all")
    args = parser.parse_args()
    result = {"source": "synthetic", "transport": "local loopback HTTP"}
    passed = True
    if args.suite != "load":
        for name, check in (("isolation", isolation), ("mixed_five", mixed_five)):
            try:
                result[name] = check()
            except RuntimeError as error:
                result[name] = {"passed": False, "error": str(error)}
                passed = False
    if args.suite != "verify":
        try:
            result["load_twenty"] = load_twenty()
            passed = result["load_twenty"]["passed"] and passed
        except RuntimeError as error:
            result["load_twenty"] = {"passed": False, "error": str(error)}
            passed = False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
