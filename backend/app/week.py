"""One learner's local week. The calendar and the confirmed plan change separately."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import groupby
from typing import Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text

from app.http import Problem

DAY = 1440


class Slot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    weekday: int = Field(ge=1, le=7)
    start_min: int = Field(ge=0, lt=DAY, multiple_of=30)
    end_min: int = Field(gt=0, le=DAY, multiple_of=30)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start_min >= self.end_min:
            raise ValueError("结束时间必须晚于开始时间。")
        return self

    @property
    def span(self) -> tuple[int, int]:
        offset = (self.weekday - 1) * DAY
        return offset + self.start_min, offset + self.end_min


def merged(rules: list[Slot], cancelled: list[Slot] | None = None) -> list[Slot]:
    """The input grid has 336 half-hour cells. Tasks still use exact minutes."""

    def cells(slots: list[Slot]) -> set[int]:
        return {m for slot in slots for m in range(*slot.span, 30)}

    open_cells = sorted(cells(rules) - cells(cancelled or []))
    result = []
    for _, group in groupby(enumerate(open_cells), key=lambda p: (p[1] // DAY, p[1] - p[0] * 30)):
        times = [minute for _, minute in group]
        result.append(
            Slot(
                weekday=times[0] // DAY + 1, start_min=times[0] % DAY, end_min=times[-1] % DAY + 30
            )
        )
    return result


class Entry(BaseModel):
    task_id: UUID
    title: str
    goal_titles: list[str]
    day: date | None
    start_min: int | None
    minutes: int
    old_day: date | None
    old_start_min: int | None
    completed: bool
    locked: bool
    change: Literal["added", "retained", "moved", "unplaced"]
    reason: str
    deadline_impact: str | None

    @property
    def start(self) -> int | None:
        if self.day is None or self.start_min is None:
            return None
        return self.day.weekday() * DAY + self.start_min


class Plan(BaseModel):
    id: UUID
    week_start: date
    version_no: int
    base_plan_id: UUID | None
    input_revision: int
    status: Literal["candidate", "current", "history", "rejected"]
    strategy: str
    available_min: int
    cap_min: int
    scheduled_min: int
    conflicts: list[str]
    items: list[Entry]


class Calendar(BaseModel):
    week_start: date
    today: date
    now_min: int
    sample_clock: bool
    timezone: str
    input_revision: int
    rules: list[Slot]
    cancelled: list[Slot]
    slots: list[Slot]
    available_min: int
    cap_min: int
    current: Plan | None
    conflicts: list[str]
    active_tasks: int


@dataclass(frozen=True)
class Context:
    uid: int
    revision: int
    now: datetime
    sample: bool

    @property
    def monday(self) -> date:
        return self.now.date() - timedelta(days=self.now.weekday())

    def minute(self, week: date) -> int:
        elapsed = (self.now.date() - week).days * DAY + self.now.hour * 60 + self.now.minute
        return min(7 * DAY, max(0, elapsed + int(bool(self.now.second or self.now.microsecond))))

    def check_week(self, week: date, *, edit: bool = False) -> None:
        if week.weekday() or not 1 < week.year < 9999:
            raise Problem(422, "VALIDATION_FAILED", "请选择周一作为一周的开始。")
        if edit and week < self.monday:
            raise Problem(409, "PLAN_STALE", "这周已经过去，请返回本周重新安排。")


def planning_context(db: Connection, uid: int, *, write: bool = False) -> Context:
    # Calendar writes, confirmations and route changes share this one per-user row.
    lock = " FOR UPDATE OF p" if write else " FOR SHARE OF p"
    row = db.execute(
        text(
            """SELECT p.revision,p.sample_day,u.timezone FROM planning_state p
                JOIN users u ON p.user_id=u.id WHERE p.user_id=:uid"""
            + lock
        ),
        {"uid": uid},
    ).one()
    zone = ZoneInfo(row.timezone)
    now = datetime.combine(row.sample_day, time(18), zone) if row.sample_day else datetime.now(zone)
    return Context(uid, row.revision, now, row.sample_day is not None)


# Return only public task ids. Labels and estimates are snapshots, even for a historical plan.
_PLAN = """
    SELECT p.*, coalesce((
        SELECT jsonb_agg((to_jsonb(e)-'user_id'-'plan_id') || jsonb_build_object(
                         'task_id',t.public_id,'completed',
                         CASE WHEN p.status='current' THEN t.state='completed' ELSE e.completed END)
                         ORDER BY e.day,e.start_min,e.task_id)
        FROM plan_entries e JOIN tasks t ON (t.user_id,t.id)=(e.user_id,e.task_id)
        WHERE e.user_id=p.user_id AND e.plan_id=p.id
    ),'[]'::jsonb) AS items FROM weekly_plans p WHERE p.user_id=:uid
