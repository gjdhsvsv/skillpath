"""Explicit, single-use suggestions. Only call metadata survives the request."""

import re
from typing import Literal
from unicodedata import normalize
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import Connection, Engine, text

from app import goal_provider, review_provider
from app.analyses import Parser, reserve
from app.auth import Identity, lock_current, require_identity
from app.config import GoalProvider
from app.goal_candidate import GoalInput
from app.goal_provider import Parsed, ProviderFailure
from app.http import Problem, Result, active_goal_provider
from app.review_provider import Reviewed, ReviewInput
from app.s1 import require_write
from app.service_candidates import unsafe
from app.service_policy import Gate, consent_tag, deployed, gate
from app.service_templates import using_template
from app.service_worker import settle, start_call
from app.worker import configured_reviewer
from app.writes import begin_write, check_version

router = APIRouter()
type Purpose = Literal["goal_parse", "difficulty_review"]


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    confirmed: StrictBool
    text: str = Field(min_length=1, max_length=600)


class Goal(Submission):
    purpose: Literal["goal_parse"]


class Help(Submission):
    purpose: Literal["difficulty_review"]
    topic: Literal["Python 合并 Excel 月报", "自主学习练习"]


def changed() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "本次建议已失效，请使用本地内容或重新确认。")


def authorize(
    db: Connection, request: Request, current: Identity, purpose: Purpose
) -> tuple[GoalProvider, Gate, int]:
    uid = current.user_id
    lock_current(db, request, current)
    if current.session.account.role != "learner":
        raise Problem(403, "FORBIDDEN", "仅供学习者本人使用。")
    require_write(db, uid, "s6_extension")
    config = active_goal_provider(request)
    if not config or not deployed(request, config, purpose):
        raise Problem(503, "AI_DISABLED", "此用途未启用，仍可使用本地内容。")
    policy = gate(db, purpose)
    u = db.execute(
        text("""
        SELECT public_id,auth_rev,ai_enabled,allow_goal_parse,goal_target,goal_rev,
            allow_difficulty_review,review_target,review_rev FROM users WHERE id=:uid
    """),
        {"uid": uid},
    ).one()
    allowed, target, rev = (
        (u.allow_goal_parse, u.goal_target, u.goal_rev)
        if purpose == "goal_parse"
        else (u.allow_difficulty_review, u.review_target, u.review_rev)
    )
    if not u.ai_enabled or not allowed or target != config.scope:
        raise Problem(403, "CONSENT_REQUIRED", "本用途尚未授权或权限已变更。请在本地继续。")
    check_version(request, consent_tag(u.public_id, u.auth_rev, config))
    return config, policy, rev


def sensitive(value: str) -> bool:
    # One explicitly reviewed sentence only. A path, worksheet paste or command
    # is not required for either suggestion. Never resolve or read file names.
    normalized = normalize("NFKC", value)
    return bool(
        unsafe(value)
        or not value.isprintable()
        or re.search(
            r"(?i)[a-z]:[\\/]|\\|(?:^|\s)/(?!/)|/[^\s/]+/|\.(?:xlsx?|xlsm|csv)(?![a-z])"
            r"|(?:^|[,|;])\s*[-+]?\d+(?:\.\d+)?\s*[,|;]|[,|;]\s*[-+]?\d+(?:\.\d+)?\s*$",
            normalized,
        )
    )


