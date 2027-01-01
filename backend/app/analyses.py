"""Opt-in model operations. Never hold a database transaction across a provider call."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import Current, lock_current, require_identity
from app.config import MAX_CALL_TOKENS, GoalProvider, Settings
from app.drafts import Source, source_changed
from app.goal_candidate import GoalCandidate, GoalInput
from app.goal_provider import Parsed, ProviderFailure, parse_goal, reservation, validate_candidate
from app.http import Database, Problem, Result, active_goal_provider
from app.model_access import key_loader, private
from app.review_jobs import Job, ReviewRequest, submit_review
from app.service_maintenance import recover_goals
from app.service_policy import (
    CATEGORIES,
    FLAGS,
    Gate,
    availability,
    change_permissions,
    consent_tag,
    gate,
    permissions,
)
from app.service_templates import using_template
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
CALL_LIMIT = 5
type BeforePost = Callable[[], None]
type Parser = Callable[[GoalInput, BeforePost], Parsed]


def configured_parser(settings: Settings, config: GoalProvider | None) -> Parser | None:
    load_key = key_loader(settings, config, "SP_GOAL_AI")
    if not config or not load_key:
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
    purpose: Literal[
        "goal_parse",
        "difficulty_review",
        "journal_extract",
        "resource_mapping",
        "resource_recommendation",
        "profile_review",
    ]
    category: Literal[
        "goal_draft",
        "difficulty",
        "journal_text",
        "resource_outline",
        "selected_materials",
        "profile_statistics",
    ]
    allowed: bool


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ai_enabled: bool
    items: list[Permission] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def validate_items(self) -> Self:
        if len({p.purpose for p in self.items}) != len(self.items) or any(
            CATEGORIES[p.purpose] != p.category for p in self.items
        ):
            raise ValueError("授权与数据类别必须一一对应。")
        return self


class Consents(Preferences):
    extensions: list[Permission]
    availability: dict[str, bool]
    auth_rev: int
    available: bool
    review_available: bool
    provider_name: str = "同济大学人工智能服务平台"
    model: str | None


@router.get("/me/consents")
def get_consents(
    request: Request, response: Response, current: Current, db: Database
) -> Result[Consents]:
    config = active_goal_provider(request)
    row = db.execute(
        text("""
        SELECT ai_enabled,allow_goal_parse,auth_rev,goal_target,allow_difficulty_review,review_target
        FROM users WHERE id=:uid
    """),
        {"uid": current.user_id},
    ).one()
    available = availability(db, request, config)
    extra = permissions(db, current.user_id, config.scope if config else None)
    value = Consents(
        ai_enabled=row.ai_enabled,
        auth_rev=row.auth_rev,
        available=available["goal_parse"],
        review_available=available["difficulty_review"],
        availability=available,
        extensions=[
            Permission.model_validate(
                {
                    "purpose": purpose,
                    "category": CATEGORIES[purpose],
                    "allowed": extra.get(purpose, False),
                }
            )
            for purpose in FLAGS
        ],
        model=config.model if config else None,
        items=[
            Permission(
                purpose="goal_parse",
                category="goal_draft",
                allowed=bool(config and row.allow_goal_parse and row.goal_target == config.scope),
            ),
            Permission(
                purpose="difficulty_review",
                category="difficulty",
                allowed=bool(
                    config and row.allow_difficulty_review and row.review_target == config.scope
                ),
            ),
        ],
    )
    response.headers["ETag"] = consent_tag(current.session.account.id, value.auth_rev, config)
    return Result(data=value, trace_id=request.state.trace_id)


@router.put("/me/consents")
def put_consents(
    body: Preferences, request: Request, response: Response, current: Current, db: Database
) -> Result[Consents]:
    lock_current(db, request, current)
    config = active_goal_provider(request)
    requested = {p.purpose: p.allowed for p in body.items}
    if any(requested.values()) and not config:
        raise disabled()
    uid = current.user_id
    old = db.execute(
        text("""
        SELECT ai_enabled,allow_goal_parse,auth_rev,goal_target,allow_difficulty_review,review_target
        FROM users WHERE id=:uid FOR NO KEY UPDATE
    """),
        {"uid": uid},
    ).one()
    check_version(request, consent_tag(current.session.account.id, old.auth_rev, config))
    # A change in deployment never transfers the unused permission to the new model.
    target = config.scope if config else None
    goal = body.ai_enabled and requested.get(
        "goal_parse", old.allow_goal_parse and old.goal_target == target
    )
    review = body.ai_enabled and requested.get(
        "difficulty_review", old.allow_difficulty_review and old.review_target == target
    )
    goal_target = target if goal else None
    review_target = target if review else None
    master_changed = body.ai_enabled != old.ai_enabled
    goal_changed = master_changed or goal != old.allow_goal_parse or goal_target != old.goal_target
    review_changed = (
        master_changed
        or review != old.allow_difficulty_review
        or review_target != old.review_target
    )
    # The form shares an ETag. Keep other in-flight work valid on a single-purpose change.
    extra = permissions(db, uid, target)
    extra_changed = any(
        purpose in requested
        and extra.get(purpose, False) != (body.ai_enabled and requested[purpose])
        for purpose in FLAGS
    )
    if goal_changed or review_changed or extra_changed:
        db.execute(
            text("""
            UPDATE users SET ai_enabled=:on,allow_goal_parse=:goal,goal_target=:goal_target,
                allow_difficulty_review=:review,review_target=:review_target,auth_rev=auth_rev+1,
                goal_rev=CASE WHEN :goal_changed THEN auth_rev+1 ELSE goal_rev END,
                review_rev=CASE WHEN :review_changed THEN auth_rev+1 ELSE review_rev END
            WHERE id=:uid
        """),
            {
                "uid": uid,
                "on": body.ai_enabled,
                "goal": goal,
                "review": review,
                "goal_target": goal_target,
                "review_target": review_target,
                "goal_changed": goal_changed,
                "review_changed": review_changed,
            },
        )
    change_permissions(db, uid, target, old.auth_rev + 1, requested, body.ai_enabled)
    if goal_changed:
        db.execute(
            text(
                "UPDATE edit_drafts SET candidate=NULL WHERE user_id=:uid AND candidate IS NOT NULL"
            ),
            {"uid": uid},
        )
    if review_changed:
        db.execute(
            text(
                "UPDATE difficulties SET suggestion=NULL WHERE user_id=:uid AND suggestion IS NOT NULL"
            ),
            {"uid": uid},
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


class PendingAnalysis(BaseModel):
    analysis_id: UUID
    status: Literal["pending"]


@dataclass(frozen=True, repr=False)
class GoalRun:
    uid: int
    body: AnalysisRequest
    revision: int
    policy: Gate
    config: GoalProvider
    draft: GoalInput
    call: UUID
    reserved_at: datetime


def disabled() -> Problem:
    return Problem(503, "AI_DISABLED", "当前未启用外部解析，仍可在本机预览或手动填写。")


def check_scope(
    db: Connection,
    request: Request,
    source: AnalysisRequest,
    uid: int,
    revision: int | None = None,
    *,
    replay: bool = False,
) -> tuple[int, GoalInput, object, Gate, GoalProvider]:
    config = active_goal_provider(request)
    if not config or request.app.state.goal_parser is None:
        raise disabled()
    user = db.execute(
        text("""
        SELECT public_id,auth_rev,status,ai_enabled,allow_goal_parse,goal_rev,goal_target
          FROM users WHERE id=:uid FOR NO KEY UPDATE
    """),
        {"uid": uid},
    ).one()
    policy = gate(db, "goal_parse")
    if (
        user.status != "active"
        or not user.ai_enabled
        or not user.allow_goal_parse
        or user.goal_target != config.scope
        or (revision is not None and revision != user.goal_rev)
    ):
        raise Problem(403, "CONSENT_REQUIRED", "目标解析尚未授权或授权已更改，请核对授权。")
    # Only a new submission can send. An exact replay is bound to the original
    # If-Match by begin_write and to its purpose revision by the call ledger.
    if revision is None and not replay:
        check_version(request, consent_tag(user.public_id, user.auth_rev, config))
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
    if private(row.description):
        raise Problem(
            422, "PRIVATE_INPUT", "描述可能含个人信息、链接或凭据，未发送。请删减或改用本机预览。"
        )
    return (
        user.goal_rev,
        GoalInput(description=row.description, direction="python"),
        row.candidate,
        policy,
        config,
    )


def reserve(db: Connection, params: dict, amount: int, monthly_tokens: int) -> UUID:
    return _reserve(db, params, amount, monthly_tokens)[0]


def _reserve(
    db: Connection, params: dict, amount: int, monthly_tokens: int
) -> tuple[UUID, datetime]:
    # One local PostgreSQL lock covers the short check-and-reserve transaction.
    purpose = params.get("purpose", "goal_parse")
    policy = gate(db, purpose, params.get("epoch"))
    if amount > MAX_CALL_TOKENS:
        raise Problem(
            503, "AI_CALL_BUDGET_EXCEEDED", "超出单次额度，请缩短提交内容或使用本机功能。"
        )
    priced = policy.price_target == fingerprint(f"{params['base_url']}|{params['model']}")
    db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
    recover_goals(db)
    reserved_at = db.scalar(text("SELECT clock_timestamp()"))
    usage = db.execute(
        text("""
        SELECT count(*) FILTER (WHERE state IN ('reserved','running','uncertain')) AS active,
               coalesce(sum(coalesce(input_tokens::numeric+output_tokens,reserved_tokens)) FILTER (
                 WHERE state<>'cancelled' AND date_trunc('month',created_at,'Asia/Shanghai')=
                     date_trunc('month',CAST(:at AS timestamptz),'Asia/Shanghai')
               ),0) AS accounted
          FROM ai_calls
    """),
        {"at": reserved_at},
    ).one()
    if usage.active >= CALL_LIMIT:
        raise Problem(429, "AI_BUSY", "解析服务繁忙，可先在本机预览。")
    if usage.accounted + amount > min(monthly_tokens, policy.monthly_tokens):
        raise Problem(503, "AI_BUDGET_EXHAUSTED", "本月解析额度不足，可先在本机预览。")
    call = db.execute(
        text("""
        INSERT INTO ai_calls(user_id,source_id,source_version,auth_rev,reserved_tokens,base_url,model,template_version,purpose,
            input_price,output_price,service_epoch,created_at)
        VALUES(:uid,:source,:v,:rev,:amount,:base_url,:model,:template,:purpose,:ip,:op,:epoch,:at)
        ON CONFLICT (user_id,purpose,source_id,source_version) DO UPDATE
          SET state='reserved', auth_rev=excluded.auth_rev, reserved_tokens=excluded.reserved_tokens,
              base_url=excluded.base_url, model=excluded.model, template_version=excluded.template_version,
              created_at=excluded.created_at, started_at=NULL, finished_at=NULL, error_code=NULL,
              input_price=excluded.input_price,output_price=excluded.output_price,
              service_epoch=excluded.service_epoch,input_tokens=NULL,output_tokens=NULL,
              response_model=NULL,reasoning_present=NULL,reasoning_tokens=NULL,reconciled_at=NULL
          WHERE ai_calls.state='cancelled'
        RETURNING id
    """),
        {
            **params,
            "purpose": purpose,
            "template": policy.template,
            "epoch": policy.epoch,
            "amount": amount,
            "at": reserved_at,
            "ip": policy.input_price if priced else None,
            "op": policy.output_price if priced else None,
        },
    ).scalar_one_or_none()
    if call is None:
        raise Problem(409, "STATE_CONFLICT", "这次调用已登记，不会重复发送。")
    return call, reserved_at


def verify_again(db: Connection, request: Request, run: GoalRun) -> None:
    current = require_identity(request, db)
    if current.user_id != run.uid:
        raise source_changed()
    lock_current(db, request, current)
    _, draft, _, policy, config = check_scope(db, request, run.body, run.uid, run.revision)
    if draft != run.draft:
        raise source_changed()
    if policy.epoch != run.policy.epoch or config.scope != run.config.scope:
        raise disabled()


def _pending(request: Request, response: Response, call: UUID) -> Result[PendingAnalysis]:
    response.status_code = 202
    response.headers["Retry-After"] = "1"
    response.headers["Location"] = f"/api/v1/analyses/{call}"
    if request.method == "POST":
        response.headers["Preference-Applied"] = "respond-async"
    return Result[PendingAnalysis](
        data=PendingAnalysis(analysis_id=call, status="pending"), trace_id=request.state.trace_id
    )


def _outcome(request: Request, call, candidate: object) -> Result[Analysis]:
    if call.state == "succeeded" and candidate:
        try:
            checked = validate_candidate(candidate)
        except ProviderFailure:
            pass
        else:
            return Result[Analysis](
                data=Analysis(analysis_id=call.id, candidate=checked),
                trace_id=request.state.trace_id,
            )
    code = "AI_UNAVAILABLE"
    message = "本次未得到有效建议，已保留草稿。可改用本机预览。"
    if request.method == "GET":
        # Only expose known local codes. Do not include adapter exceptions or response text.
        messages = {
            "AI_NOT_SENT": "本次解析未发送，草稿已保留。",
            "AI_TIMEOUT": "等待解析结果超时，未重新发送。可改用本机预览。",
            "AI_INVALID_OUTPUT": "解析建议未通过校验，草稿已保留。",
            "AI_OUTPUT_LIMIT": "回复达到长度上限，未采用截断内容，也未重新发送。",
            "WORKER_INTERRUPTED": "后台解析中断，未重新发送。可改用本机预览。",
        }
        if call.error_code in messages:
            code = call.error_code
            message = messages[code]
        elif call.state == "stale":
            raise source_changed()
    raise Problem(503, code, message, details={"analysis_id": str(call.id)})


@router.get("/analyses/{analysis_id}", responses={202: {"model": Result[PendingAnalysis]}})
def poll_analysis(
    analysis_id: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Analysis] | Result[PendingAnalysis]:
    # A poll is a read of the original reservation. It must never reserve, dispatch or retry.
    lock_current(db, request, current)
    uid = current.user_id
    call = db.execute(
        text("""
        SELECT id,source_id,source_version,auth_rev,service_epoch,base_url,model,state,error_code
          FROM ai_calls WHERE id=:id AND user_id=:uid AND purpose='goal_parse'
    """),
        {"id": analysis_id, "uid": uid},
    ).one_or_none()
    if not call:
        raise Problem(404, "NOT_FOUND", "找不到这次目标解析。")
    body = AnalysisRequest(
        purpose="goal_parse",
        source_ref=Source(id=call.source_id),
        source_version=call.source_version,
    )
    _, _, candidate, policy, config = check_scope(db, request, body, uid, call.auth_rev)
    if (call.base_url, call.model, call.service_epoch) != (
        config.base_url,
        config.model,
        policy.epoch,
    ):
        raise disabled()
    if call.state in ("reserved", "running"):
        return _pending(request, response, call.id)
    return _outcome(request, call, candidate)


@router.post("/analyses", responses={202: {"model": Result[Job] | Result[PendingAnalysis]}})
def analyse(
    body: AnalysisRequest | ReviewRequest,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    prefer: Annotated[str | None, Header(alias="Prefer")] = None,
) -> Result[Analysis] | Result[Job] | Result[PendingAnalysis]:
    engine: Engine = request.app.state.engine
    with engine.begin() as db:
        current = require_identity(request, db)
        uid = current.user_id
        lock_current(db, request, current)
        if isinstance(body, ReviewRequest):
            return submit_review(db, request, response, uid, body)
        asynchronous = any(
            part.strip().lower() == "respond-async" for part in (prefer or "").split(",")
        )
        write = begin_write(request, response, db, uid, body)
        revision, draft, candidate, policy, config = check_scope(
            db, request, body, uid, replay=bool(write.replay)
        )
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
            SELECT id,auth_rev,state,service_epoch,base_url,model,error_code FROM ai_calls
             WHERE user_id=:uid AND purpose='goal_parse' AND source_id=:source AND source_version=:v
        """),
            params,
        ).one_or_none()
        if write.replay and (not prior or str(prior.id) != write.replay):
            raise source_changed()
        if prior and (write.replay or prior.state != "cancelled"):
            if (
                prior.auth_rev != revision
                or prior.service_epoch != policy.epoch
                or (prior.base_url, prior.model) != (config.base_url, config.model)
            ):
                raise source_changed()
            if prior.state in ("reserved", "running"):
                if asynchronous:
                    if not write.replay:
                        write.remember(str(prior.id))
                    return _pending(request, response, prior.id)
                raise Problem(
                    409, "REQUEST_IN_PROGRESS", "正在解析同一份草稿，请稍后核对。", retry_after=1
                )
            result = _outcome(request, prior, candidate)
            if not write.replay:
                write.remember(str(prior.id))
            return result
        # Same-authority retries reuse the row id. Bind callbacks to the
        # reservation time as well, so an old task cannot send for a new one.
        call, reserved_at = _reserve(
            db, params, reservation(draft, config, policy.template), config.monthly_tokens
        )
        write.remember(str(call))

    run = GoalRun(uid, body, revision, policy, config, draft, call, reserved_at)
    if asynchronous:
        background_tasks.add_task(_background_goal, request, run)
        return _pending(request, response, call)
    return _execute_goal(request, run)


