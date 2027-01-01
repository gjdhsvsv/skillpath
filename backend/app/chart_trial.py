"""A synthetic chart is independent of private workbooks. Save a pending goal only on consent."""

import hmac
from time import time
from typing import Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.browsing import _sign, pilot
from app.goals import Goal, GoalCreate, insert_pending, owned_goal, preview_of, resolve_goal
from app.http import Database, Problem, Result
from app.profile import Media
from app.s1 import require_write
from app.writes import begin_write

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
LIFETIME = 900


class Filters(BaseModel):
    """Only material preferences can follow a discovery trial across templates."""

    model_config = ConfigDict(extra="forbid")
    language: Literal["any", "zh-CN", "en"] = "any"
    preferred_language: Literal["zh-CN", "en"] | None = None
    media_types: list[Media] = Field(default_factory=list, max_length=7)
    excluded_media_types: list[Media] = Field(default_factory=list, max_length=7)
    session_min: int | None = Field(None, gt=0, strict=True)
    free_only: StrictBool = True


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    sample: Literal["monthly", "standalone"]
    goal_id: UUID | None = None
    outcome_id: UUID | None = None
    outcome_version: int | None = Field(None, ge=1, strict=True)
    filters: Filters | None = None

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.goal_id and self.filters:
            raise ValueError("从月报开始时沿用本人已有的选材偏好。")
        if (self.outcome_id is None) != (self.outcome_version is None) or (
            self.outcome_id and not self.goal_id
        ):
            raise ValueError("请核对原成果。")
        return self


class Confirm(Trial):
    preview_id: UUID
    issued_at: int = Field(ge=0, strict=True)
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    confirm: StrictBool

    @field_validator("confirm")
    @classmethod
    def confirmed(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请先确认是否创建目标。")
        return value


def stale():
    return Problem(
        409, "PLAN_STALE", "原成果、目标或推荐内容已变化，或预览已过期。请刷新来源后重新预览。"
    )


def prepare(db: Connection, uid: int, body: Trial, *, lock: bool):
    require_write(db, uid, "s6_extension")
    prefs = body.filters.model_dump() if body.filters else {}
    source = []
    if body.goal_id:
        gid, goal = owned_goal(db, uid, body.goal_id, lock=lock)
        if goal.template_id != "excel-monthly":
            raise Problem(422, "INVALID_REFERENCE", "请从月报目标或独立示例开始。")
        source = [
            goal.version,
            goal.state,
            db.scalar(
                text("SELECT version FROM route_heads WHERE user_id=:uid AND goal_id=:gid"),
                {"uid": uid, "gid": gid},
            ),
        ]
        # Retain hard filters, never transplant skipped topics or selected courses.
        prefs = goal.options.model_dump(include=set(Filters.model_fields))
        if body.outcome_id:
            version = db.scalar(
                text(
                    """
                SELECT version FROM outcomes WHERE user_id=:uid AND goal_id=:gid
                  AND id=:oid AND deleted_at IS NULL
            """
                    + (" FOR SHARE" if lock else "")
                ),
                {"uid": uid, "gid": gid, "oid": body.outcome_id},
            )
            if version is None:
                raise Problem(404, "NOT_FOUND", "找不到这份月报成果。")
            if version != body.outcome_version:
                raise stale()
    if lock:
        db.execute(text("SELECT version FROM catalog_revision FOR SHARE"))
    selected = GoalCreate(
        title="用柱状图展示门店销售额",
        template_id="sales-chart",
        reuse_confirmed=False,
        chart_sample="monthly" if body.sample == "monthly" else None,
        **prefs,
    )
    info = resolve_goal(db, selected, discovery=True)
    plan = preview_of(db, info, uid)
    generation = db.scalar(
        text("SELECT generation FROM s1_rollout WHERE user_id=:uid"), {"uid": uid}
    )
    return plan, [
        "chart-preview",
        uid,
        generation,
        body.model_dump(mode="json", include=set(Trial.model_fields)),
        source,
        plan.input_revision,
    ]


@router.post("/chart-previews")
def preview(body: Trial, request: Request, db: Database, current: Current) -> Result[dict]:
    plan, inputs = prepare(db, current.user_id, body, lock=False)
    issued = int(time())
    key = uuid4()
    assert plan.plan
    steps = [step for stage in plan.plan.stages for step in stage.steps]
    return Result(
        data={
            "preview_id": key,
            "issued_at": issued,
            "revision": _sign(request, [*inputs, str(key), issued]),
            "title": plan.goal.title,
            "stages": [s.title for s in plan.plan.stages],
            "steps": len(steps),
            "chapters": sum(s.material is not None for s in steps),
        },
        trace_id=request.state.trace_id,
    )


@router.post("/chart-goals", status_code=201)
def confirm(
    body: Confirm, request: Request, response: Response, db: Database, current: Current
) -> Result[Goal]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if write.key != body.preview_id:
        raise stale()
    if write.replay:
        key = UUID(write.replay)
    else:
        plan, inputs = prepare(db, uid, body, lock=True)
        tag = _sign(request, [*inputs, str(body.preview_id), body.issued_at])
        if (
            not hmac.compare_digest(tag, body.revision)
            or not 0 <= int(time()) - body.issued_at < LIFETIME
        ):
            raise stale()
        key = insert_pending(db, uid, plan.goal)
        write.remember(str(key))
    _, result = owned_goal(db, uid, key)
    response.headers["Location"] = f"/api/v1/goals/{key}"
    response.headers["ETag"] = result.etag
    return Result(data=result, trace_id=request.state.trace_id)
