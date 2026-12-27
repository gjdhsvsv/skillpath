"""Consume the local difficulty queue. Run HTTP outside database transactions."""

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

type Reviewer = Callable[[ReviewInput, Callable[[], None]], Reviewed]


def _finish(db: Connection, jid: UUID, status: str, code: str | None = None) -> None:
    db.execute(
        text("""
        UPDATE review_jobs SET status=:status,error_code=:code,version=version+1,
            finished_at=clock_timestamp() WHERE id=:id
    """),
        {"id": jid, "status": status, "code": code},
    )


def _interrupted(db: Connection, row) -> None:
    # A process stopped after claiming. Once a send may have begun, never retry blindly.
    prior = db.execute(
        text("""
        SELECT id,state FROM ai_calls WHERE user_id=:uid AND purpose='difficulty_review'
            AND source_id=:source AND source_version=:v FOR UPDATE
    """),
        {"uid": row.user_id, "source": row.source_id, "v": row.source_version},
    ).one_or_none()
    uncertain = bool(prior and prior.state != "reserved")
    if prior:
        db.execute(
            text("""
            UPDATE ai_calls SET state=:state,error_code='WORKER_INTERRUPTED',
                finished_at=CASE WHEN state='reserved' THEN clock_timestamp() END WHERE id=:id
        """),
            {"id": prior.id, "state": "uncertain" if uncertain else "cancelled"},
        )
    _finish(db, row.id, "needs_review" if uncertain else "failed", "WORKER_INTERRUPTED")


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

    # An old process must wait for a restart instead of cancelling a queue it
    # can no longer serve, for example after the operator lowers the budget.
    if active() is None:
        return False

    with engine.begin() as db:
        row = db.execute(
            text("""
            SELECT * FROM review_jobs
            WHERE status='queued' OR (status='running' AND started_at < now()-interval '90 seconds')
            ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        ).one_or_none()
        if not row:
            return False
        if row.status == "running":
            _interrupted(db, row)
            return True
        jid = row.id
        try:
            _, draft, _ = verify(db, row, active())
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
            "template": "difficulty-1",
        }
        try:
            call = reserve(db, params, reservation(draft, config), config.monthly_tokens)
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
            if not db.scalar(
                text("""
                UPDATE ai_calls SET state='running',started_at=clock_timestamp()
                WHERE id=:call AND state='reserved' RETURNING id
            """),
                {"call": call},
            ):
                raise ProviderFailure("AI_NOT_SENT")
        sent = True

    reply = None
    candidate = None
    error = None
    try:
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
        if error:
            if not sent or error.code == "AI_NOT_SENT":
                state, status = "cancelled", "failed"
            elif error.code == "AI_INVALID_OUTPUT":
                state, status = "invalid", "failed"
            else:
                state, status = "uncertain", "needs_review"
        elif stale or candidate is None:
            state, status = "stale", "stale"
        else:
            state, status = "succeeded", "succeeded"
            db.execute(
                text("""
                UPDATE difficulties SET suggestion=:result WHERE user_id=:uid AND id=:source
            """),
                {**params, "result": Jsonb(candidate.model_dump(mode="json"))},
            )
        if stale:
            status = invalid_state(stale)
        code = stale.code if stale else error.code if error else None
        usage = reply or error
        db.execute(
            text("""
            UPDATE ai_calls SET state=:state,error_code=:code,input_tokens=:i,output_tokens=:o,
                response_model=:model,reasoning_tokens=:reasoning,reasoning_present=:thinking,
                finished_at=CASE WHEN CAST(:state AS text)<>'uncertain' THEN clock_timestamp() END
            WHERE id=:call
        """),
            {
                "call": call,
                "state": state,
                "code": code,
                "i": usage.input_tokens if usage else None,
                "o": usage.output_tokens if usage else None,
                "model": reply.response_model if reply else None,
                "reasoning": reply.reasoning_tokens if reply else None,
                "thinking": reply.reasoning_present if reply else None,
            },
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
    parser = argparse.ArgumentParser(description="SkillPath 困难分析 Worker")
    parser.add_argument("--once", action="store_true", help="至多处理一项并退出")
    args = parser.parse_args()
    settings = Settings.load()
    try:
        config = settings.goal_provider()
    except ValueError:
        print("本机服务配置无效，未启用困难分析。")
        return 1
    reviewer = configured_reviewer(settings, config)
    if reviewer is None:
        print("困难分析未开启或未就绪。未读取队列，学习记录和规则建议仍可用。")
        return 0
    engine = settings.engine()
    try:
        while True:
            try:
                advanced = run_once(engine, config, reviewer, current_config=settings.goal_provider)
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
