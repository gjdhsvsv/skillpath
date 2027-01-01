"""Read-only availability previews. A decision saves time only; scheduling is separate."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection

from app.calendar_rules import Revision, Rules, get_rule, invalid, proposed_rules
from app.http import Problem
from app.week import (
    Availability,
    Context,
    Entry,
    Mode,
    Plan,
    Rule,
    Slot,
    current_conflicts,
    expand,
    live_plans,
    load_rules,
)
from app.writes import check_version, fingerprint


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    week_start: date
    input_revision: Revision
    rule_id: UUID | None = None
    # No change means removing the explicitly identified rule.
    change: Rules | None = None


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selection: Selection
    preview_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["confirm", "reject"]


class Time(BaseModel):
    mode: Mode
    available_min: int
    cap_min: int
    slots: list[Slot]
    daily_min: list[int] | None
    weekly_min: int | None


class Affected(BaseModel):
    entry: Entry
    reasons: list[str]


class Difference(BaseModel):
    week_start: date
    before: Time
    after: Time
    plan_id: UUID | None
    version_no: int | None
    scheduled_min: int
    locked_count: int
    conflicts_before: list[str]
    conflicts_after: list[str]
    affected: list[Affected]


class Impact(BaseModel):
    preview_id: str
    weeks: list[Difference]


def stale() -> Problem:
    return Problem(409, "PLAN_STALE", "作息、任务或周计划已变化，请刷新后重新预览。")


def affected(plan: Plan, times: Availability) -> list[Affected]:
    result = []
    spent = [0] * 7
    for entry in plan.items:
        if entry.placed and entry.day:
            spent[entry.day.weekday()] += entry.minutes
    for entry in plan.items:
        if not entry.placed or entry.completed:
            continue
        reasons = []
        if plan.mode != times.mode:
            reasons.append("安排方式改变")
        elif entry.start is not None:
            start = entry.start
            if not any(
                slot.span[0] <= start and start + entry.minutes <= slot.span[1]
                for slot in times.slots
            ):
                reasons.append("原时段不再完整可用")
        elif entry.day and times.daily_min:
            day = entry.day.weekday()
            if spent[day] > times.daily_min[day]:
                reasons.append("当日预算不足")
        if plan.scheduled_min > times.cap_min:
            reasons.append("周预算不足，需核对整周安排")
        if reasons:
            result.append(Affected(entry=entry, reasons=reasons))
    return result


def differences(
    db: Connection, ctx: Context, week: date, change: Rules | None, old: Rule | None
) -> list[Difference]:
    rules = load_rules(db, ctx)
    proposed = proposed_rules(db, ctx, rules, change, old)
    plans = live_plans(db, ctx)
    rows = []
    for start in sorted({week, *plans}):
        original = expand(rules, start)
        revised = expand(proposed, start)
        before = Time.model_validate(original, from_attributes=True)
        after = Time.model_validate(revised, from_attributes=True)
        if before == after and start != week:
            continue
        current = plans.get(start)
        now = ctx.minute(start)
        rows.append(
            Difference(
                week_start=start,
                before=before,
                after=after,
                plan_id=current.id if current else None,
                version_no=current.version_no if current else None,
                scheduled_min=current.scheduled_min if current else 0,
                locked_count=sum(e.placed and e.locked for e in current.items) if current else 0,
                conflicts_before=current_conflicts(current, original, now),
                conflicts_after=current_conflicts(current, revised, now),
                affected=affected(current, revised) if current else [],
            )
        )
    return rows


def evaluate(
    db: Connection, ctx: Context, request: Request, command: Selection
) -> tuple[Impact, Rule | None]:
    ctx.check_week(command.week_start, edit=True)
    if ctx.revision != command.input_revision:
        raise stale()
    old = get_rule(db, ctx, command.rule_id) if command.rule_id else None
    if old:
        check_version(request, old.etag)
    change = command.change
    if change:
        if change.week_start != command.week_start or change.input_revision != ctx.revision:
            raise stale()
        if change.source and change.source.key != command.week_start.isoformat():
            raise Problem(409, "SOURCE_CHANGED", "草稿所属周已变化，请重新核对。")
    elif not old:
        raise invalid("请选择要移除的规则。")
    rows = differences(db, ctx, command.week_start, change, old)
    key = fingerprint(
        [
            ctx.uid,
            ctx.now.date().isoformat(),
            str(ctx.now.tzinfo),
            old.etag if old else None,
            command.model_dump(mode="json"),
            [row.model_dump(mode="json") for row in rows],
        ]
    )
    return Impact(preview_id=key, weeks=rows), old


def guard_legacy(db: Connection, ctx: Context, change: Rules | None, old: Rule | None) -> None:
    """Legacy clients can add initial availability but cannot bypass a real plan impact."""
    week = change.week_start if change else ctx.monday
    rows = differences(db, ctx, week, change, old)
    if any(row.plan_id and row.before != row.after for row in rows):
        raise Problem(409, "PREVIEW_REQUIRED", "这次修改会影响已有周计划，请先预览作息差异。")
