"""One learner's local week. The calendar and the confirmed plan change separately."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import groupby
from typing import Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text

from app.calendar_progress import TaskProgress
from app.http import Problem

DAY = 1440
Mode = Literal["slots", "daily", "weekly"]
Scope = Literal["once", "range", "future"]
Operation = Literal["replace", "add", "cancel"]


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


class Rule(BaseModel):
    id: UUID
    version: int
    week_start: date
    scope: Scope
    start_date: date | None
    end_date: date | None
    operation: Operation
    slots: list[Slot]
    daily_min: list[int] | None
    weekly_min: int | None
    timezone: str

    @property
    def mode(self) -> Mode:
        if self.weekly_min is not None:
            return "weekly"
        return "daily" if self.daily_min is not None else "slots"

    @property
    def first(self) -> date:
        return self.start_date or self.week_start

    @property
    def last(self) -> date:
        if self.scope == "future":
            return date.max
        return self.end_date or self.week_start + timedelta(days=6)

    @property
    def etag(self) -> str:
        return f'"calendar-{self.id}-{self.version}"'


class Entry(BaseModel):
    task_id: UUID
    recommendation_id: UUID | None = None
    priority: int | None = None
    title: str
    goal_titles: list[str]
    day: date | None
    start_min: int | None
    minutes: int
    old_day: date | None
    old_start_min: int | None
    list_order: int | None = None
    old_list_order: int | None = None
    completed: bool
    locked: bool
    change: Literal["added", "retained", "moved", "unplaced"]
    reason: str
    deadline_impact: str | None

    @property
    def key(self) -> str:
        return str(self.recommendation_id or self.task_id)

    @property
    def placed(self) -> bool:
        return self.change != "unplaced"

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
    mode: Mode = "slots"
    source: str = "原周计划"
    restore_from_id: UUID | None = None
    available_min: int
    cap_min: int
    scheduled_min: int
    conflicts: list[str]
    items: list[Entry]


class Availability(BaseModel):
    mode: Mode = "slots"
    daily_min: list[int] | None = None
    weekly_min: int | None = None
    rule_items: list[Rule]
    rules: list[Slot]
    cancelled: list[Slot]
    slots: list[Slot]
    available_min: int
    cap_min: int


class Review(BaseModel):
    task_id: UUID
    recommendation_id: UUID
    title: str
    estimated_min: int


class Calendar(Availability):
    week_start: date
    today: date
    now_min: int
    sample_clock: bool
    timezone: str
    input_revision: int
    current: Plan | None
    conflicts: list[str]
    active_tasks: int
    reviews: list[Review] = Field(default_factory=list)
    unavailable: list[UUID] = Field(default_factory=list)
    task_progress: dict[UUID, TaskProgress] = Field(default_factory=dict)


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


# A shared calendar entry represents the task once. In S1 it is finished only
# when every active, included goal has finished its own step. Never rewrite
# plan_entries, historical snapshots or a shared task when a learner marks one goal.
ACTIVE_TASKS = """
    SELECT l.task_id,l.goal_id,
           coalesce(rp.completed,t.state='completed' AND NOT t.needs_review) AS completed,
           coalesce(rp.needs_review,t.needs_review) AS needs_review
      FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
      JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
      LEFT JOIN route_task_progress() rp
        ON (rp.user_id,rp.goal_id,rp.task_id)=(l.user_id,l.goal_id,l.task_id)
       AND EXISTS (SELECT FROM s1_rollout WHERE user_id=:uid)
     WHERE l.user_id=:uid AND g.state='active' AND g.deleted_at IS NULL
       AND NOT l.skipped AND NOT l.removed
