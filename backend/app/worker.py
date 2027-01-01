"""Consume optional analyses. Run HTTP outside database transactions."""

import argparse
import logging
import time
from collections.abc import Callable
from uuid import UUID

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.analyses import reserve
from app.config import GoalProvider, Settings
from app.goal_provider import ProviderFailure
from app.http import Problem
from app.model_access import key_loader
from app.review_jobs import invalid_state, verify
from app.review_provider import (
    Reviewed,
    ReviewInput,
    reservation,
    review_difficulty,
    validate_review,
)
from app.service_candidates import configured_adapter
from app.service_maintenance import maintain, recover_jobs
from app.service_policy import FLAGS
from app.service_templates import using_template
from app.service_worker import run_service_once, settle, start_call

type Reviewer = Callable[[ReviewInput, Callable[[], None]], Reviewed]


def _finish(db: Connection, jid: UUID, status: str, code: str | None = None) -> None:
    db.execute(
        text("""
        UPDATE review_jobs SET status=:status,error_code=:code,version=version+1,
            finished_at=clock_timestamp() WHERE id=:id
    """),
        {"id": jid, "status": status, "code": code},
    )


def _locked(db: Connection, jid: UUID):
    return db.execute(
        text("""
        SELECT * FROM review_jobs WHERE id=:jid AND status='running' FOR UPDATE
    """),
        {"jid": jid},
    ).one_or_none()


def run_once(
    engine: Engine,
    config: GoalProvider,
    reviewer: Reviewer,
    *,
    current_config: Callable[[], GoalProvider | None] | None = None,
) -> bool:
    """True if one item advanced. Busy deployments leave unclaimed work for later."""

    def active() -> GoalProvider | None:
        try:
            return config if current_config is None or current_config() == config else None
        except (OSError, ValueError):
            return None

    with engine.begin() as db:
        if any(recover_jobs(db, reviews=True, limit=1)):
            return True
        # An outdated worker must leave unclaimed jobs for the new deployment.
        if active() is None:
            return False
        row = db.execute(
            text("""
            SELECT * FROM review_jobs
            WHERE status='queued'
            ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        ).one_or_none()
        if not row:
            return False
        jid = row.id
        try:
            _, draft, _, policy = verify(db, row, active())
        except Problem as e:
            _finish(db, jid, invalid_state(e), e.code)
            return True
        params = {
            "uid": row.user_id,
            "source": row.source_id,
            "v": row.source_version,
            "rev": row.auth_rev,
            "base_url": config.base_url,
            "model": config.model,
            "purpose": "difficulty_review",
            "epoch": policy.epoch,
        }
        try:
            call = reserve(
                db, params, reservation(draft, config, policy.template), config.monthly_tokens
            )
        except Problem as e:
            if e.code == "AI_BUSY":
                return False
            _finish(db, jid, "failed", e.code)
            return True
        db.execute(
            text("""
            UPDATE review_jobs SET status='running',started_at=clock_timestamp(),version=version+1
            WHERE id=:jid
        """),
            {"jid": jid},
        )

    sent = False

    def before_post() -> None:
        nonlocal sent
        if sent:
            raise ProviderFailure("AI_UNAVAILABLE")
        with engine.begin() as db:
            claimed = _locked(db, jid)
            if not claimed or verify(db, claimed, active())[1] != draft:
                raise Problem(409, "SOURCE_CHANGED", "学习反馈已变化。")
            start_call(db, call)
        sent = True

    reply = None
    candidate = None
    error = None
    try:
        with using_template(policy.template):
            reply = reviewer(draft, before_post)
        if not sent:
            raise ProviderFailure("AI_NOT_SENT")
        candidate = validate_review(reply.candidate)
    except Problem as e:
        error = ProviderFailure(e.code)
    except ProviderFailure as e:
        error = e
    except Exception:
        # Neither raw provider output nor exception messages belong in the log.
        error = ProviderFailure("AI_UNAVAILABLE" if sent else "AI_NOT_SENT")

    with engine.begin() as db:
        claimed = _locked(db, jid)
        if not claimed:
            return True
        stale = None
        try:
            if verify(db, claimed, active())[1] != draft:
                stale = Problem(409, "SOURCE_CHANGED", "学习反馈已变化。")
        except Problem as exc:
            stale = exc
        status, code = settle(db, call, sent, reply, error, stale)
        if status == "succeeded" and candidate is not None:
            db.execute(
                text("""
                UPDATE difficulties SET suggestion=:result WHERE user_id=:uid AND id=:source
            """),
                {**params, "result": Jsonb(candidate.model_dump(mode="json"))},
            )
        _finish(db, jid, status, code)
    return True


def configured_reviewer(settings: Settings, config: GoalProvider) -> Reviewer | None:
    load_key = key_loader(settings, config, "SP_DIFFICULTY_AI")
    if not load_key:
        return None

    def invoke(draft: ReviewInput, before_post: Callable[[], None]) -> Reviewed:
        secret = load_key()

        def recheck() -> None:
            if load_key() != secret:
                raise ProviderFailure("AI_NOT_SENT")
            before_post()

        return review_difficulty(draft, secret, config, before_post=recheck)

    return invoke


def main() -> int:
    parser = argparse.ArgumentParser(description="SkillPath 可选分析 Worker")
    parser.add_argument("--once", action="store_true", help="至多处理一项并退出")
    parser.add_argument(
        "--maintenance-only",
        action="store_true",
        help="每分钟清理过期文本，回收中断的目标解析和后台任务，不启用模型",
    )
    args = parser.parse_args()
    settings = Settings.load()
    try:
        config = None if args.maintenance_only else settings.goal_provider()
    except ValueError:
        print("本机服务配置无效，未启用外部分析。")
        return 1
    reviewer = configured_reviewer(settings, config) if config else None
    adapters = {
        purpose: adapter
        for purpose in FLAGS
        if config and (adapter := configured_adapter(settings, config, purpose)) is not None
    }
    if config and reviewer is None and not adapters:
        print("未启用后台分析，仅执行本地维护。")
        config = None
    engine = settings.engine()
    next_maintenance = 0.0
    try:
        while True:
            try:
                if time.monotonic() >= next_maintenance:
                    with engine.begin() as db:
                        maintain(db)
                    next_maintenance = time.monotonic() + 60
                if config is None:
                    if args.once:
                        print("已完成本地维护。")
                        return 0
                    time.sleep(60)
                    continue
                advanced = reviewer is not None and run_once(
                    engine, config, reviewer, current_config=settings.goal_provider
                )
                if adapters and not (advanced and args.once):
                    advanced = (
                        run_service_once(
                            engine, config, adapters, current_config=settings.goal_provider
                        )
                        or advanced
                    )
            except SQLAlchemyError:
                logging.error("后台数据库暂时不可用。")
                if args.once:
                    return 1
                advanced = False
            if args.once:
                print("已处理一项，请在工作台核对状态。" if advanced else "没有可立即处理的任务。")
                return 0
            if not advanced:
                time.sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
