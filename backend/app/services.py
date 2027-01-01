"""Administration of the single deployment. Credentials and destinations stay local."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator
from sqlalchemy import Connection, text

from app import service_jobs, service_usage
from app.auth import Admin, Identity, lock_current, verify_password
from app.config import MAX_MONTH_TOKENS
from app.http import Database, Problem, Result, active_goal_provider
from app.model_access import credential_mark
from app.service_policy import CATEGORIES, deployed
from app.service_templates import TEMPLATES
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
router.include_router(service_jobs.router)
router.include_router(service_usage.router)


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,UPDATE(enabled,version,monthly_tokens,input_price,output_price,price_target,rotation_pending,rotation_mark)
            ON service_settings TO skillpath_app;
        GRANT SELECT,UPDATE(enabled,epoch,template_version) ON service_purposes TO skillpath_app;
        GRANT SELECT,INSERT(user_id,purpose,target,revision),UPDATE(target,revision)
            ON service_permissions TO skillpath_app;
        GRANT SELECT,INSERT(user_id,purpose,source_tag,source_text,item_codes,context_tag,public_review,
                            target,auth_rev,service_epoch),
              UPDATE(source_text,context_tag,target,auth_rev,service_epoch,version,status,error_code,
                     candidate,decision,created_at,expires_at,started_at,finished_at)
            ON service_drafts TO skillpath_app;
        GRANT SELECT,INSERT(actor_id,action,detail) ON service_events TO skillpath_app;
        GRANT UPDATE(input_price,output_price,reconciled_at,service_epoch) ON ai_calls TO skillpath_app;
    """)
    )


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    current_password: SecretStr = Field(min_length=1, max_length=256, exclude=True, repr=False)


Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6, allow_inf_nan=False)]


class SettingsInput(Command):
    enabled: StrictBool
    switches: dict[str, StrictBool]
    monthly_tokens: int = Field(strict=True, ge=0, le=MAX_MONTH_TOKENS)
    input_price: Price | None
    output_price: Price | None

    @model_validator(mode="after")
    def complete(self) -> Self:
        if set(self.switches) != CATEGORIES.keys() or (self.input_price is None) != (
            self.output_price is None
        ):
            raise ValueError("请核对全部用途和计价。")
        return self


class Rotation(Command):
    step: Literal["start", "finish"]


class Activation(Command):
    expected_active_id: str = Field(min_length=1, max_length=60)
    reason: Literal["comparison", "rollback", "improvement"]


class Settlement(Command):
    confirmed_ended: StrictBool
    input_tokens: int = Field(strict=True, ge=0, le=2**53 - 1)
    output_tokens: int = Field(strict=True, ge=0, le=2**53 - 1)


class ServiceSettings(BaseModel):
    version: int
    enabled: bool
    switches: dict[str, bool]
    deployed: dict[str, bool]
    monthly_tokens: int
    effective_limit: int
    input_price: Decimal | None
    output_price: Decimal | None
    model: str | None
    provider_name: str = "同济大学人工智能服务平台"
    credential_present: bool
    rotation_pending: bool
    rotation_changed: bool


class Template(BaseModel):
    id: str
    purpose: str
    active: bool
    body: str


class Event(BaseModel):
    id: UUID
    actor: UUID | None
    action: str
    created_at: datetime
    detail: dict


def _audit(db: Connection, request: Request, actor: int, action: str, detail: dict) -> None:
    db.execute(
        text("""
        INSERT INTO service_events(actor_id,action,detail) VALUES(:actor,:action,:detail)
    """),
        {
            "actor": actor,
            "action": action,
            "detail": Jsonb({"trace_id": request.state.trace_id, **detail}),
        },
    )


def _authorize(db: Connection, request: Request, current: Identity, body: Command) -> None:
    request.app.state.login_limit.check("service-admin")
    lock_current(db, request, current)
    verify_password(db, current.user_id, body.current_password)


def _tag(request: Request, current: Identity, version: int) -> str:
    config = active_goal_provider(request)
    target = fingerprint([config.scope, config.monthly_tokens] if config else None)
    return f'"services-{current.session.account.id}-{version}-{target[:16]}"'


def _lock_settings(db: Connection, request: Request, current: Identity):
    row = db.execute(text("SELECT * FROM service_settings FOR UPDATE")).one()
    check_version(request, _tag(request, current, row.version))
    return row


