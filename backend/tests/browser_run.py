"""Run the built web app and Chrome acceptance tests on the local test database only."""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from io import TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import UUID

import uvicorn
from fastapi import FastAPI, Request, Response
from psycopg import sql
from sqlalchemy import Connection, Engine, event, text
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
    "m6-async",
    *D04_CASES,
    "m3-empty",
    "m3-route",
    "m3-edit",
    "m3-switch",
)
STUDY_D04 = (
    "m4-shared",
    "m4-recovery",
    "m4-correction",
    "m4-device",
    "m4-review",
    "m4-seconds",
    "m4-settled",
    "m4-incomplete",
    "m4-report-retry",
)
STUDY = ("m4-monthly", "m4-step", *STUDY_D04)
REVIEWS = (
    "m5-off",
    "m5-unsaved",
    "m5-retry",
    "m5-retry-local",
    "m5-accept",
    "m5-reject",
    "m5-cancel",
    "m5-withdraw",
    "m5-timeout",
    "m5-filter",
)
M6_D04 = ("m6-calendar", "m6-library", "m6-journal", "m6-manual", "m6-outcome")
V1 = ("v1-presets", "v1-graph", "v1-timer", "v1-start", "v1-videos")
M6 = (
    "m6-goals",
    "m6-fragment",
    "m6-graph",
    "m6-recovery",
    "m6-other",
    *M6_D04,
    "m6-privacy",
    "m6-services",
    "m6-admin",
    "m6-invited",
)
SUITES = {
    "baseline": (BASELINE, ("goals.spec.ts", "--grep-invert", "@regression")),
    "regression": (REGRESSION, ("goals.spec.ts", "calendar.spec.ts", "--grep", "@regression")),
    "study": (STUDY, ("study.spec.ts",)),
    "reviews": (REVIEWS, ("reviews.spec.ts",)),
    "m6": (M6, ("m6.spec.ts",)),
    "v1": (V1, ("v1.spec.ts",)),
}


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


def m6_owners(db: Connection, seeded: list[int], issuer: int, invited: str) -> dict:
    # Registration may have committed even if Chrome failed before seeing its reply.
    invitations = db.scalars(
        text("SELECT id FROM invite_codes WHERE issuer_id=:uid"), {"uid": issuer}
    ).all()
    guest = db.scalar(
        text("SELECT id FROM users WHERE username=:name AND invited_by_code=ANY(:codes)"),
        {"name": invited, "codes": list(invitations)},
    )
    ids = [*seeded, guest] if guest is not None else seeded
    subjects = db.scalars(
        text("SELECT public_id FROM users WHERE id=ANY(:ids)"), {"ids": ids}
    ).all()
    resources = db.scalars(
        text("SELECT code FROM resources WHERE owner_id=ANY(:ids)"), {"ids": ids}
    ).all()
    return {
        "ids": ids,
        "codes": list(invitations),
        "subjects": list(subjects),
        "resources": list(resources),
    }


