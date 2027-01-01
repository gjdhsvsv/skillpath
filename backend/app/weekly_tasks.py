"""Build one scheduling input per activity and explain the resulting differences."""

from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import timedelta
from uuid import UUID

from sqlalchemy import Connection, text

from app.http import Problem
from app.route_planner import reviewed_chapters
from app.s1 import enabled, member
from app.scheduler import Schedule, Task, schedule, schedule_list
from app.study_options import options
from app.week import (
    ACTIVE_TASKS,
    DAY,
    Calendar,
    Context,
    Entry,
    Mode,
    Plan,
    Review,
    expand,
    load_rules,
    weekly_excess,
)
from app.writes import fingerprint

# A reservation is shared by task, but a prerequisite is satisfied per goal.
# Join both unfinished endpoints within that goal *before* merging task ids.
# A split chapter can leave a copied global task_link. Prefer the goal's own
# route edges and use the legacy links only for unmapped endpoints.
_REMAINING_EDGES = f"""
    WITH pending AS (
        SELECT p.goal_id,p.task_id,n.id AS node_id
          FROM ({ACTIVE_TASKS}) p
          LEFT JOIN route_nodes n ON n.user_id=:uid AND n.goal_id=p.goal_id
                                 AND n.task_id=p.task_id
         WHERE NOT p.completed AND (n.id IS NULL OR NOT (n.skipped OR n.removed))
    )
    SELECT a.task_id AS before_id,b.task_id AS after_id
      FROM route_edges e
      JOIN pending a ON a.goal_id=e.goal_id AND a.node_id=e.before_id
      JOIN pending b ON b.goal_id=e.goal_id AND b.node_id=e.after_id
     WHERE e.user_id=:uid
    UNION
    SELECT t.before_id,t.after_id FROM task_links t
      JOIN pending a ON a.task_id=t.before_id
      JOIN pending b ON b.task_id=t.after_id AND b.goal_id=a.goal_id
     WHERE t.user_id=:uid AND (a.node_id IS NULL OR b.node_id IS NULL)
     ORDER BY before_id,after_id
"""


@dataclass
class Activity:
    db_id: int
    task: Task
    title: str
    goals: list[str]
    blocked: str | None
    required_later: bool
    priority: int = 3
    review_of: str | None = None
    optional: bool = False
    retired: bool = False


def _rank(entry: Entry | None, mode: Mode) -> int | None:
    if not entry or not entry.placed:
        return None
    if mode == "slots":
        return entry.start
    if entry.list_order is None or (mode == "daily") != bool(entry.day):
        return None
    return (entry.day.weekday() * DAY if entry.day else 0) + entry.list_order - 1


def reservation_problem(estimate: int | None, reserved: int) -> str | None:
    """A reservation can cover a shorter estimate, never unknown or extra work."""
    if estimate is None or estimate <= 0:
        return "需要补充剩余估时"
    if estimate > reserved:
        return f"最新估时为 {estimate} 分钟，超过原安排的 {reserved} 分钟"
    return None