def _background_goal(request: Request, run: GoalRun) -> None:
    try:
        _execute_goal(request, run, background=True)
    except Problem:
        # The client already has a 202. Only the fenced ledger outcome may be polled.
        return
    except Exception:
        # A database interruption is resolved by maintenance. Do not log provider data.
        logging.getLogger("skillpath").error("Goal analysis interrupted %s", request.state.trace_id)


def _execute_goal(request: Request, run: GoalRun, *, background: bool = False) -> Result[Analysis]:
    engine: Engine = request.app.state.engine
    call, reserved_at = run.call, run.reserved_at
    params = {
        "id": call,
        "reserved_at": reserved_at,
        "uid": run.uid,
        "source": run.body.source_ref.id,
        "v": run.body.source_version,
    }

    sent = False

    def before_post() -> None:
        nonlocal sent
        if sent:
            raise ProviderFailure("AI_UNAVAILABLE")
        # Check after TLS setup so withdrawing consent during connection prevents the POST.
        with engine.begin() as db:
            verify_again(db, request, run)
            if not db.scalar(
                text("""
                UPDATE ai_calls SET state='running',started_at=clock_timestamp()
                WHERE id=:id AND created_at=:reserved_at AND state='reserved' RETURNING id
                """),
                params,
            ):
                raise ProviderFailure("AI_NOT_SENT")
        sent = True

    parsed = None
    try:
        try:
            if background:
                with engine.begin() as db:
                    verify_again(db, request, run)
                    if not db.scalar(
                        text("""
                        SELECT 1 FROM ai_calls WHERE id=:id AND created_at=:reserved_at
                          AND user_id=:uid AND state='reserved' AND purpose='goal_parse'
                    """),
                        params,
                    ):
                        raise source_changed()
            provider: Parser = request.app.state.goal_parser
            with using_template(run.policy.template):
                parsed = provider(run.draft, before_post)
        except (ProviderFailure, Problem, SQLAlchemyError):
            raise
        except Exception:
            # Unknown transport failures may have been billed. Discard the original details.
            raise ProviderFailure("AI_UNAVAILABLE" if sent else "AI_NOT_SENT") from None
        if not sent:
            raise ProviderFailure("AI_NOT_SENT")
        result = validate_candidate(parsed.candidate)
    except (Problem, SQLAlchemyError):
        # The only database work inside provider() is before sending the request.
        # Use a fresh transaction if that last check failed transiently.
        with engine.begin() as db:
            db.execute(
                text("""
                UPDATE ai_calls SET state='cancelled',finished_at=clock_timestamp()
                WHERE id=:id AND created_at=:reserved_at AND state='reserved'
                """),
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
                    finished_at=CASE WHEN :ended THEN clock_timestamp() END
                WHERE id=:id AND created_at=:reserved_at AND state=:expected
            """),
                {
                    "id": call,
                    "reserved_at": reserved_at,
                    "expected": "running" if sent else "reserved",
                    "code": error.record_code,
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
            verify_again(db, request, run)
        except Problem as error:
            rejection = error
        settled = db.scalar(
            text("""
            UPDATE ai_calls SET state=:state, error_code=:code,input_tokens=:sent,output_tokens=:received,
                response_model=:response_model,reasoning_present=:thinking,reasoning_tokens=:reasoning,
                finished_at=clock_timestamp()
             WHERE id=:id AND created_at=:reserved_at AND state='running' RETURNING id
        """),
            {
                "id": call,
                "reserved_at": reserved_at,
                "state": "stale" if rejection else "succeeded",
                "code": rejection.code if rejection else None,
                "sent": parsed.input_tokens,
                "received": parsed.output_tokens,
                "response_model": parsed.response_model,
                "thinking": parsed.reasoning_present,
                "reasoning": parsed.reasoning_tokens,
            },
        )
        if not settled:
            raise source_changed()
        if not rejection:
            db.execute(
                text("""
                UPDATE edit_drafts SET candidate=:candidate
                 WHERE id=:source AND user_id=:uid AND version=:v
            """),
                {**params, "candidate": Jsonb(result.model_dump(mode="json"))},
            )
    if rejection:
        raise rejection
    return Result[Analysis](
        data=Analysis(analysis_id=call, candidate=result), trace_id=request.state.trace_id
    )
