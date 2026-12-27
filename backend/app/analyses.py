"""Opt-in goal parsing. Never keep a database transaction open across a provider call."""

import os
import re
from collections.abc import Callable
from typing import Literal
from unicodedata import normalize
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import Current, require_identity
from app.config import GoalProvider, Settings
from app.drafts import Source, source_changed
from app.goal_candidate import GoalCandidate, GoalInput
from app.goal_provider import Parsed, ProviderFailure, parse_goal, reservation, validate_candidate
from app.http import Database, Problem, Result, active_goal_provider
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
MONTH_LIMIT = 20_000_000
CALL_LIMIT = 5
type BeforePost = Callable[[], None]
type Parser = Callable[[GoalInput, BeforePost], Parsed]

# Only short practice descriptions may leave the machine. Never try to
# rewrite a potentially private sentence into a different learning goal.
_PRIVATE = re.compile(
    r"@|://|www\.|(?:\?|&)[\w-]+=|姓名|我叫|学号|身份证|账号|手机号码?|电话|微信|密码|密钥|口令|"
    r"(?:\d[\s().-]*){7,}|(?:token|secret|password|api[_ -]?key|bearer)\b|\bsk-[\w-]+",
    re.IGNORECASE,
)


def configured_parser(settings: Settings, config: GoalProvider | None) -> Parser | None:
    # A deployment opt-in is separate from the learner's own permission.
    if settings.environment != "demo" or os.getenv("SP_GOAL_AI") != "1" or not config:
        return None
    filename = "tongji_api_key"
    key_file = settings.directory / filename

    def load_key() -> str:
        try:
            if (
                os.getenv("SP_GOAL_AI") != "1"
                or settings.goal_provider() != config
                or key_file.is_symlink()
                or key_file.stat().st_size > 4096
            ):
                raise ProviderFailure("AI_NOT_SENT")
            return settings.secret(filename)
        except (OSError, ValueError):
            raise ProviderFailure("AI_NOT_SENT") from None

    try:
        load_key()
    except ProviderFailure:
        return None

    def invoke(draft: GoalInput, before_post: BeforePost) -> Parsed:
        secret = load_key()

        def recheck() -> None:
            if load_key() != secret:
                raise ProviderFailure("AI_NOT_SENT")
            before_post()

        return parse_goal(draft, secret, config, before_post=recheck)

    return invoke


class Permission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose: Literal["goal_parse"]
    category: Literal["goal_draft"]
    allowed: bool


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ai_enabled: bool
    items: list[Permission] = Field(min_length=1, max_length=1)


class Consents(Preferences):
    auth_rev: int
    available: bool
    provider_name: str = "同济大学人工智能服务平台"
    model: str | None


def consent_tag(account: UUID, revision: int, config: GoalProvider | None) -> str:
    return f'"{account}.{revision}.{fingerprint(config.scope if config else None)[:16]}"'


def preferences(db: Connection, uid: int, available: bool, config: GoalProvider | None) -> Consents:
    row = db.execute(
        text("SELECT ai_enabled,allow_goal_parse,auth_rev,goal_target FROM users WHERE id=:uid"),
        {"uid": uid},
    ).one()
    return Consents(
        ai_enabled=row.ai_enabled,
        auth_rev=row.auth_rev,
        available=available,
        model=config.model if config else None,
        items=[
            Permission(
                purpose="goal_parse",
                category="goal_draft",
                allowed=bool(config and row.allow_goal_parse and row.goal_target == config.scope),
            )
        ],
    )


@router.get("/me/consents")
def get_consents(
    request: Request, response: Response, current: Current, db: Database
) -> Result[Consents]:
    config = active_goal_provider(request)
    available = config is not None and request.app.state.goal_parser is not None
    value = preferences(db, current.user_id, available, config)
    response.headers["ETag"] = consent_tag(current.session.account.id, value.auth_rev, config)
    return Result(data=value, trace_id=request.state.trace_id)


