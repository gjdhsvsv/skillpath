"""Normalize grid saves and dated edits into one weekly time source plus exceptions."""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.http import Problem
from app.journal_drafts import DraftRef
from app.week import DAY, Context, Operation, Rule, Scope, Slot, expand, load_rules, merged

Revision = Annotated[int, Field(strict=True, gt=0)]
DayMinutes = Annotated[int, Field(strict=True, ge=0, le=DAY)]


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_revision: Revision
    source: DraftRef | None = None
    week_start: date
    scope: Scope
    timezone: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    operation: Operation | None = None
    slots: list[Slot] | None = Field(default=None, max_length=336)
    daily_min: list[DayMinutes] | None = Field(default=None, min_length=7, max_length=7)
    weekly_min: int | None = Field(default=None, strict=True, ge=0, le=7 * DAY)
    copy_from_week: date | None = None


def invalid(message: str) -> Problem:
    return Problem(422, "VALIDATION_FAILED", message)


def get_rule(db: Connection, ctx: Context, rid: UUID) -> Rule:
    row = (
        db.execute(
            text("SELECT * FROM time_rules WHERE user_id=:uid AND id=:id"),
            {"uid": ctx.uid, "id": rid},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这条作息规则。")
    return Rule.model_validate(dict(row, timezone=str(ctx.now.tzinfo)))


def _values(db: Connection, ctx: Context, body: Rules) -> dict:
    ctx.check_week(body.week_start, edit=True)
    if body.timezone is not None and body.timezone != str(ctx.now.tzinfo):
        raise invalid("时区已变化，请刷新核对。")
    week = body.week_start
    sunday = week + timedelta(days=6)
    first, last = body.start_date, body.end_date
    scope = body.scope
    if first and not week <= first <= sunday:
        raise invalid("生效日期应在所选周内。")
    if last and (last.year >= 9999 or last < (first or week)):
        raise invalid("结束日期不能早于开始日期。")
    if scope == "future" and last or scope == "range" and (not first or not last):
        raise invalid("日期范围请填写起止日，长期作息只需开始日。")
    if scope == "once" and last and first != last:
        raise invalid("仅本次只能选择一天。")
    if scope == "once" and first:
        last = first
    slots, daily, weekly, copy = body.slots, body.daily_min, body.weekly_min, body.copy_from_week
    if sum(v is not None for v in (slots, daily, weekly, copy)) != 1:
        raise invalid("请选择一种时间来源。")
    if copy:
        ctx.check_week(copy)
        if (
            copy == week
            or scope == "future"
            or first not in (None, week)
            or last not in (None, sunday)
        ):
            raise invalid("请从另一周复制，复制仅覆盖所选的完整一周。")
        origin = expand(load_rules(db, ctx, copy), copy)
        slots, daily, weekly = origin.slots, origin.daily_min, origin.weekly_min
    if (copy or daily is not None or weekly is not None) and first is None and scope == "once":
        scope, first, last = "range", week, sunday
    if weekly is not None and (first not in (None, week) or last not in (None, sunday)):
        raise invalid("周预算应从周一开始，按完整周设置。")
    default: Operation = "replace"
    if scope != "future" and not copy and daily is None and weekly is None:
        default = "cancel" if first is None else "add"
    op = body.operation or default
    if op != "replace" and (copy or daily is not None or weekly is not None):
        raise invalid("预算或复制周不能同时增加或取消时段。")
    if first is None and op != default:
        raise invalid("单独增减时段请指定生效日期。")
    cells = merged(slots or [])
    if (
        first
        and op != "replace"
        and (
            not cells
            or any(
                first + timedelta(days=(s.weekday - 1 - first.weekday()) % 7) > (last or date.max)
                for s in cells
            )
        )
    ):
        raise invalid("请选择生效日期内的时段。")
    return {
        "uid": ctx.uid,
        "week": week,
        "scope": scope,
        "first": first,
        "last": last,
        "op": op,
        "slots": [s.model_dump() for s in cells],
        "daily": daily,
        "weekly": weekly,
        "version": ctx.revision + 1,
    }


def _validate_periods(ctx: Context, rules: list[Rule]) -> None:
    # Weeks strictly between boundaries have the same recurring pattern.
    weeks = {ctx.monday}
    for r in rules:
        for day in (r.first, r.last):
            if ctx.monday <= day < date.max:
                monday = day - timedelta(days=day.weekday())
                weeks.update((monday, monday + timedelta(days=7)))
    for week in weeks:
        expand(rules, week)


def _preserve_history(db: Connection, ctx: Context, old: Rule) -> None:
    if old.last < ctx.monday:
        raise Problem(409, "PLAN_STALE", "已过去的作息仅供查看。")
    if old.first < ctx.monday:
        db.execute(
            text("""
            INSERT INTO time_rules(user_id,week_start,scope,start_date,end_date,slots,
                                   daily_min,weekly_min,operation,version)
            SELECT user_id,week_start,'range',coalesce(start_date,week_start),:last,slots,
                   daily_min,weekly_min,operation,version FROM time_rules
            WHERE user_id=:uid AND id=:id
        """),
            {"uid": ctx.uid, "id": old.id, "last": ctx.monday - timedelta(days=1)},
        )


def _target(db: Connection, params: dict, old: Rule | None) -> UUID | None:
    # A second copy/budget for the same dates replaces that snapshot. Deleting
    # it must not bring back an older duplicate of the same week.
    grid = None
    if params["first"] is None or params["op"] == "replace":
        grid = db.scalar(
            text("""SELECT id FROM time_rules WHERE user_id=:uid
                  AND week_start=:week AND scope=:scope AND operation=:op
                  AND start_date IS NOT DISTINCT FROM :first
                  AND end_date IS NOT DISTINCT FROM :last"""),
            params,
        )
        if grid and old and old.id != grid:
            raise invalid("所选范围已有作息，请直接修改对应规则。")
    return old.id if old else grid


def proposed_rules(
    db: Connection, ctx: Context, rules: list[Rule], change: Rules | None, old: Rule | None
) -> list[Rule]:
    """Expand the same normalized input as put_rule without writing even a temporary row.

    History fragments lie strictly before the current Monday and cannot affect future weeks.
    Transient ids never enter the confirmation fingerprint.
    """
    if old and old.last < ctx.monday:
        raise Problem(409, "PLAN_STALE", "已过去的作息仅供查看。")
    if change is None:
        assert old
        updated = [r for r in rules if r.id != old.id]
    else:
        values = _values(db, ctx, change)
        rid = _target(db, values, old) or uuid4()
        updated = [r for r in rules if r.id != rid]
        updated.append(
            Rule(
                id=rid,
                week_start=values["week"],
                scope=values["scope"],
                version=values["version"],
                start_date=values["first"],
                end_date=values["last"],
                operation=values["op"],
                slots=values["slots"],
                daily_min=values["daily"],
                weekly_min=values["weekly"],
                timezone=str(ctx.now.tzinfo),
            )
        )
    _validate_periods(ctx, updated)
    return updated


def put_rule(db: Connection, ctx: Context, body: Rules, old: Rule | None = None) -> UUID:
    params = _values(db, ctx, body)
    if old:
        _preserve_history(db, ctx, old)
    rid = _target(db, params, old)
    params["slots"] = Jsonb(params["slots"])
    if rid:
        db.execute(
            text("""UPDATE time_rules SET week_start=:week,scope=:scope,
            start_date=:first,end_date=:last,operation=:op,slots=:slots,
            daily_min=:daily,weekly_min=:weekly,version=:version
            WHERE id=:id AND user_id=:uid"""),
            {**params, "id": rid},
        )
    else:
        rid = db.execute(
            text("""
            INSERT INTO time_rules(user_id,week_start,scope,start_date,end_date,operation,
                                   slots,daily_min,weekly_min,version)
            VALUES(:uid,:week,:scope,:first,:last,:op,:slots,:daily,:weekly,:version)
            RETURNING id
        """),
            params,
        ).scalar_one()
    _validate_periods(ctx, load_rules(db, ctx))
    return rid


def remove_rule(db: Connection, ctx: Context, old: Rule) -> None:
    _preserve_history(db, ctx, old)
    db.execute(
        text("DELETE FROM time_rules WHERE user_id=:uid AND id=:id"), {"uid": ctx.uid, "id": old.id}
    )
    _validate_periods(ctx, load_rules(db, ctx))
