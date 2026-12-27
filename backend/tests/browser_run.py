"""Run the built web app and Chrome acceptance tests on the local test database only."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from io import TextIOWrapper
from pathlib import Path
from threading import Thread

import uvicorn
from sqlalchemy import Connection, Engine, text
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
HOST = "127.0.0.1"
PORT = 5175
ORIGIN = f"http://{HOST}:{PORT}"
BASELINE = ("route", "draft", "expired")
D04_CASES = ("m3-d04", "m3-lock", "m3-race", "m3-retry")
REGRESSION = (
    "logout",
    "minutes",
    "language",
    "conflict",
    *D04_CASES,
    "m3-empty",
    "m3-route",
    "m3-edit",
    "m3-switch",
)


def check_build(frontend: Path) -> None:
    index = frontend / "dist" / "index.html"
    rebuild = "请在仓库根目录运行 npm.cmd --prefix frontend run build 重新构建前端。"
    if not index.is_file():
        raise RuntimeError(f"缺少 frontend/dist/index.html。{rebuild}")
    src = frontend / "src"
    if not src.is_dir():
        raise RuntimeError("缺少 frontend/src，无法核对前端构建时间。")
    built = index.stat().st_mtime_ns
    for source in src.rglob("*"):
        if source.is_file() and source.stat().st_mtime_ns > built:
            raise RuntimeError(f"{source.relative_to(frontend)} 比 dist/index.html 新。{rebuild}")


class WebFiles(StaticFiles):
    def get_path(self, scope: Scope) -> str:
        # A missing API endpoint must never look like a successful HTML response.
        if scope["path"] == "/api" or scope["path"].startswith("/api/"):
            raise HTTPException(404)
        path = super().get_path(scope)
        return path if Path(path).suffix else "index.html"


def check_database(db: Connection) -> None:
    if db.scalar(text("SELECT current_database()")) != "skillpath_test":
        raise RuntimeError("浏览器验收仅可连接 skillpath_test。")


@contextmanager
def temporary_users(admin: Engine, cases: tuple[str, ...]):
    from app.seed import DEMO, add_example_goals, create_learner

    accounts = {
        case: {"username": "b_" + secrets.token_hex(4), "password": secrets.token_urlsafe(24)}
        for case in cases
    }
    with admin.begin() as db:
        check_database(db)
        if not db.scalar(text("SELECT to_regclass('public.weekly_plans') IS NOT NULL")):
            raise RuntimeError("请先用 ops/start.ps1 -Environment test 完成测试库迁移。")
        ids = []
        for case, user in accounts.items():
            uid = create_learner(db, **user)
            ids.append(uid)
            if case in D04_CASES:
                add_example_goals(db, uid, json.loads(DEMO.read_text(encoding="utf-8")))
    try:
        yield accounts
    finally:
        # Plans, availability, stages, drafts and request keys cascade from these users.
        tables = ("login_sessions", "study_records", "task_links", "task_goals", "tasks", "goals")
        with admin.begin() as db:
            check_database(db)
            for table in tables:
                db.execute(text(f"DELETE FROM {table} WHERE user_id=ANY(:ids)"), {"ids": ids})
            db.execute(text("DELETE FROM users WHERE id=ANY(:ids)"), {"ids": ids})


@contextmanager
def serve(api):
    api.mount("/", WebFiles(directory=FRONTEND / "dist"))
    config = uvicorn.Config(
        api,
        host=HOST,
        port=PORT,
        access_log=False,
        log_level="warning",
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    worker = Thread(target=server.run, name="skillpath-browser-test", daemon=True)
    worker.start()
    try:
        # An unrelated process already on 5175 must never receive the test credentials.
        deadline = time.monotonic() + 10
        while not server.started:
            if not worker.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError(f"本次测试服务未能启动，请检查 {ORIGIN} 端口。")
            worker.join(0.05)
        yield
    finally:
        server.should_exit = True
        worker.join()


def run_chrome(npm: str, accounts: dict[str, dict[str, str]], cases: tuple[str, ...]) -> int:
    env = os.environ.copy()
    for key in ("DEBUG", "PWDEBUG", "SP_ENV_FILE"):
        env.pop(key, None)
    env.update(SP_BROWSER_TEST="1", SP_BROWSER_USERS=json.dumps(accounts))
    command = [npm, "run", "test:e2e", "--", "--reporter=list"]
    if cases == BASELINE:
        command.extend(["--grep-invert", "@regression"])
    elif cases == REGRESSION:
        command.extend(["--grep", "@regression"])
    result = subprocess.run(
        command,
        cwd=FRONTEND,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    # Playwright can include fill arguments in a failed locator's call log.
    report = result.stdout
    for user in accounts.values():
        report = report.replace(user["password"], "[redacted]")
    print(report, end="")
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--baseline", action="store_true", help="只运行初版三项浏览器基线")
    group.add_argument("--regression", action="store_true", help="只运行审查追加的回归场景")
    args = parser.parse_args()
    check_build(FRONTEND)
    if not __package__:  # Also support python tests/browser_run.py from backend/.
        sys.path.insert(0, str(ROOT / "backend"))
    from app.config import Settings

    expected = ROOT / ".env.test"
    if Path(os.environ.get("SP_ENV_FILE", str(expected))).resolve() != expected:
        raise RuntimeError("浏览器验收只允许使用仓库根目录的 .env.test。")
    os.environ["SP_ENV_FILE"] = str(expected)
    settings = Settings.load()
    if (settings.environment, settings.database, settings.port) != (
        "test",
        "skillpath_test",
        55434,
    ):
        raise RuntimeError("浏览器验收的测试库配置不符。")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("未找到 npm。")

    # app.main creates its default application on import. Validate the environment first.
    from app.main import create_app

    settings = replace(settings, origin=ORIGIN)
    api = create_app(settings)
    admin = settings.engine(admin=True)
    try:
        with api.state.engine.connect() as db:
            check_database(db)
        cases = BASELINE + REGRESSION
        if args.baseline:
            cases = BASELINE
        elif args.regression:
            cases = REGRESSION
        with temporary_users(admin, cases) as accounts, serve(api):
            return run_chrome(npm, accounts, cases)
    finally:
        admin.dispose()
        api.state.engine.dispose()


if __name__ == "__main__":
    # A redirected Windows console can default to GBK, which cannot print Playwright's markers.
    if isinstance(sys.stdout, TextIOWrapper) and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