"""


def read_plan(db: Connection, uid: int, plan_id: UUID) -> Plan:
    row = (
        db.execute(text(_PLAN + " AND p.id=:id"), {"uid": uid, "id": plan_id})
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这份周计划。")
    return Plan.model_validate(row)


def read_versions(db: Connection, ctx: Context, week: date, view: str) -> list[Plan]:
    ctx.check_week(week)
    rows = db.execute(
        text(_PLAN + " AND p.week_start=:week AND p.status=:view ORDER BY p.version_no DESC"),
        {"uid": ctx.uid, "week": week, "view": view},
    ).mappings()
    return [Plan.model_validate(row) for row in rows]


def current_conflicts(plan: Plan | None, slots: list[Slot], cap: int, now: int) -> list[str]:
    if not plan:
        return []
    problems = []
    if plan.scheduled_min > cap:
        problems.append(f"原计划超过本周安排上限 {plan.scheduled_min - cap} 分钟。")
    for item in plan.items:
        begin = item.start
        if item.completed or begin is None:
            continue
        name = ("已锁定的" if item.locked else "") + "「" + item.title + "」"
        if not any(s.span[0] <= begin and begin + item.minutes <= s.span[1] for s in slots):
            problems.append(name + "不在可用时段内。")
        elif begin < now and now < DAY * 7:
            problems.append(name + "的原定开始时间已过。")
    return problems


def rules_for(db: Connection, uid: int, week: date) -> tuple[list[Slot], list[Slot]]:
    rows = db.execute(
        text("""SELECT DISTINCT ON (scope) scope, slots FROM time_rules
                WHERE user_id=:uid AND week_start<=:week AND (scope='future' OR week_start=:week)
                ORDER BY scope, week_start DESC"""),
        {"uid": uid, "week": week},
    )
    sets = {r.scope: [Slot.model_validate(s) for s in r.slots] for r in rows}
    return sets.get("future", []), sets.get("once", [])


def read_calendar(db: Connection, ctx: Context, week: date) -> Calendar:
    ctx.check_week(week)
    rules, cancelled = rules_for(db, ctx.uid, week)
    slots = merged(rules, cancelled)
    available = sum(s.end_min - s.start_min for s in slots)
    cap = available * 4 // 5
    today = ctx.now.date()
    now = ctx.minute(week)
    versions = read_versions(db, ctx, week, "current")
    current = versions[0] if versions else None
    active = db.execute(
        text("""
        SELECT count(DISTINCT t.id) FROM tasks t JOIN task_goals l ON (l.user_id,l.task_id)=(t.user_id,t.id)
        JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        WHERE t.user_id=:uid AND t.state='pending' AND g.state='active'
    """),
        {"uid": ctx.uid},
    ).scalar_one()
    return Calendar(
        week_start=week,
        today=today,
        now_min=now,
        sample_clock=ctx.sample,
        timezone=str(ctx.now.tzinfo),
        input_revision=ctx.revision,
        rules=rules,
        cancelled=cancelled,
        slots=slots,
        available_min=available,
        cap_min=cap,
        current=current,
        conflicts=current_conflicts(current, slots, cap, now),
        active_tasks=active,
    )