@router.post("/advice")
def advice(body: Goal | Help, request: Request, response: Response) -> Result[dict]:
    engine: Engine = request.app.state.engine
    purpose = body.purpose
    with engine.begin() as db:
        current = require_identity(request, db)
        uid = current.user_id
        config, policy, revision = authorize(db, request, current, purpose)
        if not body.confirmed:
            raise Problem(422, "CONFIRM_REQUIRED", "未确认发送内容，请在本地继续。")
        if sensitive(body.text):
            raise Problem(
                422,
                "PRIVATE_INPUT",
                "请用一句话概括，不要填写表格内容、文件名、路径、隐私信息或凭据。",
            )
        op = begin_write(request, response, db, uid, body)
        if op.replay:
            raise Problem(
                409,
                "ADVICE_ALREADY_REQUESTED",
                "这次请求已登记，不会再次发送。请在授权与活动中核对。",
            )
        if isinstance(body, Goal):
            draft = GoalInput(description=body.text)
            amount = goal_provider.reservation(draft, config, policy.template)
        else:
            question = ReviewInput(description=body.text, topic=body.topic)
            amount = review_provider.reservation(question, config, policy.template)
        # Real goal drafts and difficulty jobs always have positive versions.
        # A random unlinked source at version zero contains no personal object ID.
        call = reserve(
            db,
            {
                "uid": uid,
                "source": uuid4(),
                "v": 0,
                "rev": revision,
                "base_url": config.base_url,
                "model": config.model,
                "purpose": purpose,
                "epoch": policy.epoch,
            },
            amount,
            config.monthly_tokens,
        )
        op.remember(str(call))

    sent = False

    def recheck(db: Connection):
        if authorize(db, request, current, purpose) != (config, policy, revision):
            raise changed()

    def before_post():
        nonlocal sent
        if sent:
            raise ProviderFailure("AI_UNAVAILABLE")
        with engine.begin() as db:
            recheck(db)
            start_call(db, call)
        sent = True

    reply: Parsed | Reviewed | None = None
    error: ProviderFailure | None = None
    stale: Problem | None = None
    candidate = None
    try:
        with using_template(policy.template):
            if isinstance(body, Goal):
                parser: Parser = request.app.state.goal_parser
                reply = parser(GoalInput(description=body.text), before_post)
                parsed = goal_provider.validate_candidate(reply.candidate)
                if any(
                    sensitive(s)
                    for s in [
                        parsed.title,
                        *parsed.missing,
                        *([parsed.criteria] if parsed.criteria else []),
                    ]
                ):
                    raise ProviderFailure("AI_INVALID_OUTPUT")
                candidate = parsed.model_dump()
            else:
                reviewer = configured_reviewer(request.app.state.settings, config)
                if reviewer is None:
                    raise ProviderFailure("AI_NOT_SENT")
                reply = reviewer(ReviewInput(description=body.text, topic=body.topic), before_post)
                candidate = review_provider.validate_review(reply.candidate).model_dump()
                if any(sensitive(s) for s in candidate.values()):
                    raise ProviderFailure("AI_INVALID_OUTPUT")
        if not sent:
            raise ProviderFailure("AI_NOT_SENT")
    except ProviderFailure as exc:
        error = exc
    except Problem as exc:
        stale = exc
        if not sent:
            error = ProviderFailure("AI_NOT_SENT")
    except Exception:
        error = ProviderFailure("AI_UNAVAILABLE" if sent else "AI_NOT_SENT")
    # Re-check after transport too. A revoked in-flight reply must not reach the UI.
    with engine.begin() as db:
        if not stale and not error:
            try:
                recheck(db)
            except Problem as exc:
                stale = exc
        settle(db, call, sent, reply, error, stale)
    if stale:
        raise stale
    if error:
        reason = {
            "AI_TIMEOUT": "等待超时，未自动重试。",
            "AI_INVALID_OUTPUT": "建议未通过格式与内容检查，已丢弃。",
            "AI_NOT_SENT": "本次内容未发送。",
        }.get(error.code, "暂时没有可用建议。")
        raise Problem(
            503, error.code, reason + "仍可在本地继续。", details={"analysis_id": str(call)}
        )
    return Result(
        data={"analysis_id": call, "purpose": purpose, "candidate": candidate},
        trace_id=request.state.trace_id,
    )


@router.post("/advice/{call_id}/check")
def check_advice(call_id: UUID, request: Request) -> Result[dict]:
    """Recheck immediately before a local apply. No candidate or input is stored."""
    engine: Engine = request.app.state.engine
    with engine.begin() as db:
        current = require_identity(request, db)
        row = db.execute(
            text("""
            SELECT purpose,auth_rev,service_epoch,base_url,model FROM ai_calls
            WHERE user_id=:uid AND id=:id AND state='succeeded' AND source_version=0
              AND purpose IN ('goal_parse','difficulty_review')
        """),
            {"uid": current.user_id, "id": call_id},
        ).one_or_none()
        if not row:
            raise Problem(404, "NOT_FOUND", "找不到本次建议。")
        config, policy, revision = authorize(db, request, current, row.purpose)
        if (row.auth_rev, row.service_epoch, row.base_url, row.model) != (
            revision,
            policy.epoch,
            config.base_url,
            config.model,
        ):
            raise changed()
    return Result(data={"purpose": row.purpose}, trace_id=request.state.trace_id)