def check_m6_cleanup(db: Connection, owners: dict) -> None:
    check_database(db)
    tables = (
        "login_sessions",
        "registration_requests",
        "learner_profiles",
        "profile_suggestions",
        "planning_state",
        "time_rules",
        "weekly_plans",
        "plan_entries",
        "edit_drafts",
        "goals",
        "stages",
        "tasks",
        "task_goals",
        "task_links",
        "knowledge_status",
        "knowledge_evidence",
        "study_records",
        "study_sessions",
        "difficulties",
        "difficulty_actions",
        "record_goals",
        "record_topics",
        "working_drafts",
        "journals",
        "journal_records",
        "journal_decisions",
        "outcomes",
        "goal_resources",
        "library_positions",
        "library_changes",
        "review_jobs",
        "service_permissions",
        "service_drafts",
        "ai_calls",
        "request_keys",
    )
    checks = [f"SELECT 1 FROM {table} WHERE user_id=ANY(:ids)" for table in tables]
    checks += [
        "SELECT 1 FROM users WHERE id=ANY(:ids)",
        "SELECT 1 FROM resources WHERE owner_id=ANY(:ids) OR code=ANY(:resources)",
        "SELECT 1 FROM resource_items WHERE resource_code=ANY(:resources)",
        "SELECT 1 FROM library_versions WHERE resource_code=ANY(:resources)",
        "SELECT 1 FROM invite_codes WHERE issuer_id=ANY(:ids) OR id=ANY(:codes)",
        "SELECT 1 FROM account_events WHERE actor_id=ANY(:ids) OR target_id=ANY(:ids)"
        " OR invitation_id=ANY(:codes)",
        "SELECT 1 FROM service_events WHERE actor_id=ANY(:ids)",
        "SELECT 1 FROM privacy_events WHERE subject=ANY(:subjects)",
    ]
    if db.scalar(text("SELECT EXISTS (" + " UNION ALL ".join(checks) + ")"), owners):
        raise RuntimeError("M6 临时数据清理不完整。")
    print(
        f"M6 已核对 {len(owners['ids'])} 个账号、{len(owners['codes'])} 个邀请及关联数据，无残留。"
    )


