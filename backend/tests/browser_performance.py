"""D07-LOCAL: real Chrome and 19 simultaneous synthetic HTTP clients on loopback.

Use --quick for four smoke samples or --full for an independent 2-minute warm-up
and 120 measured batches. Neither mode runs the separate HTTP benchmark.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Barrier, BrokenBarrierError, Thread

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
PORT = 5188
ORIGIN = f"http://127.0.0.1:{PORT}"
PAGES = ("workspace", "knowledge")
CACHES = ("cold", "hot")
INTERVAL = 12
TARGET_MS = 2000


class MeasurementError(RuntimeError):
    """Only fixed diagnostic strings may be included in a report."""


def freeze_dist(directory):
    # Other agents may rebuild dist while the measurements are running.
    dist = FRONTEND / "dist"
    digest = hashlib.sha256()
    for source in [
        dist / "index.html",
        dist / "mark.svg",
        dist / "path.svg",
        *sorted((dist / "assets").iterdir()),
    ]:
        name = source.relative_to(dist)
        content = source.read_bytes()
        digest.update(name.as_posix().encode() + b"\0" + content)
        target = directory / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(content)
    return digest.hexdigest()


def create_site(settings, directory):
    from browser_run import WebFiles

    from app.main import create_app

    api = create_app(settings)
    if api.state.goal_parser is not None or api.state.review_enabled:
        raise MeasurementError("model configuration must be offline")
    api.mount("/", WebFiles(directory=directory))

    @api.middleware("http")
    async def cache(request, call_next):
        # The API sets no-store globally. Reproduce deploy/nginx.conf for static files.
        response = await call_next(request)
        path = request.url.path
        if path in ("/workspace", "/knowledge"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            )
        elif response.status_code == 200:
            if re.fullmatch(r"/assets/[\w.-]+-[\w-]+\.(js|css|woff2|svg|png)", path):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif path in ("/mark.svg", "/path.svg"):
                response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    return api


@contextmanager
def chrome(node, narrow):
    command = [node, "acceptance/d07_browser.mjs"]
    if narrow:
        command.append("--narrow")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SP_", "PW", "DEBUG"))}
    env["SP_D07_BROWSER"] = "1"
    # Tokens travel only through stdin. Never echo subprocess errors, cookies or page content.
    with subprocess.Popen(
        command,
        cwd=FRONTEND,
        env=env,
        text=True,
        encoding="utf-8",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as child:
        incoming: Queue[str] = Queue()
        assert child.stdout and child.stdin
        reader, writer = child.stdout, child.stdin

        def pump():
            for line in reader:
                incoming.put(line)
            incoming.put("")

        def exchange(op=None, **values):
            if op:
                writer.write(json.dumps({"op": op, **values}) + "\n")
                writer.flush()
            try:
                raw = incoming.get(timeout=35 if not op else 20)
            except Empty:
                raise MeasurementError("driver timeout") from None
            if not raw:
                raise MeasurementError("driver disconnected")
            report = json.loads(raw)
            if report["status"] == "driver_failed":
                raise MeasurementError("Chrome startup or context preparation failed")
            return report

        thread = Thread(target=pump, daemon=True)
        thread.start()
        try:
            info = exchange()
            if info["status"] != "launched":
                raise MeasurementError("driver startup failed")
            yield exchange, info
        finally:
            writer.close()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            thread.join(timeout=2)


def http_sample(gate, path, session, ordinal):
    from performance_run import exercise

    class Start:
        sent = None

        def wait(self, timeout):
            gate.wait(timeout)
            self.sent = time.time_ns() / 1e6

    start = Start()
    _, status, elapsed = exercise(path, session, start, ordinal, port=PORT)
    end = time.time_ns() / 1e6
    return path, status, elapsed, start.sent, end


def run_batch(pool, exchange, sessions, index, due, interval, primed):
    from performance_run import BATCH

    # The first workspace slot belongs to Chrome. Rotate all 30 accounts through
    # each page/cache condition, keeping the same account for the paired hot tab.
    pair, mode = divmod(index, 2)
    repeat, page_index = divmod(pair, 2)
    page, cache = PAGES[page_index], CACHES[mode]
    user = (7 * repeat + 13 * page_index) % 30
    step = 1 if cache == "cold" else -1
    previous = time.perf_counter()
    row = {
        "batch": index + 1,
        "page": page,
        "cache": cache,
        "sample": repeat + 1,
        "backlog_ms": round(max(0, previous - due) * 1000, 3) if interval and index else 0,
    }
    if cache == "hot" and not primed:
        return dict(row, status="not_sent", cause="no_cold_sample", http=[], peak_clients=0)
    if interval and previous >= due + interval:
        return dict(row, status="not_sent", cause="missed_slot", http=[], peak_clients=0)
    options = {"token": sessions[user][0]} if cache == "cold" else {}
    ready = exchange("prepare", target=page, cache=cache, **options)
    if ready["status"] != "ready":
        raise MeasurementError("driver preparation failed")
    if interval and time.perf_counter() >= due + interval:
        return dict(row, status="not_sent", cause="late_preparation", http=[], peak_clients=0)
    if interval:
        time.sleep(max(0, due - time.perf_counter() - 0.05))
    gate = Barrier(20)
    futures = [
        pool.submit(http_sample, gate, path, sessions[(user + step * j) % 30], 20 * index + j)
        for j, path in enumerate(BATCH[1:], 1)
    ]
    if interval:
        time.sleep(max(0, due - time.perf_counter()))
    sent = None
    try:
        gate.wait(5)
    except BrokenBarrierError:
        row.update(status="not_sent", cause="barrier")
    else:
        sent = time.time_ns() / 1e6
        row["lateness_ms"] = round((time.perf_counter() - due) * 1000, 3) if interval else None
        row["dispatch_epoch_ms"] = round(sent, 3)
        row.update(exchange("go"))
    http = [f.result() for f in futures]
    row["http"] = [
        {
            "path": path,
            "status": state,
            "ms": round(ms, 3) if ms else None,
            "start_ms": round(start - sent, 3) if sent and start else None,
            "end_ms": round(end - sent, 3) if sent and start else None,
        }
        for path, state, ms, start, end in http
    ]
    # Client operations overlap from dispatch until response or first actionable frame.
    windows = [(start, end) for _, _, _, start, end in http if start is not None]
    if sent is not None and "navigation_epoch_ms" in row:
        nav = row.pop("navigation_epoch_ms")
        row["nav_dispatch_ms"] = round(nav - sent, 3)
        windows.append((nav, nav + row["ready_ms"]))
    row["peak_clients"] = max((sum(a <= t < b for a, b in windows) for t, _ in windows), default=0)
    return row


def verify_writes(db, times, batches, delay):
    # The four unpaced smoke batches can leave eight jobs on the single worker.
    # Drain only after timing has stopped, never extend a measurement interval.
    deadline = time.monotonic() + 10 + delay * 8
    while True:
        states = Counter(db.scalars(text("SELECT status FROM service_drafts")).all())
        if not (states["queued"] + states["running"]) or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    saved = db.scalar(text("SELECT count(*) FROM study_records WHERE source='manual'"))
    ok = saved == 4 * batches and len(times) == 2 * batches and states == {"succeeded": 2 * batches}
    return {"saved": saved, "simulated_calls": len(times), "jobs": states, "writes_ok": ok}


def summarize(emit, phase, rows, interval, elapsed, writes):
    from performance_run import BATCH, p95

    http = [item for row in rows for item in row["http"]]
    states = Counter(item["status"] for item in http)
    missing = len(rows) * (len(BATCH) - 1) - len(http)
    if missing:
        states["not_sent"] += missing
    peaks = Counter(row["peak_clients"] for row in rows)
    late = sum(row["backlog_ms"] > 0 for row in rows)
    complete = (
        writes["writes_ok"]
        and states == {"ok": len(rows) * 19}
        and all(row["status"] == "ok" for row in rows)
        and peaks == {20: len(rows)}
        and not late
        and (not interval or elapsed <= interval * len(rows) + 1)
    )
    within = True
    groups = []
    for page in PAGES:
        for cache in CACHES:
            samples = [r for r in rows if r["page"] == page and r["cache"] == cache]
            times = [r["ready_ms"] for r in samples if r["status"] == "ok"]
            value = p95(times)
            groups.append(
                {
                    "page": page,
                    "cache": cache,
                    "n": len(times),
                    "p95_ms": value,
                    "states": Counter(r["status"] for r in samples),
                }
            )
            within &= len(times) == 30 and value is not None and value <= TARGET_MS
    assessed = phase == "measured" and complete
    emit(
        "summary",
        phase=phase,
        seconds=round(elapsed, 3),
        http_states=states,
        http_ok_per_sec=round(states["ok"] / elapsed, 3),
        peak_clients=peaks,
        backlogged_batches=late,
        complete=complete,
        browser=groups,
        **writes,
        local_p95_le_2000_ms=within if assessed else None,
    )
    return complete and (phase != "measured" or within)


def run_phase(emit, phase, batches, interval, directory, node, narrow, delay):
    from d07_fixture import isolated_database, populate
    from performance_run import BATCH, serving

    if len(BATCH) != 20 or BATCH[0] != "workspace":
        raise MeasurementError("D07 workload changed")
    with isolated_database() as base:
        settings = replace(base, origin=ORIGIN)
        if not re.fullmatch(r"skillpath_test_d07_[0-9a-f]{32}", settings.database):
            raise MeasurementError("unexpected database")
        admin = settings.engine(admin=True)
        try:
            with admin.begin() as db:
                if db.scalar(text("SELECT current_database()")) != settings.database:
                    raise MeasurementError("not the fresh D07 database")
                sessions = populate(db)
                version = db.scalar(text("SHOW server_version"))
                revision = db.scalar(text("SELECT version_num FROM alembic_version"))
            if len(sessions) != 30 or len({s[0] for s in sessions}) != 30:
                raise MeasurementError("expected 30 independent sessions")
            with (
                serving(settings, delay, port=PORT, app=create_site(settings, directory)) as (
                    _,
                    times,
                ),
                chrome(node, narrow) as (exchange, info),
                ThreadPoolExecutor(max_workers=19) as pool,
            ):
                emit(
                    "phase",
                    phase=phase,
                    batches=batches,
                    interval_seconds=interval,
                    postgres=version,
                    schema=revision,
                    **info,
                )
                start = time.perf_counter() + (0.5 if interval else 0)
                rows = []
                for i in range(batches):
                    due = start + i * interval if interval else time.perf_counter()
                    primed = bool(rows and rows[-1]["status"] == "ok")
                    row = run_batch(pool, exchange, sessions, i, due, interval, primed)
                    rows.append(row)
                    emit("sample", phase=phase, **row)
                if interval:
                    time.sleep(max(0, start + interval * batches - time.perf_counter()))
                elapsed = time.perf_counter() - start
                with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
                    writes = verify_writes(db, times, batches, delay)
                result = summarize(emit, phase, rows, interval, elapsed, writes)
        finally:
            admin.dispose()
    emit("cleanup", phase=phase, database_dropped=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--quick", action="store_true", help="four smoke batches, no threshold claim")
    mode.add_argument(
        "--full", action="store_true", help="10 warm-up + 120 measured batches at 12 s"
    )
    parser.add_argument(
        "--narrow", action="store_true", help="390x844 viewport instead of 1440x900"
    )
    parser.add_argument("--output", type=Path, help="create a new UTF-8 JSONL file for raw samples")
    parser.add_argument("--slow", action="store_true", help="simulate a 3 second model response")
    args = parser.parse_args()
    delay = 3.0 if args.slow else 0.1
    if args.output and args.output.suffix.lower() != ".jsonl":
        parser.error("--output needs a new .jsonl file")
    expected = ROOT / ".env.test"
    if (
        os.environ.get("APP_ENV") == "prod"
        or "SP_SERVICE" in os.environ
        or Path(os.environ.get("SP_ENV_FILE", expected)).resolve() != expected
        or not expected.is_file()
        or expected.is_symlink()
    ):
        parser.error("only the repository .env.test is permitted")
    os.environ["SP_ENV_FILE"] = str(expected)
    sys.path.insert(0, str(ROOT / "backend"))
    node = shutil.which("node")
    if not node and os.name == "nt":
        local = Path(r"C:\Program Files\nodejs\node.exe")
        node = str(local) if local.is_file() else None
    if not node:
        parser.error("Node is required")
    with (
        args.output.open("x", encoding="utf-8") if args.output else nullcontext() as raw,
        TemporaryDirectory(prefix="skillpath-d07-site-") as directory,
    ):

        def emit(event, **fields):
            data = {"event": event, **fields}
            if raw:
                print(json.dumps(data), file=raw, flush=True)
                data.pop("http", None)
            print(json.dumps(data), flush=True)

        site = Path(directory)
        emit(
            "run",
            environment="D07-LOCAL",
            started=datetime.now(UTC).isoformat(),
            mode="quick" if args.quick else "full",
            origin=ORIGIN,
            transport="loopback HTTP, Uvicorn",
            machine=platform.platform(),
            python=platform.python_version(),
            dist_sha256=freeze_dist(site),
            cache="fresh cookie-only context, then new tab in same context; immutable bundles",
            browser_slot="workspace",
            http_clients=19,
            simulated_delay_ms=delay * 1000,
        )
        if args.quick:
            return run_phase(emit, "smoke", 4, 0, site, node, args.narrow, delay)
        if not run_phase(emit, "warmup", 10, INTERVAL, site, node, args.narrow, delay):
            return False
        return run_phase(emit, "measured", 120, INTERVAL, site, node, args.narrow, delay)


if __name__ == "__main__":
    try:
        raise SystemExit(0 if main() else 1)
    except Exception as exc:
        # Driver errors may contain parameters. Keep diagnostics independent of private data.
        reason = str(exc) if isinstance(exc, MeasurementError) else type(exc).__name__
        print("D07-LOCAL failed:", reason, file=sys.stderr)
        raise SystemExit(1) from None