@router.get("/admin/ai-settings")
def settings(
    request: Request, response: Response, current: Admin, db: Database
) -> Result[ServiceSettings]:
    config = active_goal_provider(request)
    row = db.execute(text("SELECT * FROM service_settings FOR SHARE")).one()
    switches = dict(db.execute(text("SELECT purpose,enabled FROM service_purposes")).tuples().all())
    mark = credential_mark(request.app.state.settings)
    priced = config and row.price_target == fingerprint(config.scope)
    response.headers["ETag"] = _tag(request, current, row.version)
    value = ServiceSettings(
        version=row.version,
        enabled=row.enabled,
        switches=switches,
        deployed={p: deployed(request, config, p) for p in CATEGORIES},
        monthly_tokens=row.monthly_tokens,
        effective_limit=min(row.monthly_tokens, config.monthly_tokens) if config else 0,
        input_price=row.input_price if priced else None,
        output_price=row.output_price if priced else None,
        model=config.model if config else None,
        credential_present=bool(mark),
        rotation_pending=row.rotation_pending,
        rotation_changed=bool(row.rotation_pending and mark and mark != row.rotation_mark),
    )
    return Result(data=value, trace_id=request.state.trace_id)


@router.put("/admin/ai-settings")
def configure(
    body: SettingsInput, request: Request, response: Response, current: Admin, db: Database
) -> Result[ServiceSettings]:
    _authorize(db, request, current, body)
    write = (
        begin_write(request, response, db, current.user_id, body)
        if "idempotency-key" in request.headers
        else None
    )
    if write and write.replay:
        return settings(request, response, current, db)
    previous = _lock_settings(db, request, current)
    config = active_goal_provider(request)
    if body.input_price is not None and not config:
        raise Problem(409, "STATE_CONFLICT", "请先核对本机模型配置，再登记单价。")
    price_target = fingerprint(config.scope) if config and body.input_price is not None else None
    if previous.rotation_pending and body.enabled:
        raise Problem(409, "STATE_CONFLICT", "请先完成本机密钥交接。")
    db.execute(
        text("""
        UPDATE service_settings SET enabled=:enabled,monthly_tokens=:monthly_tokens,
            input_price=:input_price,output_price=:output_price,price_target=:price_target,version=version+1
    """),
        {**body.model_dump(), "price_target": price_target},
    )
    db.execute(
        text("""
        UPDATE service_purposes SET enabled=:value,
            epoch=epoch+CASE WHEN :reset OR enabled<>:value THEN 1 ELSE 0 END
         WHERE purpose=:purpose
    """),
        [
            {"value": body.switches[p], "reset": previous.enabled != body.enabled, "purpose": p}
            for p in CATEGORIES
        ],
    )
    _audit(
        db,
        request,
        current.user_id,
        "settings",
        {
            "version": previous.version + 1,
            "model": config.model if config else None,
            **body.model_dump(mode="json"),
        },
    )
    if write:
        write.remember(str(previous.version + 1))
    return settings(request, response, current, db)


@router.post("/admin/ai-settings/rotation")
def rotate(
    body: Rotation, request: Request, response: Response, current: Admin, db: Database
) -> Result[ServiceSettings]:
    _authorize(db, request, current, body)
    write = begin_write(request, response, db, current.user_id, body)
    if not write.replay:
        row = _lock_settings(db, request, current)
        starting = body.step == "start"
        mark = credential_mark(request.app.state.settings)
        if starting == row.rotation_pending:
            raise Problem(409, "STATE_CONFLICT", "交接状态已变化，请刷新。")
        if request.app.state.settings.environment != "demo" or not mark:
            raise Problem(409, "STATE_CONFLICT", "本机未配置可轮换的受保护凭据。")
        if not starting and (mark == row.rotation_mark or not active_goal_provider(request)):
            raise Problem(409, "STATE_CONFLICT", "尚未检测到本地文件替换，或部署配置需要重新加载。")
        db.execute(
            text("""
            UPDATE service_settings SET rotation_pending=:pending,rotation_mark=:mark,
                   enabled=false,version=version+1
        """),
            {"pending": starting, "mark": mark if starting else None},
        )
        db.execute(text("UPDATE service_purposes SET epoch=epoch+1"))
        _audit(db, request, current.user_id, "rotation_" + body.step, {"version": row.version + 1})
        write.remember(str(row.version + 1))
    return settings(request, response, current, db)