@contextmanager
def temporary_users(admin: Engine, cases: tuple[str, ...]):
    from app.seed import DEMO, add_example_goals, create_learner

    accounts = {
        case: {"username": "b_" + secrets.token_hex(4), "password": secrets.token_urlsafe(24)}
        for case in cases
    }
    with admin.begin() as db:
        check_database(db)
        if not db.scalar(
            text("""SELECT to_regclass('public.weekly_plans') IS NOT NULL
                       AND to_regclass('public.study_sessions') IS NOT NULL
                       AND to_regclass('public.difficulties') IS NOT NULL
                       AND EXISTS (SELECT FROM information_schema.columns
                                    WHERE table_schema='public' AND table_name='account_events'
                                      AND column_name='plan_id')""")
        ):
            raise RuntimeError("请先用 ops/start.ps1 -Environment test 完成测试库迁移。")
        if cases == REVIEWS and not db.scalar(
            text("SELECT to_regclass('public.review_jobs') IS NOT NULL")
        ):
            raise RuntimeError("请先完成测试库的 M5 迁移。")
        if cases == M6 and not db.scalar(
            text("""SELECT count(*)=2 FROM information_schema.columns
                      WHERE table_schema='public' AND (table_name,column_name) IN
                      (('users','privacy_closure_hold'),('journals','privacy_job_ids'))""")
        ):
            raise RuntimeError("请先在测试库执行 app.manage bootstrap，升级至 0016 或更高。")
        ids: list[int] = []
        issuer = None
        for case, user in accounts.items():
            if case == "m6-invited":
                continue  # Created through the real invitation UI.
            uid = create_learner(db, **user)
            ids.append(uid)
            if case == "m6-admin":
                issuer = uid
                db.execute(text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": uid})
            if case in D04_CASES or case in STUDY_D04 or case in REVIEWS or case in M6_D04:
                sample = json.loads(DEMO.read_text(encoding="utf-8"))
                if case == "m4-shared":
                    # This learner completes the shared task through the UI.
                    next(t for t in sample["tasks"] if t["code"] == "T1")["completed"] = False
                add_example_goals(db, uid, sample)
    try:
        yield accounts
    finally:
        # Review jobs cascade from difficulties. AI calls, plans, availability,
        # drafts and request keys cascade from their owners.
        tables = (
            "login_sessions",
            "difficulties",
            "study_records",
            "study_sessions",
            "task_links",
            "task_goals",
            "tasks",
            "goals",
        )
        owners = None
        model_activity = False
        with admin.begin() as db:
            check_database(db)
            if issuer is not None:
                owners = m6_owners(db, ids, issuer, accounts["m6-invited"]["username"])
                ids = owners["ids"]
                # Check before cascading deletion, report only after completing cleanup.
                model_activity = db.scalar(
                    text("""SELECT EXISTS (
                              SELECT 1 FROM ai_calls WHERE user_id=ANY(:ids)
                              UNION ALL SELECT 1 FROM review_jobs WHERE user_id=ANY(:ids)
                              UNION ALL SELECT 1 FROM service_drafts WHERE user_id=ANY(:ids))"""),
                    owners,
                )
                db.execute(text("DELETE FROM service_events WHERE actor_id=ANY(:ids)"), owners)
                db.execute(text("DELETE FROM journals WHERE user_id=ANY(:ids)"), owners)
            # All suites may now leave plan traces. Scope cleanup to this run's users.
            db.execute(
                text("DELETE FROM account_events WHERE actor_id=ANY(:ids) OR target_id=ANY(:ids)"),
                {"ids": ids},
            )
            for table in tables:
                db.execute(text(f"DELETE FROM {table} WHERE user_id=ANY(:ids)"), {"ids": ids})
            db.execute(text("DELETE FROM users WHERE id=ANY(:ids)"), {"ids": ids})
            if owners is not None:
                db.execute(text("DELETE FROM invite_codes WHERE id=ANY(:codes)"), owners)
                db.execute(text("DELETE FROM privacy_events WHERE subject=ANY(:subjects)"), owners)
        if owners is not None:
            with admin.connect() as db:
                check_m6_cleanup(db, owners)
            if model_activity:
                raise RuntimeError("本轮 M6 临时账号意外产生了 AI 调用或作业。")
            print("M6 已在清理前核对，本轮 AI 调用和作业均为 0。")
        if cases in (REGRESSION, REVIEWS):
            with admin.connect() as db:
                left = db.scalar(
                    text("""SELECT (SELECT count(*) FROM users WHERE id=ANY(:ids))
                                 + (SELECT count(*) FROM review_jobs WHERE user_id=ANY(:ids))
                                 + (SELECT count(*) FROM ai_calls WHERE user_id=ANY(:ids))"""),
                    {"ids": ids},
                )
            if left:
                raise RuntimeError("本轮临时账号、作业或调用账目清理不完整。")
            print(f"已核对本轮 {len(ids)} 个临时账号，账号、作业和调用账目均无残留。")


def install_goal_parser(api: FastAPI) -> None:
    """Exercise the real reservation, consent and polling code with one local fixture."""
    from app.goal_candidate import GoalCandidate, GoalInput
    from app.goal_provider import Parsed

    if api.state.settings.environment != "test" or api.state.goal_parser is not None:
        raise RuntimeError("目标验收仅允许本机隔离的假解析器。")

    def parse(draft: GoalInput, before_post: Callable[[], None]) -> Parsed:
        if draft.description != "想用 Python 合并 Excel 月报，新增第三家应为五行，合计235。":
            raise ValueError("Unexpected synthetic input.")
        before_post()
        time.sleep(1.25)
        return Parsed(
            GoalCandidate(
                title="用 Python 合并门店月报", criteria=None, missing=["怎么核对结果？"]
            ),
            123,
            45,
        )

    api.state.goal_parser = parse


def install_review_worker(api: FastAPI, accounts: dict[str, dict[str, str]]) -> None:
    """Expose a single deterministic worker step on the temporary reviews app only."""
    from app.auth import Current
    from app.config import GoalProvider, Settings
    from app.goal_provider import ProviderFailure
    from app.http import Database, Problem
    from app.review_provider import ReviewCandidate, Reviewed, ReviewInput
    from app.worker import run_once
    from app.writes import begin_write

    settings: Settings = api.state.settings
    if (
        settings.environment != "test"
        or api.state.goal_parser is not None
        or set(accounts) != set(REVIEWS)
    ):
        raise RuntimeError("本机合成响应仅用于 reviews 测试组。")
    scenarios = {user["username"]: name for name, user in accounts.items()}
    api.state.review_enabled = True

    @api.post("/_test/reviews/{job_id}", include_in_schema=False)
    def step(job_id: UUID, request: Request, response: Response, current: Current, db: Database):
        scenario = scenarios.get(current.session.account.username)
        if not request.client or request.client.host != HOST or not scenario:
            raise Problem(403, "FORBIDDEN", "仅限本轮临时账号。")
        uid = current.user_id
        if not db.scalar(
            text("SELECT 1 FROM review_jobs WHERE user_id=:uid AND id=:jid"),
            {"uid": uid, "jid": job_id},
        ):
            raise Problem(404, "NOT_FOUND", "未找到本人的测试作业。")
        write = begin_write(request, response, db, uid)
        if write.replay:
            return {"data": json.loads(write.replay)}
        calls = 0

        def reviewer(_draft: ReviewInput, before_post: Callable[[], None]) -> Reviewed:
            nonlocal calls
            before_post()
            calls += 1
            if scenario == "m5-timeout":
                raise ProviderFailure("AI_TIMEOUT")
            return Reviewed(
                ReviewCandidate(
                    possible_cause="组合筛选时，两个条件可能没有分别加括号。",
                    next_action="先分别检查两个筛选条件，再合并。",
                    check="挑一行同时满足两个条件的数据核对。",
                ),
                input_tokens=80,
                output_tokens=36,
            )

        # run_once normally claims the oldest job across all users. This updatable
        # view is private to these connections and disappears on disposal.
        engine = settings.engine()

        @event.listens_for(engine, "connect")
        def scope_queue(connection, _record):
            connection.execute(
                sql.SQL("""CREATE TEMP VIEW review_jobs AS
                    SELECT * FROM public.review_jobs WHERE user_id={} AND id={}
                    WITH LOCAL CHECK OPTION""").format(sql.Literal(uid), sql.Literal(job_id))
            )
            connection.commit()

        try:
            advanced = run_once(engine, GoalProvider(), reviewer)
        finally:
            engine.dispose()
        result = {"advanced": advanced, "calls": calls}
        write.remember(json.dumps(result))
        return {"data": result}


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


def run_chrome(npm: str, accounts: dict[str, dict[str, str]], filters: tuple[str, ...]) -> int:
    env = os.environ.copy()
    for key in ("DEBUG", "PWDEBUG", "SP_ENV_FILE"):
        env.pop(key, None)
    env.update(
        SP_BROWSER_TEST="1", SP_BROWSER_USERS=json.dumps(accounts), npm_config_offline="true"
    )
    command = [npm, "run", "test:e2e", "--", "--reporter=list", *filters]
    # An error snapshot can include the one-time invitation shown in the admin UI.
    m6 = "m6-admin" in accounts
    with TemporaryDirectory(prefix="skillpath-acceptance-") if m6 else nullcontext() as output:
        if output:
            command.append(f"--output={output}")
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
    if m6:
        # Invitation tokens are generated by the API, not in the runner.
        report = re.sub(r"(?<![\w-])[A-Za-z0-9_-]{32,}(?![\w-])", "[redacted]", report)
        for user in accounts.values():
            report = report.replace(user["username"], "[synthetic]")
    print(report, end="")
    return result.returncode


def seed_held_timer(db: Connection, uid: int) -> None:
    """Match the goal-less, paused session after closure replay in test_accounts."""
    db.execute(
        text("""
        WITH task AS (
            INSERT INTO tasks(user_id,title,estimated_min,state)
            VALUES(:uid,'核对工作簿',30,'pending') RETURNING user_id,id,title
        )
        INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,
            version,started_at,elapsed_sec,position,position_edited,pauses)
        SELECT user_id,id,title,'完成练习','task','paused',2,
            now()-interval '9 hours 15 minutes',300,'第 3 步',true,
            jsonb_build_array(
                jsonb_build_object('start',now()-interval '9 hours 10 minutes',
                                   'end',now()-interval '9 hours'),
                jsonb_build_object('start',now(),'end',NULL,
                                   'pending_start',now()-interval '9 hours'))
        FROM task
    """),
        {"uid": uid},
    )


def run_v1(npm: str, filters: tuple[str, ...]) -> int:
    """Simulate editorial approval only inside an empty, disposable test database."""
    from d07_fixture import isolated_database

    from app.catalog import Catalog
    from app.main import create_app
    from app.seed import create_learner

    with isolated_database() as test:
        api = create_app(replace(test, origin=ORIGIN))
        admin = test.engine(admin=True)
        try:
            if api.state.goal_parser is not None or api.state.review_enabled:
                raise RuntimeError("V1 验收必须关闭外部模型。")
            with admin.begin() as db:
                if (
                    not test.database.startswith("skillpath_test_d07_")
                    or db.scalar(text("SELECT current_database()")) != test.database
                    or db.scalar(text("SELECT count(*) FROM users"))
                ):
                    raise RuntimeError("V1 只在本轮新建的空白测试库中模拟资料审核。")
                codes = [r.code for r in Catalog.load().additions().resources]
                count = db.execute(
                    text("""
                    UPDATE resources SET status='published', library_managed=true
                    WHERE code=ANY(:codes) AND status='preview' AND owner_id IS NULL
                """),
                    {"codes": codes},
                ).rowcount
                if count != len(codes):
                    raise RuntimeError("新增预览材料与测试清单不一致。")
                accounts = {}
                for key in V1:
                    account = {
                        "username": "b_" + secrets.token_hex(4),
                        "password": secrets.token_urlsafe(24),
                    }
                    uid = create_learner(db, **account)
                    if key == "v1-timer":
                        seed_held_timer(db, uid)
                    accounts[key] = account
            with serve(api):
                status = run_chrome(npm, accounts, filters)
            with admin.connect() as db:
                if db.scalar(text("SELECT count(*) FROM ai_calls")):
                    raise RuntimeError("V1 离线场景出现意外的 AI 调用。")
            return status
        finally:
            api.state.engine.dispose()
            admin.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for suite, help_text in (
        ("baseline", "只运行初版三项浏览器基线"),
        ("regression", "只运行 M2、M3 回归场景"),
        ("study", "只运行 M4 学习与续学场景"),
        ("reviews", "只运行 M5 困难建议与授权场景（本机合成响应）"),
        ("m6", "只运行 M6 受邀账号和个人学习场景（外部服务关闭）"),
        ("v1", "只运行 V1 多预设、知识图谱与计时恢复场景，使用独立临时库"),
    ):
        group.add_argument(
            f"--{suite}", dest="suite", action="store_const", const=suite, help=help_text
        )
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
    admin = settings.engine(admin=True)
    try:
        status = 0
        for name, (cases, filters) in SUITES.items():
            if args.suite and args.suite != name:
                continue
            print(f"Chrome · {name} · {ORIGIN}", flush=True)
            if name == "v1":
                result = run_v1(npm, filters)
                status = status or result
                continue
            # Each app has its own login window. serve() joins the previous
            # server thread before another suite can bind the same port.
            api = create_app(settings)
            try:
                with api.state.engine.connect() as db:
                    check_database(db)
                with temporary_users(admin, cases) as accounts:
                    if name == "regression":
                        install_goal_parser(api)
                    if name == "reviews":
                        install_review_worker(api, accounts)
                    if name == "m6" and (
                        api.state.goal_parser is not None or api.state.review_enabled
                    ):
                        raise RuntimeError("M6 验收必须关闭外部模型。")
                    with serve(api):
                        result = run_chrome(npm, accounts, filters)
                        status = status or result
            finally:
                api.state.engine.dispose()
        return status
    finally:
        admin.dispose()


if __name__ == "__main__":
    # A redirected Windows console can default to GBK, which cannot print Playwright's markers.
    if isinstance(sys.stdout, TextIOWrapper) and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