@router.put("/me/consents")
def put_consents(
    body: Preferences, request: Request, response: Response, current: Current, db: Database
) -> Result[Consents]:
    config = active_goal_provider(request)
    allowed = body.items[0].allowed
    if allowed and not config:
        raise disabled()
    params = {
        "uid": current.user_id,
        "on": body.ai_enabled,
        "allowed": allowed,
        "target": config.scope if config and allowed else None,
    }
    rev = db.execute(
        text("SELECT auth_rev FROM users WHERE id=:uid FOR UPDATE"), params
    ).scalar_one()
    check_version(request, consent_tag(current.session.account.id, rev, config))
    updated = db.scalar(
        text("""
        UPDATE users SET ai_enabled=:on, allow_goal_parse=:allowed, goal_target=:target,auth_rev=auth_rev+1
         WHERE id=:uid AND (ai_enabled<>:on OR allow_goal_parse<>:allowed
                           OR goal_target IS DISTINCT FROM :target) RETURNING auth_rev
    """),
        params,
    )
    if updated:
        db.execute(
            text(
                "UPDATE edit_drafts SET candidate=NULL WHERE user_id=:uid AND candidate IS NOT NULL"
            ),
            params,
        )
    return get_consents(request, response, current, db)


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["goal_parse"]
    source_ref: Source
    source_version: PositiveInt


class Analysis(BaseModel):
    analysis_id: UUID
    candidate: GoalCandidate


def disabled() -> Problem:
    return Problem(503, "AI_DISABLED", "当前未启用外部解析，仍可在本机预览或手动填写。")


def check_scope(
    db: Connection, request: Request, source: AnalysisRequest, uid: int, revision: int | None = None
):
    config = active_goal_provider(request)
    if not config or request.app.state.goal_parser is None:
        raise disabled()
    user = db.execute(
        text("""
        SELECT ai_enabled, allow_goal_parse, auth_rev, goal_target FROM users WHERE id=:uid FOR UPDATE
    """),
        {"uid": uid},
    ).one()
    if (
        not user.ai_enabled
        or not user.allow_goal_parse
        or user.goal_target != config.scope
        or (revision is not None and revision != user.auth_rev)
    ):
        raise Problem(403, "CONSENT_REQUIRED", "目标解析尚未授权或授权已更改，请核对授权。")
    row = db.execute(
        text("""
        SELECT content->>'description' AS description,candidate FROM edit_drafts
         WHERE user_id=:uid AND kind='goal' AND id=:id AND version=:v FOR UPDATE
    """),
        {"uid": uid, "id": source.source_ref.id, "v": source.source_version},
    ).one_or_none()
    if not row:
        raise source_changed()
    if not row.description.strip():
        raise Problem(422, "VALIDATION_FAILED", "请先写下想学什么。")
    if _PRIVATE.search(normalize("NFKC", row.description)):
        raise Problem(
            422, "PRIVATE_INPUT", "描述可能含个人信息、链接或凭据，未发送。请删减或改用本机预览。"
        )
    return user.auth_rev, GoalInput(description=row.description, direction="python"), row.candidate


def reserve(db: Connection, params: dict, amount: int) -> UUID:
    # One local PostgreSQL lock covers the short check-and-reserve transaction.
    db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
    usage = db.execute(
        text("""
        SELECT count(*) FILTER (WHERE state IN ('reserved','running','uncertain')) AS active,
               coalesce(sum(coalesce(input_tokens+output_tokens,reserved_tokens)) FILTER (
                 WHERE state<>'cancelled' AND created_at>=date_trunc('month',now(),'Asia/Shanghai')
               ),0) AS accounted
          FROM ai_calls
    """)
    ).one()
    if usage.active >= CALL_LIMIT:
        raise Problem(429, "AI_BUSY", "解析服务繁忙，可先在本机预览。")
    if usage.accounted + amount > MONTH_LIMIT:
        raise Problem(503, "AI_BUDGET_EXHAUSTED", "本月解析额度不足，可先在本机预览。")
    return db.execute(
        text("""
        INSERT INTO ai_calls(user_id,source_id,source_version,auth_rev,reserved_tokens,base_url,model,template_version)
        VALUES(:uid,:source,:v,:rev,:amount,:base_url,:model,'goal-2')
        ON CONFLICT (user_id,purpose,source_id,source_version) DO UPDATE
          SET state='reserved', auth_rev=excluded.auth_rev, reserved_tokens=excluded.reserved_tokens,
              base_url=excluded.base_url, model=excluded.model, template_version=excluded.template_version,
              created_at=clock_timestamp(), started_at=NULL, finished_at=NULL, error_code=NULL
          WHERE ai_calls.state='cancelled'
        RETURNING id
    """),
        {**params, "amount": amount},
    ).scalar_one()


def verify_again(
    db: Connection, request: Request, body: AnalysisRequest, uid: int, revision: int
) -> GoalInput:
    if require_identity(request, db).user_id != uid:
        raise source_changed()
    return check_scope(db, request, body, uid, revision)[1]