@router.get("/admin/prompt-versions")
def templates(
    request: Request, response: Response, current: Admin, db: Database
) -> Result[list[Template]]:
    version = db.execute(text("SELECT version FROM service_settings FOR SHARE")).scalar_one()
    response.headers["ETag"] = _tag(request, current, version)
    active = dict(
        db.execute(text("SELECT purpose,template_version FROM service_purposes")).tuples().all()
    )
    return Result(
        data=[
            Template(id=key, purpose=p, active=active[p] == key, body=value)
            for p, versions in TEMPLATES.items()
            for key, value in versions.items()
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/admin/prompt-versions/{template_id}/activations")
def activate(
    template_id: str,
    body: Activation,
    request: Request,
    response: Response,
    current: Admin,
    db: Database,
) -> Result[list[Template]]:
    _authorize(db, request, current, body)
    purpose = next((p for p, versions in TEMPLATES.items() if template_id in versions), None)
    if not purpose:
        raise Problem(404, "NOT_FOUND", "没有此模板。")
    write = begin_write(request, response, db, current.user_id, body)
    if not write.replay:
        row = _lock_settings(db, request, current)
        if template_id == body.expected_active_id or not db.scalar(
            text("""
            UPDATE service_purposes SET template_version=:new
             WHERE purpose=:purpose AND template_version=:old RETURNING purpose
        """),
            {"purpose": purpose, "new": template_id, "old": body.expected_active_id},
        ):
            raise Problem(409, "STATE_CONFLICT", "模板已变化或已启用，请核对当前版本。")
        db.execute(text("UPDATE service_settings SET version=version+1"))
        _audit(
            db,
            request,
            current.user_id,
            "activation",
            {
                "purpose": purpose,
                "from": body.expected_active_id,
                "to": template_id,
                "reason": body.reason,
                "version": row.version + 1,
            },
        )
        write.remember(template_id)
    return templates(request, response, current, db)


@router.post("/admin/ai-calls/{cid}/settlements")
def reconcile(
    cid: UUID, body: Settlement, request: Request, response: Response, current: Admin, db: Database
) -> Result[UUID]:
    _authorize(db, request, current, body)
    if not body.confirmed_ended:
        raise Problem(422, "VALIDATION_FAILED", "请先通过平台核实调用已结束及实际用量。")
    write = begin_write(request, response, db, current.user_id, body)
    if not write.replay:
        db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
        if not db.scalar(
            text("""
            UPDATE ai_calls SET input_tokens=:i,output_tokens=:o,reconciled_at=clock_timestamp(),
                finished_at=coalesce(finished_at,clock_timestamp()),
                state=CASE WHEN state='uncertain' THEN 'stale' ELSE state END
             WHERE id=:id AND reconciled_at IS NULL
               AND (state='uncertain' OR (state IN ('succeeded','stale','invalid')
                     AND (input_tokens IS NULL OR output_tokens IS NULL)))
               AND (input_tokens IS NULL OR input_tokens=:i) AND (output_tokens IS NULL OR output_tokens=:o)
            RETURNING id
        """),
            {"id": cid, "i": body.input_tokens, "o": body.output_tokens},
        ):
            raise Problem(409, "STATE_CONFLICT", "此调用已核对、仍在执行或用量不一致。")
        _audit(
            db,
            request,
            current.user_id,
            "settlement",
            {
                "call_id": str(cid),
                "input_tokens": body.input_tokens,
                "output_tokens": body.output_tokens,
            },
        )
        write.remember(str(cid))
    return Result(data=cid, trace_id=request.state.trace_id)


@router.get("/admin/ai-audit")
def audit(request: Request, current: Admin, db: Database) -> Result[list[Event]]:
    rows = db.execute(
        text("""
        SELECT e.id,u.public_id AS actor,e.action,e.created_at,e.detail
          FROM service_events e LEFT JOIN users u ON u.id=e.actor_id
         WHERE e.created_at>statement_timestamp()-interval '4320 hours'
         ORDER BY e.created_at DESC,e.id DESC LIMIT 50
    """)
    ).mappings()
    return Result(data=[Event.model_validate(r) for r in rows], trace_id=request.state.trace_id)
