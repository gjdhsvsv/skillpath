"""D07 mixed workload. Use --gateway for local HTTPS via a disposable Nginx project."""

import argparse
import json
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from threading import Barrier, BrokenBarrierError, Event, Thread
from unittest.mock import patch
from uuid import uuid4

import uvicorn
from d07_fixture import HOST, MONDAY, PORT, TODAY, collect, isolated_database, populate

from app.auth import csrf_token
from app.config import GoalProvider
from app.service_candidates import Journal, Reply
from app.service_worker import run_service_once

ACTIONS = {
    "workspace": 7,
    "records": 4,
    "calendar": 3,
    "goal-previews": 2,
    "plans/previews": 2,
    "service-jobs": 2,
}
CODES = {"records": 201, "plans/previews": 201, "service-jobs": 202}
BATCH = [path for path, n in ACTIONS.items() for _ in range(n)]
REPLY = Reply(
    Journal.model_validate(
        {
            "activities": [
                {
                    "label": "读表",
                    "duration_min": 20,
                    "difficulty": None,
                    "topic_refs": [],
                    "evidence": "读表20分钟",
                }
            ],
            "questions": [],
        }
    ),
    120,
    30,
)


def p95(values):
    return round(sorted(values)[math.ceil(len(values) * 0.95) - 1], 2) if values else None