@router.post("/analyses")
def analyse(body: AnalysisRequest, request: Request, response: Response) -> Result[Analysis]:
    engine: Engine = request.app.state.engine
    trace = request.state.trace_id
    with engine.begin() as db:
        uid = require_identity(request, db).user_id
        write = begin_write(request, response, db, uid, body)
        revision, draft, candidate = check_scope(db, request, body, uid)
        config: GoalProvider = request.app.state.goal_provider
        params = {
            "uid": uid,
            "source": body.source_ref.id,
            "v": body.source_version,
            "rev": revision,
            "base_url": config.base_url,
            "model": config.model,
        }
        prior = db.execute(
            text("""
            SELECT id,auth_rev,state FROM ai_calls
             WHERE user_id=:uid AND purpose='goal_parse' AND source_id=:source AND source_version=:v
        """),
            params,
        ).one_or_none()
        if prior and (write.replay or prior.state != "cancelled"):
            if prior.auth_rev != revision:
                raise source_changed()
            if prior.state in ("reserved", "running"):
                raise Problem(
                    409, "REQUEST_IN_PROGRESS", "正在解析同一份草稿，请稍后核对。", retry_after=1
                )
            if prior.state != "succeeded" or not candidate:
                raise Problem(
                    503,
                    "AI_UNAVAILABLE",
                    "本次未得到有效建议，已保留草稿。可改用本机预览。",
                    details={"analysis_id": str(prior.id)},
                )
            if not write.replay:
                write.remember(str(prior.id))
            return Result(data=Analysis(analysis_id=prior.id, candidate=candidate), trace_id=trace)
        call = reserve(db, params, reservation(draft, config))
        write.remember(str(call))

    params["id"] = call
    provider: Parser = request.app.state.goal_parser

    def before_post() -> None:
        # Check after TLS setup so withdrawing consent during connection prevents the POST.
        with engine.begin() as db:
            verify_again(db, request, body, uid, revision)
            db.execute(
                text(
                    "UPDATE ai_calls SET state='running',started_at=clock_timestamp() WHERE id=:id"
                ),
                params,
            )

    parsed = None
    try:
        parsed = provider(draft, before_post)
        result = validate_candidate(parsed.candidate)
    except (Problem, SQLAlchemyError):
        # The only database work inside provider() is before sending the request.
        # Use a fresh transaction if that last check failed transiently.
        with engine.begin() as db:
            db.execute(
                text(
                    "UPDATE ai_calls SET state='cancelled',finished_at=clock_timestamp() WHERE id=:id"
                ),
                params,
            )
        raise
    except ProviderFailure as error:
        # A timeout does not establish that the remote call stopped or cost nothing.
        state = {"AI_INVALID_OUTPUT": "invalid", "AI_NOT_SENT": "cancelled"}.get(
            error.code, "uncertain"
        )
        with engine.begin() as db:
            db.execute(
                text("""
                UPDATE ai_calls SET state=:state,error_code=:code,input_tokens=:sent,output_tokens=:received,
                    finished_at=CASE WHEN :ended THEN clock_timestamp() END WHERE id=:id
            """),
                {
                    "id": call,
                    "code": error.code,
                    "ended": state != "uncertain",
                    "state": state,
                    "sent": parsed.input_tokens if parsed else error.input_tokens,
                    "received": parsed.output_tokens if parsed else error.output_tokens,
                },
            )
        raise Problem(
            503,
            error.code,
            "未获得可靠的解析建议，草稿仍在。请使用本机预览或手填。",
            details={"analysis_id": str(call)},
        ) from None

    rejection = None
    with engine.begin() as db:
        try:
            verify_again(db, request, body, uid, revision)
        except Problem as error:
            rejection = error
        else:
            db.execute(
                text("""
                UPDATE edit_drafts SET candidate=:candidate
                 WHERE id=:source AND user_id=:uid AND version=:v
            """),
                {**params, "candidate": Jsonb(result.model_dump(mode="json"))},
            )
        db.execute(
            text("""
            UPDATE ai_calls SET state=:state, input_tokens=:sent,output_tokens=:received,
                response_model=:response_model,reasoning_present=:thinking,reasoning_tokens=:reasoning,
                finished_at=clock_timestamp() WHERE id=:id
        """),
            {
                "id": call,
                "state": "stale" if rejection else "succeeded",
                "sent": parsed.input_tokens,
                "received": parsed.output_tokens,
                "response_model": parsed.response_model,
                "thinking": parsed.reasoning_present,
                "reasoning": parsed.reasoning_tokens,
            },
        )
    if rejection:
        raise rejection
    return Result(data=Analysis(analysis_id=call, candidate=result), trace_id=trace)
