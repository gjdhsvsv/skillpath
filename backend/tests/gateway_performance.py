"""D07 transport for performance_run.py --gateway. Only the disposable project is modified."""

import json
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from deployment_run import GatewayConnection, isolated_project, start_services, tls_context

# No provider credentials or outbound networks on either service. Keep production.web's host
# and readiness checks. Only the journal queue is enabled, with the normal per-user policy.
WEB = r"""
import os, time, uvicorn
from sqlalchemy import event
from unittest.mock import patch
from production import web
with patch("app.service_policy.deployed", lambda _r, cfg, purpose: bool(cfg) and purpose == "journal_extract"), \
     patch("app.goal_provider._post", side_effect=RuntimeError("external model disabled")):
    site = web()
    pool = site.state.engine.pool
    connect = pool.connect
    fd = os.open("/tmp/d07-pool", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    @event.listens_for(pool, "connect")
    def new_connection(_dbapi, _record):
        os.write(fd, b"open\n")
    def measured_connect():
        started = time.perf_counter()
        connection = connect()
        elapsed = (time.perf_counter() - started) * 1000
        os.write(fd, f"{elapsed:.4f} {pool.checkedout()}\n".encode())
        return connection
    pool.connect = measured_connect
    uvicorn.run(site, host="0.0.0.0", port=8000, access_log=False, proxy_headers=False, log_level="critical")
"""

WORKER = """
import sys, time
from pathlib import Path
from app.config import GoalProvider, Settings
from app.service_candidates import Journal, Reply
from app.service_worker import run_service_once
from production import POLL

delay = float(sys.argv[1])
reply = Reply(Journal.model_validate_json(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
engine = Settings.load().engine()
times = Path("/tmp/d07-ms")

def respond(_draft, before_post):
    before_post()
    start = time.perf_counter()
    time.sleep(delay)
    elapsed = (time.perf_counter() - start) * 1000
    with times.open("a") as out:
        print(elapsed, file=out)
    return reply

while True:
    worked = run_service_once(engine, GoalProvider(), {"journal_extract": respond})
    POLL.touch()
    if not worked:
        time.sleep(0.1)
"""

# Feed the same fixture over stdin. No test files in images or host directories mounted in them.
SEED = """
import json
from app.catalog import Catalog
from app.seed import release_reviewed_sample

with Settings.load().engine(admin=True).begin() as db:
    if db.scalar(text("SELECT EXISTS (SELECT FROM users)")):
        raise RuntimeError("D07 requires an empty project")
    release_reviewed_sample(db, Catalog.load())
    sessions = populate(db)
print(json.dumps(sessions))
"""
REPORT = """
import json, sys
from pathlib import Path
with Settings.load().engine().connect().execution_options(isolation_level="AUTOCOMMIT") as db:
    rows, saved = collect(db, float(sys.argv[1]))
file = Path("/tmp/d07-ms")
times = [float(s) for s in file.read_text().splitlines()] if file.exists() else []
print(json.dumps([rows, saved, times]))
"""


def resource_report(compose):
    """Container-lifetime peaks and successful Web checkouts, including connect and pre-ping."""
    from math import ceil

    lines = compose("exec", "-T", "web", "cat", "/tmp/d07-pool").splitlines()
    samples = [s for s in lines if s != "open"]
    if samples:
        durations = sorted(float(s.split()[0]) for s in samples)
        print(
            "web_pool",
            json.dumps(
                {
                    "samples": len(samples),
                    "connections_opened": lines.count("open"),
                    "acquire_p95_ms": durations[ceil(len(samples) * 0.95) - 1],
                    "acquire_max_ms": durations[-1],
                    "max_checked_out": max(int(s.split()[1]) for s in samples),
                }
            ),
        )
    peaks, cpu = {}, {}
    for service in ("web", "worker", "nginx", "db"):
        raw = compose(
            "exec",
            "-T",
            service,
            "sh",
            "-c",
            "cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/cpu.stat 2>/dev/null || true",
        ).splitlines()
        peaks[service] = round(int(raw[0]) / (1024 * 1024), 1) if raw and raw[0].isdigit() else None
        for line in raw:
            if line.startswith("usage_usec "):
                cpu[service] = round(int(line.split()[1]) / 1_000_000, 2)
    print("container_peak_mib", json.dumps(peaks))
    print("container_cpu_seconds", json.dumps(cpu))


@contextmanager
def gateway_round(delay, reply):
    commands = {
        "web": ["python", "-c", WEB],
        "worker": [
            "python",
            "-c",
            WORKER,
            str(delay),
            reply.candidate.model_dump_json(),
            str(reply.input_tokens),
            str(reply.output_tokens),
        ],
    }
    fixture = Path(__file__).with_name("d07_fixture.py").read_text(encoding="utf-8")
    with isolated_project(commands) as (compose, material, began):
        sessions = json.loads(
            compose(
                "run",
                "--rm",
                "-T",
                "--no-deps",
                "--pull",
                "never",
                "setup",
                "python",
                "-",
                payload=fixture + SEED,
            )
        )
        assert len(sessions) == len({session[0] for session in sessions}) == 30
        port = start_services(compose)
        connect = partial(GatewayConnection, port, tls_context(material["tls_ca"]))
        print("Ready (seconds)", round(time.perf_counter() - began, 3), flush=True)

        def report():
            results = json.loads(
                compose("exec", "-T", "worker", "python", "-", str(delay), payload=fixture + REPORT)
            )
            resource_report(compose)
            return results

        yield sessions, connect, report