def exercise(
    path,
    session,
    barrier,
    ordinal,
    *,
    port=PORT,
    gateway=None,
    slot_end=None,
    window_end=None,
    spans=None,
):
    token, plan, consent = session
    key = str(uuid4())
    payloads = {
        "records": {
            "title": "合成练习",
            "duration_sec": 300,
            "local_day": TODAY,
            "origin_key": key,
        },
        "goal-previews": {"template_id": "excel-monthly"},
        "plans/previews": {"week_start": MONDAY, "base_plan_id": plan, "input_revision": 1},
        "service-jobs": {
            "purpose": "journal_extract",
            "confirmed": True,
            "text": f"读表20分钟，整理笔记。第{ordinal}组练习。",
        },
    }
    conn = gateway() if gateway else HTTPConnection(HOST, port, timeout=10)
    headers = {
        "Origin": "https://" + conn.host if gateway else f"http://{HOST}:{port}",
        "Cookie": ("__Host-skillpath=" if gateway else "skillpath_test=") + token,
        "X-CSRF-Token": csrf_token(token),
        "X-SkillPath-Client": "web",
        "Content-Type": "application/json",
        "Idempotency-Key": key,
    }
    if path == "service-jobs":
        headers["If-Match"] = consent
    body = json.dumps(payloads[path]).encode() if path in payloads else None
    try:
        barrier.wait(5)
    except BrokenBarrierError:
        return path, "not_sent", 0
    started = time.perf_counter()
    if slot_end is not None and started >= slot_end:
        return path, "not_sent", 0
    finished = None
    try:
        conn.request("GET" if body is None else "POST", "/api/v1/" + path, body, headers)
        reply = conn.getresponse()
        raw = reply.read()
        finished = time.perf_counter()
        elapsed = 1000 * (finished - started)
        if reply.status != CODES.get(path, 200):
            code = "invalid"
            if reply.getheader("Content-Type", "").startswith("application/json"):
                code = json.loads(raw).get("error", {}).get("code", code)
            return path, f"{reply.status} {code}", elapsed
        if window_end is not None and finished > window_end:
            return path, "outside_window", elapsed
        if gateway and not (
            reply.getheader("strict-transport-security")
            and reply.getheader("content-security-policy")
            and reply.getheader("cache-control") == "no-store"
        ):
            return path, "invalid_gateway_headers", elapsed
        data = json.loads(raw)["data"]
        if path == "workspace" and not data["study"]["tasks"]:
            return path, "no_tasks", elapsed
        if path == "goal-previews" and not data["plan"]:
            return path, "no_preview", elapsed
        if path == "plans/previews" and not data["items"]:
            return path, "empty_plan", elapsed
        if path == "service-jobs" and data["status"] not in ("queued", "running"):
            return path, "not_queued", elapsed
        return path, "ok", elapsed
    except TimeoutError:
        return path, "timeout", 0
    except (HTTPException, OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        return path, type(exc).__name__, 0
    finally:
        if spans is not None:
            spans.append((started, finished or time.perf_counter()))
        conn.close()


@contextmanager
def serving(settings, delay, *, port=PORT, app=None):
    # Importing app.main creates a local engine. The HTTPS path never reads local app settings.
    from app.main import create_app

    api = app if app is not None else create_app(settings)
    server = uvicorn.Server(
        uvicorn.Config(api, host=HOST, port=port, access_log=False, log_level="error")
    )
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    stopped = Event()
    engine = settings.engine()
    times = []

    def respond(_draft, before_post):
        before_post()
        start = time.perf_counter()
        time.sleep(delay)
        times.append((time.perf_counter() - start) * 1000)
        return REPLY

    def work():
        while not stopped.is_set():
            if not run_service_once(engine, GoalProvider(), {"journal_extract": respond}):
                stopped.wait(0.1)

    try:
        until = time.monotonic() + 10
        while not server.started:
            if time.monotonic() > until or not thread.is_alive():
                raise RuntimeError("无法启动本次服务，未向该端口发送数据。")
            thread.join(0.05)
        with (
            patch(
                "app.service_policy.deployed", side_effect=lambda _r, _c, p: p == "journal_extract"
            ),
            patch("app.goal_provider._post", side_effect=RuntimeError("external model disabled")),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            worker = pool.submit(work)
            try:
                yield (api.state.engine, times)
            finally:
                stopped.set()
                worker.result(timeout=30)
    finally:
        server.should_exit = True
        thread.join()
        engine.dispose()


def peak_count(spans):
    events = [(start, 1) for start, _ in spans] + [(end, -1) for _, end in spans if end is not None]
    active = peak = 0
    for _, change in sorted(events):
        active += change
        peak = max(active, peak)
    return peak


def show_jobs(rows, saved, times, results, batches):
    enqueue = [t for p, s, t in results if p == "service-jobs" and s == "ok"]
    # Reconstruct queued intervals, including jobs that failed before a worker claimed them.
    queued = []
    for row in rows:
        end = row["waiting"] if row["waiting"] is not None else row["total"]
        queued.append((row["created"], None if end is None else row["created"] + end))
    print(
        "jobs",
        json.dumps(
            {
                "states": Counter(r["status"] for r in rows),
                "errors": Counter(r["error_code"] for r in rows if r["error_code"]),
                "enqueue_ms": p95(enqueue),
                "max_queue": peak_count(queued),
                "queue_ms": p95([r["waiting"] for r in rows if r["waiting"] is not None]),
                "simulation_n": len(times),
                "simulation_ms": p95(times),
                "total_ms": p95([r["total"] for r in rows if r["status"] == "succeeded"]),
            }
        ),
    )
    print("saved", saved, flush=True)
    return (
        saved == ACTIONS["records"] * batches
        and len(rows) == len(times) == len(enqueue) == ACTIONS["service-jobs"] * batches
        and all(row["status"] == "succeeded" for row in rows)
    )


def measure(phase, batches, interval, sessions, *, gateway=None, web=None):
    """Never catch up by overlapping batches or admitting requests past a scheduled slot."""
    results = []
    peak = connections = backlog = late = 0
    worst_lag = 0.0
    with ThreadPoolExecutor(max_workers=len(BATCH)) as pool:
        start = time.perf_counter()
        cpu = time.process_time()
        window_end = start + batches * interval if interval else None
        for i in range(batches):
            target = start + i * interval
            slot_end = target + interval if interval else None
            if interval:
                lag = time.perf_counter() - target
                if i and lag > 0:
                    backlog += 1
                    worst_lag = max(worst_lag, lag)
                if lag >= interval:
                    results.extend((p, "not_sent", 0) for p in BATCH)
                    continue
                time.sleep(max(0, -lag))
            barrier = Barrier(len(BATCH))
            spans = []
            futures = [
                pool.submit(
                    exercise,
                    path,
                    sessions[(j + 7 * i) % 30],
                    barrier,
                    len(BATCH) * i + j + 1,
                    gateway=gateway,
                    slot_end=slot_end,
                    window_end=window_end,
                    spans=spans,
                )
                for j, path in enumerate(BATCH)
            ]
            if web is not None:
                while not all(f.done() for f in futures):
                    connections = max(connections, web.pool.checkedout())
                    time.sleep(0.01)
            results.extend(f.result() for f in futures)
            peak = max(peak, peak_count(spans))
            if slot_end is not None:
                late += sum(end > slot_end for _, end in spans)
            if (i + 1) % 10 == 0:
                print(
                    "progress",
                    phase,
                    i + 1,
                    "of",
                    batches,
                    "failures",
                    sum(status != "ok" for _, status, _ in results),
                    flush=True,
                )
        if window_end is not None:
            time.sleep(max(0, window_end - time.perf_counter()))
        elapsed = time.perf_counter() - start
        print(
            "seconds",
            round(elapsed, 2),
            "process_cpu_seconds",
            round(time.process_time() - cpu, 2),
            "peak_clients",
            peak,
            "backlogged_batches",
            backlog,
            "max_backlog_ms",
            round(worst_lag * 1000, 2),
            "requests_past_slot",
            late,
        )
        if web is not None:
            print(
                "max_web_connections", connections, "web_connections_after", web.pool.checkedout()
            )
    for path, count in ACTIONS.items():
        matches = [(s, t) for p, s, t in results if p == path]
        values = [t for s, t in matches if s == "ok"]
        states = Counter(s for s, _ in matches)
        print(
            path,
            json.dumps(
                {
                    "expected": count * batches,
                    "n": len(matches),
                    "ok": len(values),
                    "errors": len(matches) - len(values) - states["timeout"] - states["not_sent"],
                    "timeout": states["timeout"],
                    "not_sent": states["not_sent"],
                    "p95_ms": p95(values),
                    "success_per_sec": round(len(values) / elapsed, 3),
                    "states": states,
                }
            ),
            flush=True,
        )
    complete = (
        len(results) == len(BATCH) * batches
        and all(status == "ok" for _, status, _ in results)
        and (not interval or elapsed < batches * interval + 1)
    )
    return results, complete


def run_round(phase, batches, interval, delay, *, gateway=False):
    print("phase", phase, "batches", batches, "interval", interval, "delay", delay, flush=True)
    if gateway:
        from gateway_performance import gateway_round

        with gateway_round(delay, REPLY) as (sessions, connect, report):
            results, complete = measure(phase, batches, interval, sessions, gateway=connect)
            rows, saved, times = report()
            return show_jobs(rows, saved, times, results, batches) and complete

    with isolated_database() as settings:
        admin = settings.engine(admin=True)
        try:
            with admin.begin() as db:
                sessions = populate(db)
            with serving(settings, delay) as (web, times):
                results, complete = measure(phase, batches, interval, sessions, web=web)
                with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
                    rows, saved = collect(db, delay)
                return show_jobs(rows, saved, times, results, batches) and complete
        finally:
            admin.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="three batches only, no target claim")
    parser.add_argument("--slow", action="store_true", help="simulate a 3 second model response")
    parser.add_argument(
        "--gateway", action="store_true", help="HTTPS via disposable local Nginx images"
    )
    args = parser.parse_args()
    delay = 3.0 if args.slow else 0.1
    print(
        "transport",
        "local-compose-https" if args.gateway else "local-http",
        "simulated journal_extract only; no real model",
        flush=True,
    )
    if args.quick:
        return run_round("smoke", 3, 0, delay, gateway=args.gateway)
    if not run_round("warmup", 10, 12, delay, gateway=args.gateway):
        return False
    rounds = [run_round(number, 50, 12, delay, gateway=args.gateway) for number in range(1, 4)]
    return all(rounds)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
