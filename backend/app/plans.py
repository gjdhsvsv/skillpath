"""Calendar changes are saved separately. Only a learner's confirmation replaces a plan."""

from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import Connection, text

from app.accounts import audit
from app.auth import Current, lock_current
from app.calendar_impact import Choice, Impact, Selection, evaluate, guard_legacy, stale
from app.calendar_progress import task_progress
from app.calendar_rules import Revision, Rules, get_rule, put_rule, remove_rule
from app.http import Database, Problem, Result
from app.journal_drafts import consume
from app.s1 import enabled, require_write
from app.week import (
    Calendar,
    Context,
    Plan,
    Rule,
    planning_context,
    read_calendar,
    read_plan,
    read_versions,
)
from app.weekly_tasks import basis, propose, reservation_problem, week_tasks
from app.writes import begin_write, check_version

router = APIRouter()


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT, INSERT, DELETE, UPDATE (week_start,scope,slots,start_date,end_date,
            daily_min,weekly_min,operation,version) ON time_rules TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (status,confirmed_at) ON weekly_plans TO skillpath_app;
        GRANT SELECT, INSERT ON plan_entries TO skillpath_app;
        GRANT SELECT, UPDATE (revision) ON planning_state TO skillpath_app;
    """)
    )


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_revision: Revision


class LockChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: UUID
    recommendation_id: UUID | None = None
    locked: StrictBool


class Adjustment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_id: UUID


class Preview(Edit):
    week_start: date
    base_plan_id: UUID | None
    restore_from_id: UUID | None = None
    lock_changes: list[LockChange] = Field(default_factory=list, max_length=512)
    adjustments: list[Adjustment] = Field(default_factory=list, max_length=128)
    reorder: StrictBool = False


class Decision(Edit):
    decision: Literal["confirm", "reject"]
    base_plan_id: UUID | None


class Versions(BaseModel):
    input_revision: int
    plans: list[Plan]


def advance(db: Connection, uid: int) -> None:
    db.execute(
        text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), {"uid": uid}
    )


def calendar_view(db: Connection, ctx: Context, week: date) -> Calendar:
    cal = read_calendar(db, ctx, week)
    if week >= ctx.monday:
        if cal.current:
            cal.task_progress = task_progress(db, ctx.uid, cal.current.id, week)
        work = week_tasks(db, ctx, cal)
        previous = {e.key: e for e in cal.current.items if e.placed} if cal.current else {}
        for activity in work.values():
            task = activity.task
            if task.completed or task.key not in previous:
                continue
            if not task.available:
                cal.unavailable.append(UUID(task.key))
            if activity.blocked:
                cal.conflicts.append(f"「{activity.title}」{activity.blocked}。")
            elif not task.available:
                cal.conflicts.append(f"「{activity.title}」的材料不可用，请重新安排。")
            elif problem := reservation_problem(task.minutes, previous[task.key].minutes):
                cal.conflicts.append(f"「{activity.title}」{problem}，请核对后重新安排。")
            elif any(not work[key].task.completed and key not in previous for key in task.after):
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


@router.get("/calendar/rules/{rule_id}")
def rule_detail(
    rule_id: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Rule]:
    rule = get_rule(db, planning_context(db, current.user_id), rule_id)
    response.headers["ETag"] = rule.etag
    return Result(data=rule, trace_id=request.state.trace_id)


@router.post("/calendar/rule-previews")
def preview_rule(
    body: Selection, request: Request, current: Current, db: Database
) -> Result[Impact]:
    lock_current(db, request, current)
    uid = current.user_id
    require_write(db, uid, "s6_extension")
    ctx = planning_context(db, uid)
    impact, _ = evaluate(db, ctx, request, body)
    return Result(data=impact, trace_id=request.state.trace_id)


@router.post("/calendar/rule-decisions")
def decide_rule(
    body: Choice, request: Request, response: Response, current: Current, db: Database
) -> Result[Calendar]:
    lock_current(db, request, current)
    uid = current.user_id
    receipt = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    selection = body.selection
    if receipt.replay:
        if receipt.replay != str(ctx.revision):
            raise stale()
    else:
        require_write(db, uid, "s6_extension")
        impact, old = evaluate(db, ctx, request, selection)
        if impact.preview_id != body.preview_id:
            raise stale()
        if body.decision == "confirm":
            if selection.change:
                consume(db, uid, "calendar", selection.change.source, ctx.revision)
                put_rule(db, ctx, selection.change, old)
            elif old:
                remove_rule(db, ctx, old)
            advance(db, uid)
            ctx = planning_context(db, uid)
        receipt.remember(str(ctx.revision))
    return Result(
        data=calendar_view(db, ctx, selection.week_start), trace_id=request.state.trace_id
    )


def _save_rule(
    body: Rules,
    request: Request,
    response: Response,
    uid: int,
    db: Connection,
    rule_id: UUID | None = None,
) -> Result[Calendar]:
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        revision, _, ref = write.replay.partition("/")
        if revision != str(ctx.revision) or not ref:
            raise stale()
        saved = UUID(ref)
    else:
        old = get_rule(db, ctx, rule_id) if rule_id else None
        if old:
            check_version(request, old.etag)
        if ctx.revision != body.input_revision:
            raise stale()
        if body.source and body.source.key != body.week_start.isoformat():
            raise Problem(409, "SOURCE_CHANGED", "草稿所属周已变化，请重新核对。")
        if enabled(db, uid, "s6_extension"):
            guard_legacy(db, ctx, body, old)
        consume(db, uid, "calendar", body.source, ctx.revision)
        saved = put_rule(db, ctx, body, old)
        advance(db, uid)
        ctx = planning_context(db, uid)
        write.remember(f"{ctx.revision}/{saved}")
    response.headers["Location"] = f"/api/v1/calendar/rules/{saved}"
    response.headers["ETag"] = get_rule(db, ctx, saved).etag
    return Result(data=calendar_view(db, ctx, body.week_start), trace_id=request.state.trace_id)


@router.post("/calendar/rules", status_code=201)
def save_rules(
    body: Rules, request: Request, response: Response, current: Current, db: Database
) -> Result[Calendar]:
    lock_current(db, request, current)
    return _save_rule(body, request, response, current.user_id, db)


@router.patch("/calendar/rules/{rule_id}")
def update_rule(
    rule_id: UUID, body: Rules, request: Request, response: Response, current: Current, db: Database
) -> Result[Calendar]:
    lock_current(db, request, current)
    return _save_rule(body, request, response, current.user_id, db, rule_id)


@router.delete("/calendar/rules/{rule_id}", status_code=204)
def delete_rule(
    rule_id: UUID, request: Request, response: Response, current: Current, db: Database
) -> None:
    lock_current(db, request, current)
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    if write.replay:
        return
    ctx = planning_context(db, uid, write=True)
    old = get_rule(db, ctx, rule_id)
    check_version(request, old.etag)
    if enabled(db, uid, "s6_extension"):
        guard_legacy(db, ctx, None, old)
    remove_rule(db, ctx, old)
    advance(db, uid)
    write.remember(str(rule_id))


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
    lock_current(db, request, current)
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        plan_id = UUID(write.replay)
    else:
        ctx = planning_context(db, uid, write=True)
        cal = checked_calendar(db, ctx, body.week_start, body)
        work = week_tasks(db, ctx, cal)
        restore = read_plan(db, uid, body.restore_from_id) if body.restore_from_id else None
        if restore and (restore.status != "history" or restore.week_start != body.week_start):
            raise Problem(409, "PLAN_CONFLICT", "请选择同一周已确认的历史版本。")
        locks = {str(c.recommendation_id or c.task_id): c.locked for c in body.lock_changes}
        reviews = {str(c.recommendation_id) for c in body.adjustments}
        if len(locks) != len(body.lock_changes) or len(reviews) != len(body.adjustments):
            raise Problem(422, "VALIDATION_FAILED", "同一项请只提交一次调整。")
        originals = (
            {(e.task_id, e.recommendation_id) for e in cal.current.items} if cal.current else set()
        )
        if any((c.task_id, c.recommendation_id) not in originals for c in body.lock_changes):
            raise stale()
        result, items, source = propose(cal, work, locks, reviews, restore, body.reorder)
        plan_id = db.execute(
            text("""
            INSERT INTO weekly_plans(user_id,week_start,version_no,base_plan_id,input_revision,basis,
                                     status,strategy,available_min,cap_min,scheduled_min,conflicts,
                                     mode,source,restore_from_id)
            SELECT :uid,:week,coalesce(max(version_no),0)+1,:base,:revision,:basis,
                   'candidate',:strategy,:available,:cap,:scheduled,:conflicts,:mode,:source,:restore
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
                "scheduled": sum(e.minutes for e in items if e.placed),
                "mode": cal.mode,
                "source": source,
                "restore": body.restore_from_id,
                "conflicts": result.conflicts,
            },
        ).scalar_one()
        if items:
            db.execute(
                text("""
                INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,minutes,
                                         old_day,old_start_min,completed,locked,change,reason,deadline_impact,
                                         list_order,old_list_order,recommendation_id,priority)
                VALUES(:uid,:plan,:task,:title,:goal_titles,:day,:start_min,:minutes,
                       :old_day,:old_start_min,:completed,:locked,:change,:reason,:deadline_impact,
                       :list_order,:old_list_order,:recommendation_id,:priority)
            """),
                [
                    {
                        **e.model_dump(),
                        "uid": uid,
                        "plan": plan_id,
                        "task": work[e.key].db_id,
                    }
                    for e in items
                ],
            )
        # The plan owns the reason, validation, input and previous version.
        # Keep only the link, action and request trace in the expiring audit.
        audit(
            db, request, uid, "plan_conflict" if result.conflicts else "plan_preview", plan=plan_id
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
    lock_current(db, request, current)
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
    audit(db, request, uid, "plan_" + body.decision, plan=plan_id)
    write.remember(str(plan_id))
    return Result(data=read_plan(db, uid, plan_id), trace_id=request.state.trace_id)
