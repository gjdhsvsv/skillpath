"""Repeat the K10 pathway under mixed HTTP load. Synthetic SQLite data only."""
import argparse
import json
import platform
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from check_phase3_multi import (
    K10_DELAYED, K10_IMMEDIATE, P95_LIMIT_MS, WORKLOAD, answer_body, answer_path, download,
    formal_basis, local_pilot, login, require, seed_load, summarize,
)
from demo_server import json_text


def initial_history(data, now, db):
    pair = [r for r in data["tasks"] if r["topic_id"] == "K10" and r["date"] == now.date().isoformat()]
    seed_load(data, now, db)
    data["tasks"][:1] = pair
    data["history"][-1]["tasks"] = data["tasks"]


def run_round(number):
    with local_pilot(WORKLOAD["sessions"], "mix", initial_history) as (app, clock, base, names):
        clients = [login(base, name) for name in names]
        clock[0] += timedelta(minutes=1)
        for client in clients:
            state = client.expect("PATCH", "/api/tasks/sample-task-1", {"action": "complete"})
            require(len(state["topics"]) == WORKLOAD["topics_per_session"] and
                    len({task["date"] for task in state["tasks"]}) == WORKLOAD["plan_days_per_session"] and
                    state["report"]["learning"]["practice_activity"]["batches"] ==
                    WORKLOAD["quiz_history_per_session"], "Incorrect workload")
        clock[0] += timedelta(minutes=1)
        full_size = len(json_text(clients[0].expect("GET", "/api/state")).encode())
        home_size = len(json_text(clients[0].expect("GET", "/api/state?view=home")).encode())
        require(home_size < full_size, "Home view did not reduce payload size")
        samples, locks, checks = [], {}, []
        exports, issued = {}, {}
        n = len(names)
        gate = Barrier(n, timeout=60)
        elapsed = 0

        def exercise(i):
            client = clients[i]
            local = []

            def take(label, method, path, payload=None):
                reply = client.request(method, path, payload)
                local.append(("read" if method == "GET" else "write", label, reply))
                if reply.status is None or not 200 <= reply.status < 300:
                    checks.append(f"{label} {reply.status} {reply.error}")
                    return {}
                return reply.body

            gate.wait()
            if not delayed:
                take("home", "GET", "/api/state?view=home")
            # Stagger the four export requests across each group of four clients.
            def export(position):
                if i % 4 == position and (i % 2 == 1) == delayed:
                    job = take("export", "POST", "/api/exports")
                    if job:
                        exports[i] = job["id"]

            export(0)
            entry = {"review": True} if delayed else {"task_id": "sample-task-3"}
            cohort = "delayed" if delayed else "immediate"
            quiz = take("issue_" + cohort, "POST", "/api/quizzes",
                        {"topic_id": "K10", "mode": "daily", "formal": True, **entry})
            export(1)
            if quiz:
                recovered = take("resume", "GET", "/api/quizzes/" + quiz["id"])
                if recovered.get("id") != quiz["id"] or not quiz.get("formal"):
                    checks.append("Resume or form mismatch")
                export(2)
                result = take("submit_" + cohort, "POST", answer_path(quiz),
                              answer_body(quiz, K10_DELAYED if delayed else K10_IMMEDIATE))
                if result.get("correct") != 3 or not result.get("formal"):
                    checks.append("Unexpected score")
                issued[i, cohort] = quiz["id"]
                export(3)
                state = take("report", "GET", "/api/state")
                if state and formal_basis(state, cohort) != [quiz["id"]]:
                    checks.append("Wrong owner or denominator")
            return local

        with ThreadPoolExecutor(max_workers=n) as pool:
            for delayed in [False, True]:
                if delayed:
                    clock[0] += timedelta(hours=48)
                    clients = [login(base, name) for name in names]
                app.lock_metrics(reset=True)
                start = time.perf_counter()
                for group in pool.map(exercise, range(n)):
                    samples.extend(group)
                elapsed += time.perf_counter() - start
                for key, values in app.lock_metrics(reset=True).items():
                    locks.setdefault(key, []).extend(values)
                for i, job_id in list(exports.items()):
                    archive = download(clients[i], job_id)
                    require(archive["account"]["name"] == names[i], "Wrong export owner")
                    require(all(row["id"] in {issued.get((i, k)) for k in ("immediate", "delayed")}
                                for row in archive["quiz_evidence"] if row.get("formal")), "Foreign formal evidence")
                exports.clear()
        metrics = summarize(samples, locks)
        passed = not checks and all(row["count"] >= 100 and row["successes"] == row["count"]
                                    and row["p95_ms"] <= P95_LIMIT_MS
                                    and row["sqlite_transaction_entry"]["count"] == row["count"]
                                    for row in metrics.values()) and len(locks["write_queue"]) == metrics["write"]["count"]
        return {"round": number, "passed": passed, "anomalies": checks, "metrics": metrics,
                "workload_elapsed_ms": round(elapsed * 1000, 2), "state_bytes": full_size, "home_bytes": home_size}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 11))
    args = parser.parse_args()
    rounds = [run_round(i + 1) for i in range(args.rounds)]
    print(json.dumps({"source": "synthetic", "workload": WORKLOAD, "p95_limit_ms": P95_LIMIT_MS,
                      "runtime": [platform.system(), platform.python_version(), sqlite3.sqlite_version],
                      "method": "Loopback HTTP through JSON decode. Nearest rank. One barrier per cohort; "
                                "20 sessions with staggered export jobs. Login, fixture setup, +48h advance "
                                "and archive verification excluded. Writer queue excludes worker requests.",
                      "rounds": rounds}, indent=2))
    raise SystemExit(0 if all(r["passed"] for r in rounds) else 1)
