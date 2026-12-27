"""Calendar changes are saved separately. Only a learner's confirmation replaces a plan."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.auth import Current
from app.http import Database, Problem, Result
from app.week import (
    Calendar,
    Context,
    Plan,
    Slot,
    merged,
    planning_context,
    read_calendar,
    read_plan,
    read_versions,
)
from app.weekly_tasks import basis, propose, week_tasks
from app.writes import begin_write

router = APIRouter()
Revision = Annotated[int, Field(strict=True, gt=0)]


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_revision: Revision


class Rules(Edit):
    week_start: date
    scope: Literal["future", "once"]
    slots: list[Slot] = Field(max_length=336)


class Preview(Edit):
    week_start: date
    base_plan_id: UUID | None


class Decision(Edit):
    decision: Literal["confirm", "reject"]
    base_plan_id: UUID | None


class Versions(BaseModel):
    input_revision: int
    plans: list[Plan]


def stale() -> Problem:
    return Problem(409, "PLAN_STALE", "作息、任务或周计划已变化，请刷新后重新预览。")


def advance(db: Connection, uid: int) -> None:
    db.execute(
        text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), {"uid": uid}
    )


def calendar_view(db: Connection, ctx: Context, week: date) -> Calendar:
    cal = read_calendar(db, ctx, week)
    if cal.current and week >= ctx.monday:
        work = week_tasks(db, ctx, cal)
        for activity in work.values():
            task = activity.task
            if task.completed or task.former is None:
                continue
            if activity.blocked:
                cal.conflicts.append(f"「{activity.title}」的{activity.blocked}。")
            elif any(
                not work[key].task.completed and work[key].task.former is None
                for key in task.after
            ):
                cal.conflicts.append(f"「{activity.title}」的前置尚未完成，请重新安排。")
    return cal


@router.get("/calendar")
def calendar(
    request: Request,
    current: Current,
    db: Database,
    start_day: date | None = None,
    end_day: date | None = None,
) -> Result[Calendar]:
    ctx = planning_context(db, current.user_id)
    week = start_day or ctx.monday
    ctx.check_week(week)
    if end_day and end_day != week + timedelta(days=6):
        raise Problem(422, "VALIDATION_FAILED", "请选择周一至周日的完整一周。")
    return Result(data=calendar_view(db, ctx, week), trace_id=request.state.trace_id)


@router.post("/calendar/rules", status_code=201)
def save_rules(
    body: Rules, request: Request, response: Response, current: Current, db: Database
) -> Result[Calendar]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if not write.replay:
        ctx.check_week(body.week_start, edit=True)
        if ctx.revision != body.input_revision:
            raise stale()
        slots = [s.model_dump() for s in merged(body.slots)]
        db.execute(
            text("""
            INSERT INTO time_rules(user_id,week_start,scope,slots) VALUES(:uid,:week,:scope,:slots)
            ON CONFLICT(user_id,week_start,scope) DO UPDATE SET slots=excluded.slots
        """),
            {"uid": uid, "week": body.week_start, "scope": body.scope, "slots": Jsonb(slots)},
        )
        advance(db, uid)
        ctx = planning_context(db, uid)
        write.remember(str(ctx.revision))
    elif write.replay != str(ctx.revision):
        # A later edit must not be mistaken for the result of this lost response.
        raise stale()
    return Result(data=calendar_view(db, ctx, body.week_start), trace_id=request.state.trace_id)


@router.get("/plans")
def versions(
    week_start: date,
    request: Request,
    current: Current,
    db: Database,
    view: Literal["current", "history"] = "current",
) -> Result[Versions]:
    ctx = planning_context(db, current.user_id)
    plans = read_versions(db, ctx, week_start, view)
    return Result(
        data=Versions(input_revision=ctx.revision, plans=plans), trace_id=request.state.trace_id
    )


@router.get("/plans/{plan_id}")
def detail(plan_id: UUID, request: Request, current: Current, db: Database) -> Result[Plan]:
    return Result(data=read_plan(db, current.user_id, plan_id), trace_id=request.state.trace_id)


def checked_calendar(
    db: Connection, ctx: Context, week: date, command: Preview | Decision
) -> Calendar:
    ctx.check_week(week, edit=True)
    if ctx.revision != command.input_revision:
        raise stale()
    cal = read_calendar(db, ctx, week)
    if command.base_plan_id != (cal.current.id if cal.current else None):
        raise stale()
    return cal


@router.post("/plans/previews", status_code=201)
def preview(
    body: Preview, request: Request, response: Response, current: Current, db: Database
) -> Result[Plan]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        plan_id = UUID(write.replay)
    else:
        ctx = planning_context(db, uid, write=True)
        cal = checked_calendar(db, ctx, body.week_start, body)
        work = week_tasks(db, ctx, cal)
        result, items = propose(cal, work)
        plan_id = db.execute(
            text("""
            INSERT INTO weekly_plans(user_id,week_start,version_no,base_plan_id,input_revision,basis,
                                     status,strategy,available_min,cap_min,scheduled_min,conflicts)
            SELECT :uid,:week,coalesce(max(version_no),0)+1,:base,:revision,:basis,
                   'candidate',:strategy,:available,:cap,:scheduled,:conflicts
              FROM weekly_plans WHERE user_id=:uid AND week_start=:week
            RETURNING id
        """),
            {
                "uid": uid,
                "week": body.week_start,
                "base": body.base_plan_id,
                "revision": ctx.revision,
                "basis": basis(cal, work),
                "strategy": result.strategy,
                "available": cal.available_min,
                "cap": cal.cap_min,
                "scheduled": sum(e.minutes for e in items if e.day),
                "conflicts": result.conflicts,
            },
        ).scalar_one()
        if items:
            db.execute(
                text("""
                INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,minutes,
                                         old_day,old_start_min,completed,locked,change,reason,deadline_impact)
                VALUES(:uid,:plan,:task,:title,:goal_titles,:day,:start_min,:minutes,
                       :old_day,:old_start_min,:completed,:locked,:change,:reason,:deadline_impact)
            """),
                [
                    {
                        **e.model_dump(),
                        "uid": uid,
                        "plan": plan_id,
                        "task": work[str(e.task_id)].db_id,
                    }
                    for e in items
                ],
            )
        write.remember(str(plan_id))
    response.headers["Location"] = f"/api/v1/plans/{plan_id}"
    return Result(data=read_plan(db, uid, plan_id), trace_id=request.state.trace_id)


@router.post("/plans/{plan_id}/decisions")
def decide(
    plan_id: UUID,
    body: Decision,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Plan]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        return Result(data=read_plan(db, uid, plan_id), trace_id=request.state.trace_id)
    ctx = planning_context(db, uid, write=True)
    plan = read_plan(db, uid, plan_id)
    if (
        plan.status != "candidate"
        or plan.base_plan_id != body.base_plan_id
        or plan.input_revision != body.input_revision
    ):
        raise stale()
    cal = checked_calendar(db, ctx, plan.week_start, body)
    params = {"uid": uid, "id": plan_id, "base": plan.base_plan_id}
    if body.decision == "reject":
        db.execute(
            text("UPDATE weekly_plans SET status='rejected' WHERE user_id=:uid AND id=:id"), params
        )
    else:
        if plan.conflicts:
            raise Problem(
                409, "PLAN_CONFLICT", "已完成或锁定的安排仍有冲突，请调整可用时间后重新预览。"
            )
        stored = db.scalar(
            text("SELECT basis FROM weekly_plans WHERE user_id=:uid AND id=:id"), params
        )
        if stored != basis(cal, week_tasks(db, ctx, cal)) or any(
            e.start is not None and not e.completed and e.start < cal.now_min for e in plan.items
        ):
            raise stale()
        if plan.base_plan_id:
            db.execute(
                text("UPDATE weekly_plans SET status='history' WHERE user_id=:uid AND id=:base"),
                params,
            )
        db.execute(
            text("""UPDATE weekly_plans SET status='current',confirmed_at=clock_timestamp()
                           WHERE user_id=:uid AND id=:id"""),
            params,
        )
        advance(db, uid)
    write.remember(str(plan_id))
    return Result(data=read_plan(db, uid, plan_id), trace_id=request.state.trace_id)