"""

# Return only public task ids. Labels and estimates are snapshots, even for a historical plan.
_PLAN = f"""
    WITH progress AS (
        SELECT task_id,bool_and(completed) AS completed FROM ({ACTIVE_TASKS}) a GROUP BY task_id
    )
    SELECT p.*, coalesce((
        SELECT jsonb_agg((to_jsonb(e)-'user_id'-'plan_id') || jsonb_build_object(
                         'task_id',t.public_id,'completed',
                         CASE WHEN p.status<>'current' THEN e.completed
                              WHEN e.recommendation_id IS NULL THEN
                                coalesce(s.completed,t.state='completed' AND NOT t.needs_review)
                              ELSE EXISTS (SELECT FROM study_records r WHERE r.user_id=e.user_id
                                AND r.deleted_at IS NULL AND r.recommendation_id=e.recommendation_id AND r.result='completed')
                         END)
                         ORDER BY e.change='unplaced',e.day,e.start_min,e.list_order,e.task_id,e.recommendation_id)
        FROM plan_entries e JOIN tasks t ON (t.user_id,t.id)=(e.user_id,e.task_id)
        LEFT JOIN progress s ON s.task_id=e.task_id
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


def live_plans(db: Connection, ctx: Context) -> dict[date, Plan]:
    """All current and future confirmed plans for this learner, never another user's candidates."""
    rows = db.execute(
        text(_PLAN + " AND p.week_start>=:monday AND p.status='current' ORDER BY p.week_start"),
        {"uid": ctx.uid, "monday": ctx.monday},
    ).mappings()
    return {row["week_start"]: Plan.model_validate(row) for row in rows}


def load_rules(db: Connection, ctx: Context, week: date | None = None) -> list[Rule]:
    where = ""
    if week:
        where = """AND week_start<=:week AND (scope='future'
                   OR coalesce(end_date,week_start+6)>=:week)"""
    rows = db.execute(
        text(
            "SELECT * FROM time_rules WHERE user_id=:uid "
            + where
            + " ORDER BY version,week_start,id"
        ),
        {"uid": ctx.uid, "week": week},
    ).mappings()
    return [Rule.model_validate(dict(r, timezone=str(ctx.now.tzinfo))) for r in rows]


def expand(rules: list[Rule], week: date) -> Availability:
    """Resolve each local date once. Temporary overlays never change the recurring rule."""
    active = [r for r in rules if r.first <= week + timedelta(days=6) and r.last >= week]
    allowed: list[Slot] = []
    cancelled: list[Slot] = []
    daily = [0] * 7
    used: set[UUID] = set()
    modes: set[Mode] = set()
    weekly = None
    for i in range(7):
        day = week + timedelta(days=i)
        applicable = [r for r in active if r.first <= day <= r.last]
        # Later effective dates delimit recurring templates. A subsequent explicit
        # save for this week can replace a copied week or a temporary budget.
        bases = [r for r in applicable if r.operation == "replace"]
        recurring = max(
            (r for r in bases if r.scope == "future"),
            key=lambda r: (r.first, r.version),
            default=None,
        )
        base = max(
            (r for r in bases if r.scope != "future" or r is recurring),
            key=lambda r: r.version,
            default=None,
        )
        if base:
            used.add(base.id)
            modes.add(base.mode)
            if base.daily_min is not None:
                daily[i] = base.daily_min[i]
            elif base.weekly_min is not None:
                weekly = base.weekly_min
            else:
                allowed.extend(s for s in base.slots if s.weekday == i + 1)
        for r in applicable:
            if r.operation == "replace":
                continue
            # A replacement contains its own complete time source. Do not apply
            # older cancellations a second time to a copied week or a budget.
            if (
                base
                and (base.mode != "slots" or base.scope != "future")
                and r.version < base.version
            ):
                continue
            used.add(r.id)
            cells = [s for s in r.slots if s.weekday == i + 1]
            if cells:
                modes.add("slots")
                (cancelled if r.operation == "cancel" else allowed).extend(cells)
    if len(modes) > 1:
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "同一周不能混用时段、日预算和周预算，请按完整周切换或先移除例外。",
        )
    mode: Mode = next(iter(modes)) if modes else "slots"
    slots = merged(allowed, cancelled)
    available = sum(s.end_min - s.start_min for s in slots)
    if mode == "daily":
        available = sum(daily)
    elif weekly is not None:
        available = weekly
    return Availability(
        mode=mode,
        daily_min=daily if mode == "daily" else None,
        weekly_min=weekly,
        rule_items=[r for r in active if r.id in used],
        rules=merged(allowed),
        cancelled=merged(cancelled),
        slots=slots,
        available_min=available,
        cap_min=available * 4 // 5,
    )


def weekly_excess(times: Availability, scheduled_min: int) -> int:
    return max(0, scheduled_min - times.cap_min)


def current_conflicts(plan: Plan | None, times: Availability, now: int) -> list[str]:
    if not plan:
        return []
    problems = []
    if excess := weekly_excess(times, plan.scheduled_min):
        problems.append(f"原计划超过本周安排上限 {excess} 分钟。")
    spent = [0] * 7
    for item in plan.items:
        if not item.placed:
            continue
        if item.day and times.daily_min is not None:
            spent[item.day.weekday()] += item.minutes
        if item.completed:
            continue
        name = ("已锁定的" if item.locked else "") + "「" + item.title + "」"
        begin = item.start
        if plan.mode != times.mode:
            problems.append(name + "的安排方式已变，请重新预览。")
        elif begin is not None:
            if not any(
                s.span[0] <= begin and begin + item.minutes <= s.span[1] for s in times.slots
            ):
                problems.append(name + "不在可用时段内。")
            elif begin < now and now < DAY * 7:
                problems.append(name + "的原定开始时间已过。")
        elif item.day and item.day.weekday() < now // DAY < 7:
            problems.append(name + "的原定日期已过。")
    if times.daily_min is not None:
        for index, (used, limit) in enumerate(zip(spent, times.daily_min, strict=True)):
            if used > limit:
                problems.append(
                    f"周{'一二三四五六日'[index]}原计划超出日预算 {used - limit} 分钟。"
                )
    return problems


def read_calendar(db: Connection, ctx: Context, week: date) -> Calendar:
    ctx.check_week(week)
    times = expand(load_rules(db, ctx, week), week)
    today = ctx.now.date()
    now = ctx.minute(week)
    versions = read_versions(db, ctx, week, "current")
    current = versions[0] if versions else None
    active = db.execute(
        text(f"""
        SELECT count(DISTINCT task_id) FROM ({ACTIVE_TASKS}) a
         WHERE NOT completed AND NOT needs_review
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
        **times.model_dump(),
        current=current,
        conflicts=current_conflicts(current, times, now),
        active_tasks=active,
    )
