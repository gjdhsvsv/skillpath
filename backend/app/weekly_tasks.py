"""Build one scheduling input per activity and explain the resulting differences."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import Connection, text

from app.http import Problem
from app.route_planner import reviewed_chapters
from app.scheduler import Schedule, Task, schedule
from app.week import DAY, Calendar, Context, Entry, merged, rules_for
from app.writes import fingerprint


@dataclass
class Activity:
    db_id: int
    task: Task
    title: str
    goals: list[str]
    blocked: str | None
    required_later: bool


def week_tasks(db: Connection, ctx: Context, cal: Calendar) -> dict[str, Activity]:
    params = {"uid": ctx.uid, "week": cal.week_start, "monday": ctx.monday, "today": cal.today}
    # Never assign the same pending activity twice across live weeks. Earlier scheduled
    # prerequisites count for ordering only, never as completed learning records.
    elsewhere = {
        r.task_id: r
        for r in db.execute(
            text("""
        SELECT e.task_id,p.week_start,e.day,e.start_min,e.minutes FROM plan_entries e
        JOIN weekly_plans p ON (p.user_id,p.id)=(e.user_id,e.plan_id)
        WHERE p.user_id=:uid AND p.status='current' AND p.week_start>=:monday
          AND p.week_start<>:week AND e.day IS NOT NULL
        """),
            params,
        )
    }
    previous = {str(e.task_id): e for e in cal.current.items} if cal.current else {}
    # The same goal can have many tasks. Compute lag and study recency before joining it.
    rows = db.execute(
        text("""
        WITH lag AS (
            SELECT l.goal_id, SUM(e.minutes) AS due_min,
                   SUM(e.minutes) FILTER (WHERE t.state='pending') AS late_min
            FROM weekly_plans p JOIN plan_entries e ON (e.user_id,e.plan_id)=(p.user_id,p.id)
            JOIN task_goals l ON (l.user_id,l.task_id)=(e.user_id,e.task_id)
            JOIN tasks t ON (t.user_id,t.id)=(e.user_id,e.task_id)
            WHERE p.user_id=:uid AND p.status='current' AND p.week_start=:week AND e.day<:today
            GROUP BY l.goal_id
        ), recent AS (
            SELECT l.goal_id,max(r.local_day) AS last_day FROM study_records r
            JOIN task_goals l ON (l.user_id,l.task_id)=(r.user_id,r.task_id)
            WHERE r.user_id=:uid AND r.local_day<=:today GROUP BY l.goal_id
        )
        SELECT t.id,t.public_id,t.title,t.state,t.estimated_min,t.item_code,t.topic_code,t.completion_rule,
               g.title AS goal,g.importance,g.deadline,l.ordinal,g.template_code,
               lag.due_min,lag.late_min,recent.last_day
        FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        LEFT JOIN lag ON lag.goal_id=g.id LEFT JOIN recent ON recent.goal_id=g.id
        WHERE l.user_id=:uid AND g.state='active' ORDER BY t.id,g.id
    """),
        params,
    )
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.id].append(row)
    parents = defaultdict(list)
    for parent, child in db.execute(
        text("SELECT before_id,after_id FROM task_links WHERE user_id=:uid ORDER BY before_id"),
        params,
    ):
        parents[child].append(parent)
    required_later = {
        parent
        for child, deps in parents.items()
        if child in elsewhere
        and elsewhere[child].week_start > cal.week_start
        and child in grouped
        and grouped[child][0].state != "completed"
        for parent in deps
    }
    chapters = reviewed_chapters(db)
    # A reservation is useful only if the whole unfinished chain still fits in time.
    # Traverse earlier weeks in execution order so a missed ancestor propagates once.
    ready = {tid for tid, links in grouped.items() if links[0].state == "completed"}
    prior_slots = {}
    for other in sorted(elsewhere.values(), key=lambda e: (e.day, e.start_min)):
        if other.week_start >= cal.week_start:
            break
        tid = other.task_id
        if tid in ready or tid not in grouped or not ready.issuperset(parents[tid]):
            continue
        earlier = grouped[tid][0]
        chapter = chapters.get((earlier.item_code, earlier.topic_code))
        if earlier.template_code and (not chapter or chapter.guidance != earlier.completion_rule):
            continue
        if other.week_start not in prior_slots:
            prior_slots[other.week_start] = merged(*rules_for(db, ctx.uid, other.week_start))
        start = other.day.weekday() * DAY + other.start_min
        if start >= ctx.minute(other.week_start) and any(
            s.span[0] <= start and start + other.minutes <= s.span[1]
            for s in prior_slots[other.week_start]
        ):
            ready.add(tid)
    result = {}
    for tid, links in grouped.items():
        row = links[0]
        key = str(row.public_id)
        done = row.state == "completed"
        if tid in elsewhere and not done:
            continue
        original = previous.get(key)
        locked = bool(original and original.locked)
        before = []
        blocked = None
        for parent in parents[tid]:
            if parent not in grouped:
                raise Problem(409, "INVALID_REFERENCE", "路线缺少必要前置，请先检查学习目标。")
            if parent in elsewhere and grouped[parent][0].state != "completed":
                other = elsewhere[parent]
                if other.week_start > cal.week_start:
                    blocked = "前置已安排在后续周"
                    continue
                if parent not in ready:
                    blocked = f"前置「{grouped[parent][0].title}」或其依赖已失效，请先调整前面的周"
            else:
                before.append(str(grouped[parent][0].public_id))
        chapter = chapters.get((row.item_code, row.topic_code))
        available = row.template_code is None or bool(
            chapter and chapter.guidance == row.completion_rule
        )
        due = min((g.deadline for g in links if g.deadline), default=None)
        scores = []
        for g in links:
            urgency = min(1, max(0, 1 - (g.deadline - cal.today).days / 14)) if g.deadline else 0
            lag = (g.late_min or 0) / g.due_min if g.due_min else 0
            gap = min(1, (cal.today - g.last_day).days / 14) if g.last_day else 0
            scores.append(17.5 * g.importance + 30 * urgency + 20 * lag + 15 * gap)
        task = Task(
            key=key,
            minutes=original.minutes if original and (done or locked) else row.estimated_min,
            after=tuple(before),
            completed=done,
            locked=locked,
            former=original.start if original else None,
            score=max(scores),
            order=min(g.ordinal for g in links),
            due=((due - cal.week_start).days + 1) * DAY if due else None,
            available=available and not blocked,
        )
        result[key] = Activity(
            tid, task, row.title, [g.goal for g in links], blocked, tid in required_later
        )
    return result


def basis(cal: Calendar, work: dict[str, Activity]) -> str:
    # Catch effective input changes even if a publication was withdrawn independently.
    return fingerprint(
        {
            "today": cal.today.isoformat(),
            "slots": [s.model_dump() for s in cal.slots],
            "tasks": [asdict(a) for a in work.values()],
        }
    )


def _day(week: date, start: int | None) -> date | None:
    return None if start is None else week + timedelta(days=start // DAY)


def _entry(activity: Activity, week: date, result: Schedule) -> Entry:
    task = activity.task
    start = result.starts.get(task.key)
    end_day = _day(week, start)
    risk = None
    if not task.completed and task.due is not None:
        due = week + timedelta(days=task.due // DAY - 1)
        if start is None:
            risk = f"目标截止日为 {due}，请核对后续时间。"
        elif start + task.minutes > task.due:
            risk = f"预计晚于目标截止日 {due}。"
    if start is None:
        change = "unplaced"
        reason = activity.blocked or result.waiting[task.key]
        if task.due is None:
            risk = "未设置截止日，可留待后续安排。"
    else:
        change = "added" if task.former is None else "retained" if task.former == start else "moved"
        if task.completed:
            reason = "已完成，保留原安排"
        elif task.locked:
            reason = "已锁定，保留原时段"
        elif task.key in result.swapped:
            reason = "调整长短任务的位置，给锁定任务的前置留出连续时间"
        elif change == "retained":
            reason = "原安排仍可用"
        elif change == "moved":
            reason = "原时段或前置顺序有变化，移到可用时段"
        else:
            reason = "按前置顺序和可用时间安排"
    return Entry(
        task_id=UUID(task.key),
        title=activity.title,
        goal_titles=activity.goals,
        day=end_day,
        start_min=start % DAY if start is not None else None,
        old_day=_day(week, task.former),
        old_start_min=task.former % DAY if task.former is not None else None,
        minutes=task.minutes,
        completed=task.completed,
        locked=task.locked,
        change=change,
        reason=reason,
        deadline_impact=risk,
    )


def propose(cal: Calendar, work: dict[str, Activity]) -> tuple[Schedule, list[Entry]]:
    try:
        result = schedule(
            [a.task for a in work.values()], [slot.span for slot in cal.slots], cal.now_min
        )
    except ValueError:
        raise Problem(409, "PLAN_CONFLICT", "学习任务的时间或前置关系异常，请检查路线。") from None
    for key, activity in work.items():
        if activity.required_later and not activity.task.completed and key not in result.starts:
            result.conflicts.append(
                f"后续周的任务依赖「{activity.title}」，请保留前置时段或先调整后续周。"
            )
        result.conflicts = [
            msg.replace(key, "「" + activity.title + "」") for msg in result.conflicts
        ]
    items = [
        _entry(a, cal.week_start, result)
        for a in work.values()
        if not a.task.completed or a.task.former is not None
    ]
    return result, items