def week_tasks(db: Connection, ctx: Context, cal: Calendar) -> dict[str, Activity]:
    params = {"uid": ctx.uid, "week": cal.week_start, "monday": ctx.monday, "today": cal.today}
    pilot = member(db, ctx.uid)
    params["pilot"] = pilot
    extension = enabled(db, ctx.uid, "s6_extension")
    params["extension"] = extension
    # Never assign the same pending activity twice across live weeks. Earlier scheduled
    # prerequisites count for ordering only, never as completed learning records.
    reservations = db.execute(
        text("""
        SELECT e.task_id,e.recommendation_id,p.week_start,e.day,e.start_min,e.minutes,p.mode,
               p.scheduled_min,sum(e.minutes) OVER (PARTITION BY p.id,e.day) AS day_total
        FROM plan_entries e
        JOIN weekly_plans p ON (p.user_id,p.id)=(e.user_id,e.plan_id)
        WHERE p.user_id=:uid AND p.status='current' AND p.week_start>=:monday
          AND p.week_start<>:week AND e.change<>'unplaced'
        ORDER BY p.week_start,e.day,e.start_min,e.list_order
        """),
        params,
    ).all()
    elsewhere = {r.task_id: r for r in reservations if r.recommendation_id is None}
    reviews_elsewhere = {r.recommendation_id for r in reservations if r.recommendation_id}
    previous = {e.key: e for e in cal.current.items} if cal.current else {}
    # The same goal can have many tasks. Compute lag and study recency before joining it.
    rows = db.execute(
        text(f"""
        WITH projected AS ({ACTIVE_TASKS}), combined AS (
            SELECT task_id,bool_and(completed) AS completed,
                   bool_or(needs_review) AND bool_and(completed OR needs_review) AS needs_review
            FROM projected GROUP BY task_id
        ), lag AS (
            SELECT l.goal_id, SUM(e.minutes) AS due_min,
                   SUM(e.minutes) FILTER (WHERE NOT l.completed) AS late_min
            FROM weekly_plans p JOIN plan_entries e ON (e.user_id,e.plan_id)=(p.user_id,p.id)
            JOIN projected l ON l.task_id=e.task_id
            WHERE p.user_id=:uid AND p.status='current' AND p.week_start=:week AND e.day<:today
              AND e.recommendation_id IS NULL AND NOT l.needs_review
            GROUP BY l.goal_id
        ), recent AS (
            SELECT l.goal_id,max(r.local_day) AS last_day FROM study_records r
            JOIN task_goals l ON (l.user_id,l.task_id)=(r.user_id,r.task_id)
            WHERE r.user_id=:uid AND r.deleted_at IS NULL AND r.local_day<=:today
              AND NOT :extension AND NOT l.skipped GROUP BY l.goal_id
            UNION ALL
            SELECT rg.goal_id,max(r.local_day) FROM study_records r
            JOIN record_goals rg ON (rg.user_id,rg.record_id)=(r.user_id,r.id)
            WHERE :extension AND r.user_id=:uid AND r.deleted_at IS NULL AND r.local_day<=:today
            GROUP BY rg.goal_id
        ), latest AS (
            SELECT DISTINCT ON (task_id) task_id,item_code,result,remaining_min
            FROM study_records WHERE user_id=:uid AND deleted_at IS NULL AND recommendation_id IS NULL
              AND source='session'
            ORDER BY task_id,occurred_at DESC,id DESC
        )
        SELECT t.id,t.public_id,t.title,t.item_code,t.topic_code,t.completion_rule,c.needs_review,
               CASE WHEN c.completed THEN 'completed' ELSE 'pending' END AS state,
               CASE WHEN :pilot AND r.task_id IS NOT NULL THEN
                       CASE WHEN t.topic_code IS NULL OR t.item_code=r.item_code
                            THEN coalesce(r.remaining_min,0) ELSE 0 END
                    WHEN r.result IS NULL THEN t.estimated_min
                    WHEN r.result='partial' AND (t.topic_code IS NULL OR t.item_code=r.item_code)
                    THEN coalesce(r.remaining_min,0) ELSE 0 END AS estimated_min,
               g.title AS goal,g.priority,g.deadline,g.route_options,l.ordinal,
               lag.due_min,lag.late_min,recent.last_day
        FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        JOIN combined c ON c.task_id=t.id
        LEFT JOIN lag ON lag.goal_id=g.id LEFT JOIN recent ON recent.goal_id=g.id
        LEFT JOIN latest r ON r.task_id=t.id
        WHERE l.user_id=:uid AND g.state='active' AND g.deleted_at IS NULL AND NOT l.skipped
          AND (NOT :extension OR NOT l.removed) ORDER BY t.id,g.id
    """),
        params,
    )
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.id].append(row)
    parents = defaultdict(list)
    edges = (
        _REMAINING_EDGES
        if extension
        else ("SELECT before_id,after_id FROM task_links WHERE user_id=:uid ORDER BY before_id")
    )
    for parent, child in db.execute(text(edges), params):
        if child in grouped and parent in grouped:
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
    chapters = reviewed_chapters(
        db,
        ctx.uid,
        item_ids=[links[0].item_code for links in grouped.values() if links[0].item_code],
    )
    # A reservation is useful only if the whole unfinished chain still fits in time.
    # Traverse earlier weeks in execution order so a missed ancestor propagates once.
    ready = {tid for tid, links in grouped.items() if links[0].state == "completed"}
    prior_times = {}
    prior_problems: dict[int, str] = {}
    for other in elsewhere.values():
        if other.week_start >= cal.week_start:
            break
        tid = other.task_id
        if tid in ready or tid not in grouped:
            continue
        if not ready.issuperset(parents[tid]):
            # Point later weeks at the first reservation that needs attention.
            for parent in parents[tid]:
                if parent in prior_problems:
                    prior_problems[tid] = prior_problems[parent]
                    break
            continue
        earlier = grouped[tid][0]
        if earlier.needs_review:
            prior_problems[tid] = f"前置「{earlier.title}」的完成依据待核对"
            continue
        if problem := reservation_problem(earlier.estimated_min, other.minutes):
            prior_problems[tid] = (
                f"前置「{earlier.title}」{problem}，请先重排前周计划（{other.week_start} 起）"
            )
            continue
        chapter = chapters.get((earlier.item_code, earlier.topic_code))
        if earlier.topic_code is not None and (
            not chapter
            or chapter.guidance != earlier.completion_rule
            or not chapter.serves(g.route_options for g in grouped[tid])
        ):
            continue
        if other.week_start not in prior_times:
            prior_times[other.week_start] = expand(
                load_rules(db, ctx, other.week_start), other.week_start
            )
        times = prior_times[other.week_start]
        if other.mode != times.mode:
            continue
        if excess := weekly_excess(times, other.scheduled_min):
            prior_problems[tid] = (
                f"前置「{earlier.title}」所在周超出安排上限 {excess} 分钟，"
                f"请先重排前周计划（{other.week_start} 起）"
            )
            continue
        if other.start_min is not None:
            start = other.day.weekday() * DAY + other.start_min
            if start >= ctx.minute(other.week_start) and any(
                s.span[0] <= start and start + other.minutes <= s.span[1] for s in times.slots
            ):
                ready.add(tid)
        elif other.day is None or (
            other.day >= cal.today
            and times.daily_min
            and other.day_total <= times.daily_min[other.day.weekday()]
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
            if grouped[parent][0].needs_review:
                blocked = f"前置「{grouped[parent][0].title}」的完成依据待核对"
            if parent in elsewhere and grouped[parent][0].state != "completed":
                other = elsewhere[parent]
                if other.week_start > cal.week_start:
                    blocked = "前置已安排在后续周"
                    continue
                if parent not in ready:
                    blocked = prior_problems.get(
                        parent,
                        f"前置「{grouped[parent][0].title}」或其依赖已失效，请先调整前面的周",
                    )
            else:
                before.append(str(grouped[parent][0].public_id))
        chapter = chapters.get((row.item_code, row.topic_code))
        if row.needs_review:
            blocked = "完成依据已变化，请先核对学习进度"
        available = row.topic_code is None or bool(
            chapter
            and chapter.guidance == row.completion_rule
            and chapter.serves(g.route_options for g in links)
        )
        due = min((g.deadline for g in links if g.deadline), default=None)
        scores = []
        for g in links:
            urgency = min(1, max(0, 1 - (g.deadline - cal.today).days / 14)) if g.deadline else 0
            lag = (g.late_min or 0) / g.due_min if g.due_min else 0
            gap = min(1, (cal.today - g.last_day).days / 14) if g.last_day else 0
            scores.append(8.75 * (g.priority - 1) + 30 * urgency + 20 * lag + 15 * gap)
        task = Task(
            key=key,
            minutes=original.minutes
            if original and original.placed and done
            else row.estimated_min,
            after=tuple(before),
            completed=done,
            locked=locked,
            former=_rank(original, cal.mode),
            score=max(scores),
            order=min(g.ordinal for g in links),
            due=((due - cal.week_start).days + 1) * DAY if due else None,
            available=available and not blocked,
        )
        result[key] = Activity(
            tid,
            task,
            row.title,
            [g.goal for g in links],
            blocked,
            tid in required_later,
            max(g.priority for g in links),
        )
    accepted = dict(
        db.execute(
            text("""
        SELECT d.id,d.chosen_action IS NOT NULL FROM difficulties d
        WHERE d.user_id=:uid AND d.state='open' AND NOT EXISTS (
            SELECT FROM study_records r WHERE r.user_id=d.user_id AND r.session_id=d.session_id
              AND r.deleted_at IS NOT NULL)
    """),
            params,
        )
        .tuples()
        .all()
    )
    # Only an explicit calendar selection may add a review for an enrolled
    # learner. Accepting advice, on its own, never requests a reservation.
    review_options = options(db, ctx.uid, include_optional=True) if accepted else []
    for item in review_options:
        rid = item.recommendation_id
        main = result.get(str(item.task_id))
        if (
            not main
            or not main.task.available
            or not rid
            or rid not in accepted
            or rid in reviews_elsewhere
            or item.estimated_min is None
        ):
            continue
        key = str(rid)
        former = previous.get(key)
        locked = bool(former and former.locked)
        optional = not former and (pilot or not accepted[rid])
        if optional:
            cal.reviews.append(
                Review(
                    task_id=item.task_id,
                    recommendation_id=rid,
                    title=item.title,
                    estimated_min=item.estimated_min,
                )
            )
        task = Task(
            key=key,
            minutes=item.estimated_min,
            locked=locked,
            former=_rank(former, cal.mode),
            score=main.task.score + 1,
            order=main.task.order,
            due=main.task.due,
        )
        result[key] = Activity(
            main.db_id,
            task,
            item.title,
            main.goals,
            None,
            False,
            main.priority,
            str(item.task_id),
            optional,
        )
    # Completed snapshots survive changes in goal membership and resolved reviews.
    # An unavailable locked entry needs an explicit unlock before it can leave.
    missing = [e for k, e in previous.items() if k not in result and e.placed]
    if missing:
        ids = dict(
            db.execute(text("SELECT public_id,id FROM tasks WHERE user_id=:uid"), params)
            .tuples()
            .all()
        )
        for old in missing:
            task = Task(
                old.key,
                old.minutes,
                completed=old.completed,
                locked=old.locked,
                former=_rank(old, cal.mode),
                available=False,
            )
            result[old.key] = Activity(
                ids[old.task_id],
                task,
                old.title,
                old.goal_titles,
                "补学已结束或暂不可用" if old.recommendation_id else "目标已暂停、移除或任务已跳过",
                False,
                old.priority or 3,
                str(old.task_id) if old.recommendation_id else None,
                retired=True,
            )
    return result


def basis(cal: Calendar, work: dict[str, Activity]) -> str:
    # Catch effective input changes even if a publication was withdrawn independently.
    return fingerprint(
        {
            "today": cal.today.isoformat(),
            "mode": cal.mode,
            "daily": cal.daily_min,
            "weekly": cal.weekly_min,
            "slots": [s.model_dump() for s in cal.slots],
            "tasks": [asdict(a) for a in work.values()],
        }
    )


def _entry(activity: Activity, cal: Calendar, result: Schedule, old: Entry | None) -> Entry:
    task = activity.task
    rank = result.starts.get(task.key)
    day, minute, order = None, None, None
    if rank is not None:
        if cal.mode != "weekly":
            day = cal.week_start + timedelta(days=rank // DAY)
        if cal.mode == "slots":
            minute = rank % DAY
        else:
            order = (rank % DAY if cal.mode == "daily" else rank) + 1
    risk = None
    if not task.completed and task.due is not None:
        due = cal.week_start + timedelta(days=task.due // DAY - 1)
        if rank is None:
            risk = f"目标截止日为 {due}，请核对后续时间。"
        elif day is None and due < max(cal.week_start, cal.today):
            risk = f"已晚于目标截止日 {due}，请核对期限。"
        elif day is None and (cal.week_start + timedelta(days=6)) > due:
            risk = f"周清单未指定日期，请留意目标截止日 {due}。"
        elif day and day > due:
            risk = f"预计晚于目标截止日 {due}。"
    if rank is None:
        change = "unplaced"
        reason = activity.blocked or result.waiting[task.key]
        if task.due is None:
            risk = "未设置截止日，可留待后续安排。"
    else:
        if not old or not old.placed:
            change = "added"
        elif (day, minute, order) == (old.day, old.start_min, old.list_order):
            change = "retained"
        else:
            change = "moved"
        if task.completed:
            reason = "已完成，保留原安排"
        elif task.locked:
            reason = "已锁定，保留原位置"
        elif task.key in result.swapped:
            reason = "调整长短任务的位置，给锁定任务的前置留出连续时间"
        elif change == "retained":
            reason = "原安排仍可用"
        elif activity.review_of:
            reason = "按已选择的补学建议独立安排，原练习仍需完成"
        elif change == "moved":
            reason = "按当前时间、优先级与前置顺序调整"
        else:
            reason = "按前置顺序和可用时间安排"
    if old and old.placed and old.minutes != task.minutes and task.minutes > 0:
        reason = f"原计划 {old.minutes} 分钟，按最新估时调整为 {task.minutes} 分钟。" + reason
    if old and old.locked and not task.locked:
        reason = "已解除锁定，" + reason
    return Entry(
        task_id=UUID(activity.review_of or task.key),
        recommendation_id=UUID(task.key) if activity.review_of else None,
        priority=activity.priority,
        title=activity.title,
        goal_titles=activity.goals,
        day=day,
        start_min=minute,
        list_order=order,
        old_day=old.day if old else None,
        old_start_min=old.start_min if old else None,
        old_list_order=old.list_order if old else None,
        minutes=task.minutes,
        completed=task.completed,
        locked=task.locked,
        change=change,
        reason=reason,
        deadline_impact=risk,
    )


def propose(
    cal: Calendar,
    work: dict[str, Activity],
    locks: dict[str, bool],
    reviews: set[str],
    restore: Plan | None,
    reorder: bool,
) -> tuple[Schedule, list[Entry], str]:
    previous = {e.key: e for e in cal.current.items} if cal.current else {}
    reference = {e.key: e for e in restore.items} if restore else previous
    for key in locks:
        old = previous.get(key)
        if not old or not old.placed or old.completed or key not in work:
            raise Problem(409, "PLAN_STALE", "只能修改当前计划中尚未完成的已排任务。")
    if any(
        key not in work or not work[key].review_of or not work[key].task.available
        for key in reviews
    ):
        raise Problem(409, "PLAN_STALE", "这份补学建议已失效，请刷新后核对。")
    changed = any(
        old.priority is not None and old.priority != work[k].priority
        for k, old in previous.items()
        if k in work
    )
    actions = []
    if restore:
        actions.append(f"参考第 {restore.version_no} 版恢复")
    if locks:
        actions.append("调整锁定")
    if reorder or changed:
        actions.append("按目标优先级重排")
    selected: dict[str, Activity] = {}
    carried: list[Entry] = []
    conflicts = []
    reserved = 0
    limits = list(cal.daily_min) if cal.daily_min is not None else [cal.available_min]
    for key, activity in work.items():
        if activity.optional and key not in reviews and key not in reference:
            continue
        old = previous.get(key)
        t = activity.task
        locked = locks.get(key, t.locked)
        if locked and old:
            if (
                not t.completed
                and t.available
                and (problem := reservation_problem(t.minutes, old.minutes))
            ):
                conflicts.append(f"「{activity.title}」{problem}，请核对估时或解锁后重排。")
            t = replace(t, minutes=old.minutes)
        if activity.retired and not t.completed and not locked:
            if "移除已停任务" not in actions:
                actions.append("移除已停任务")
            continue
        if activity.review_of and not old and "选入补学" not in actions:
            actions.append("选入补学")
        if t.completed or locked:
            if old and old.placed and t.former is None:
                # A completed timed snapshot keeps its real position when a list
                # replaces slots. An incompatible lock can only be changed by its owner.
                carried.append(
                    old.model_copy(
                        update={
                            "change": "retained",
                            "old_day": old.day,
                            "old_start_min": old.start_min,
                            "old_list_order": old.list_order,
                            "locked": locked,
                            "reason": "已完成，保留原安排"
                            if t.completed
                            else "原位置仍锁定，无法更改安排方式",
                        }
                    )
                )
                reserved += old.minutes
                if cal.mode == "daily" and old.day:
                    limits[old.day.weekday()] -= old.minutes
                if not t.completed:
                    conflicts.append(
                        f"「{old.title}」锁定在原来的安排方式，请先解除锁定或恢复原作息。"
                    )
                t = replace(t, completed=True, locked=False)
            else:
                t = replace(t, locked=locked)
        else:
            former = _rank(reference.get(key), cal.mode)
            if (reorder or changed) and not restore:
                former = None
            t = replace(t, locked=False, former=former)
        selected[key] = replace(activity, task=t)
    tasks = [a.task for a in selected.values()]
    if reserved > cal.cap_min:
        conflicts.append(f"保留项超出本周预算 {reserved - cal.cap_min} 分钟，请调整预算。")
    try:
        if cal.mode == "slots":
            result = schedule(
                tasks, [slot.span for slot in cal.slots], cal.now_min, reserved=reserved
            )
        else:
            first = max(0, (cal.today - cal.week_start).days) if cal.mode == "daily" else 0
            result = schedule_list(tasks, limits, cal.cap_min - reserved, first)
    except ValueError:
        raise Problem(409, "PLAN_CONFLICT", "学习任务的时间或前置关系异常，请检查路线。") from None
    if cal.current and result.strategy == "initial":
        result.strategy = "week"
    result.conflicts.extend(conflicts)
    for key, activity in selected.items():
        if activity.required_later and not activity.task.completed and key not in result.starts:
            result.conflicts.append(
                f"后续周的任务依赖「{activity.title}」，请保留前置时段或先调整后续周。"
            )
        result.conflicts = [
            msg.replace(key, "「" + activity.title + "」") for msg in result.conflicts
        ]
    items = carried + [
        _entry(a, cal, result, previous.get(k))
        for k, a in selected.items()
        if not a.task.completed or a.task.former is not None
    ]
    source = "、".join(actions) or ("重新安排" if cal.current else "首次排程")
    return result, items, source
