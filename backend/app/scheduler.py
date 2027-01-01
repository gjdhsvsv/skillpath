"""Pure weekly scheduling in half-open minute intervals from Monday 00:00."""

from dataclasses import dataclass, replace
from graphlib import CycleError, TopologicalSorter
from itertools import pairwise

DAY = 24 * 60
WEEK = 7 * DAY


@dataclass(frozen=True)
class Task:
    key: str
    minutes: int
    after: tuple[str, ...] = ()
    completed: bool = False
    locked: bool = False
    former: int | None = None
    score: float = 0
    order: int = 0
    due: int | None = None
    available: bool = True


@dataclass
class Schedule:
    starts: dict[str, int]
    waiting: dict[str, str]
    conflicts: list[str]
    strategy: str
    swapped: tuple[str, ...] = ()


def _index(tasks: list[Task]) -> dict[str, Task]:
    """Keep a single snapshot per key, in dependency order."""
    by_key: dict[str, Task] = {}
    for task in sorted(tasks, key=lambda t: t.key):
        previous = by_key.get(task.key)
        if previous is not None:
            if replace(task, score=previous.score) != previous:
                raise ValueError(f"任务 {task.key} 有不同的排程信息")
            if previous.score >= task.score:
                continue
        by_key[task.key] = task
    for task in by_key.values():
        for parent in task.after:
            if parent not in by_key:
                raise ValueError(f"任务 {task.key} 引用的前置 {parent} 不存在")
    graph = TopologicalSorter({k: t.after for k, t in by_key.items()})
    try:
        return {k: by_key[k] for k in graph.static_order()}
    except CycleError as exc:
        raise ValueError("任务前置成环 " + " → ".join(exc.args[1])) from exc


def _gaps(slots, tasks, starts):
    """Subtract reservations, including completed snapshots still inside a slot."""
    busy = sorted((s, s + tasks[k].minutes) for k, s in starts.items())
    for start, end in slots:
        for left, right in busy:
            if left >= end:
                break
            if start < left:
                yield start, left
            start = max(start, right)
        if start < end:
            yield start, end


def _issue(task: Task) -> str | None:
    if task.minutes <= 0:
        return "请补全有效的预计时长"
    if not task.completed and not task.available:
        return "学习材料已不可用"
    return None


def _affected(tasks, slots, protected):
    """Free changed tasks, affected successors and the prerequisites they need."""
    changed = set()
    occupied = []
    for t in tasks.values():
        if t.former is None:
            if not t.completed:
                changed.add(t.key)
            continue
        end = t.former + t.minutes
        if t.key not in protected and (
            _issue(t) or not any(a <= t.former and end <= b for a, b in slots)
        ):
            changed.add(t.key)
        for start, stop, key in occupied:
            if t.former < stop and start < end:
                changed.update((key, t.key))
        occupied.append((t.former, end, t.key))
        if not t.completed:
            for key in t.after:
                p = tasks[key]
                if not p.completed and p.former is not None and p.former + p.minutes > t.former:
                    changed.update((key, t.key))

    changed.difference_update(protected)
    for t in tasks.values():
        if not t.completed and t.key not in protected and changed.intersection(t.after):
            changed.add(t.key)
    for t in reversed(tasks.values()):
        if t.key in changed:
            changed.update(k for k in t.after if not tasks[k].completed and k not in protected)
    return changed


def _limits(tasks, slots, fixed):
    """Work backwards from reservations, allowing time for intermediate tasks."""
    latest = {}
    required = set()
    gaps = list(_gaps(slots, tasks, fixed))
    for t in reversed(tasks.values()):
        if t.completed:
            continue
        if t.locked or t.key in required:
            required.update(t.after)
        if t.key in fixed:
            limit = fixed[t.key]
        elif t.key in latest:
            limit = max(
                (
                    min(b, latest[t.key]) - t.minutes
                    for a, b in gaps
                    if a + t.minutes <= min(b, latest[t.key])
                ),
                default=0,
            )
        else:
            continue
        for key in t.after:
            latest[key] = min(limit, latest.get(key, WEEK))
    return latest, required


def _swap(task, starts, fixed, position):
    # Try one displacement at a time. No trial mutates the original reservations.
    for key in sorted(starts.keys() - fixed.keys(), key=lambda k: (starts[k], k)):
        trial = starts.copy()
        del trial[key]
        start = position(task.key, trial, False)
        if start is None:
            continue
        trial[task.key] = start
        moved = position(key, trial, False)
        if moved is not None:
            starts[key] = moved
            return start, (key, task.key)
    return None, ()


def _attempt(tasks, slots, cap, fixed, strategy) -> Schedule:
    starts = fixed.copy()
    result = Schedule(starts, {}, [], strategy)
    remaining = cap - sum(tasks[k].minutes for k in fixed)
    latest, required = _limits(tasks, slots, fixed)

    def earliest(t, placed):
        return max(
            (
                placed[p] + tasks[p].minutes
                for p in t.after
                if p in placed and not tasks[p].completed
            ),
            default=0,
        )

    def position(key, placed, prefer_former=True):
        t = tasks[key]
        lower = earliest(t, placed)
        upper = latest.get(key, WEEK)
        # A displaced task may already have non-fixed successors in the plan.
        for child, start in placed.items():
            if key in tasks[child].after and not tasks[child].completed:
                upper = min(upper, start)
        first = None
        for a, b in _gaps(slots, tasks, placed):
            left, right = max(a, lower), min(b, upper) - t.minutes
            if left > right:
                continue
            if first is None:
                first = left
            if (
                prefer_former
                and t.former is not None
                and left <= t.former <= right
                and (t.due is None or t.former + t.minutes <= t.due or first + t.minutes > t.due)
            ):
                return t.former
        return first

    pending = sorted(
        (t for t in tasks.values() if not t.completed),
        key=lambda t: (
            # Verifying a reservation releases its successors without using more budget.
            t.key not in fixed,
            t.key not in required,
            -t.score,
            t.due is None,
            t.due,
            t.order,
            t.key,
        ),
    )
    processed = {t.key for t in tasks.values() if t.completed}
    failed = set()
    while pending:
        # Reconsider priorities immediately when a prerequisite unlocks a new task.
        t = next(t for t in pending if processed.issuperset(t.after))
        pending.remove(t)
        processed.add(t.key)
        reason = _issue(t)
        if not reason and failed.intersection(t.after):
            reason = "必要前置任务未排妥"
        if not reason and t.key in fixed:
            if earliest(t, starts) > starts[t.key]:
                reason = "必要前置任务无法在原定时间前完成"
        elif not reason:
            if t.minutes > remaining:
                reason = "本周剩余预算不足"
            else:
                start = position(t.key, starts)
                if start is None and t.key in required and not result.swapped:
                    start, result.swapped = _swap(t, starts, fixed, position)
                if start is None:
                    reason = (
                        "锁定前没有足够的连续时段" if t.key in required else "没有足够的连续时段"
                    )
                else:
                    starts[t.key] = start
                    remaining -= t.minutes
        if reason:
            failed.add(t.key)
            if t.key in fixed:
                result.conflicts.append(f"任务 {t.key} 的{reason}，请调整时段或锁定安排")
            else:
                if t.due is not None and t.due <= WEEK:
                    reason += "，有逾期风险"
                result.waiting[t.key] = reason
    return result


def schedule(
    tasks: list[Task], slots: list[tuple[int, int]], now: int = 0, *, reserved: int = 0
) -> Schedule:
    """Plan a single week using normalized daily slots and a full-week budget."""
    indexed = _index(tasks)
    slots = sorted(slots)
    if not 0 <= now <= WEEK:
        raise ValueError("当前分钟超出本周范围")
    previous_end = 0
    for start, end in slots:
        if not previous_end <= start < end <= WEEK or start // DAY != (end - 1) // DAY:
            raise ValueError("请提供本周内按天切分、互不重叠的有效时段")
        previous_end = end
    cap = sum(b - a for a, b in slots) * 4 // 5 - reserved
    future = [(max(a, now), b) for a, b in slots if b > now]
    former = {t.key: t.former for t in indexed.values() if t.former is not None}
    if not former and not any(t.locked and not t.completed for t in indexed.values()):
        return _attempt(indexed, future, cap, {}, "initial")

    protected = {}
    conflicts = []
    for t in indexed.values():
        if not (t.locked or t.completed):
            continue
        if t.former is None:
            if not t.completed:
                conflicts.append(f"锁定任务 {t.key} 缺少原计划位置，请核对锁定安排")
            continue
        protected[t.key] = t.former
        if issue := _issue(t):
            conflicts.append(f"原计划任务 {t.key} 无法核验，{issue}")
        if not t.completed and not any(
            a <= t.former and t.former + t.minutes <= b for a, b in future
        ):
            conflicts.append(f"锁定任务 {t.key} 的时段已过期或不可用，请调整时段或锁定安排")

    occupied = sorted((s, s + indexed[k].minutes, k) for k, s in protected.items())
    for (_, end, key), (start, _, other) in pairwise(occupied):
        if start < end:
            conflicts.append(f"已完成或锁定任务 {key} 与 {other} 时间重叠，请核对原计划")
    excess = sum(indexed[k].minutes for k in protected) - cap
    if excess > 0:
        conflicts.append(f"已完成和锁定任务超出本周预算 {excess} 分钟，请调整时段或锁定安排")
    if conflicts:
        waiting = {
            t.key: "请先处理原计划冲突"
            for t in indexed.values()
            if not t.completed and t.key not in protected
        }
        return Schedule(protected, waiting, conflicts, "local")

    affected = _affected(indexed, future, protected)
    fixed = {k: s for k, s in former.items() if k not in affected}
    local = None
    if sum(indexed[k].minutes for k in fixed) <= cap:
        local = _attempt(indexed, future, cap, fixed, "local")
        new_risk = any(
            not t.completed
            and not t.locked
            and t.due is not None
            and t.key in local.starts
            and local.starts[t.key] + t.minutes > t.due
            and (t.former is None or local.starts[t.key] > t.former)
            for t in indexed.values()
        )
        if not local.waiting and not local.conflicts and not new_risk:
            return local
    week = _attempt(indexed, future, cap, protected, "week")
    # A fresh greedy pass can lose a valid arrangement of locked prerequisites.
    if week.conflicts and local is not None and not local.conflicts:
        return local
    return week


def schedule_list(tasks: list[Task], limits: list[int], cap: int, first_day: int) -> Schedule:
    """One weekly list or seven daily lists. Positions are ranks, never clock times.

    A daily list has at most DAY one-minute entries. A week list has no date at all.
    Keep valid positions on the first pass, then reconsider movable entries together.
    """
    indexed = _index(tasks)
    daily = len(limits) == 7

    def bucket(rank: int) -> int:
        return rank // DAY if daily else 0

    def attempt(local: bool) -> Schedule:
        placed = {
            t.key: t.former
            for t in indexed.values()
            if t.former is not None and (t.locked or t.completed or local)
        }
        result = Schedule(placed, {}, [], "local" if local else "week")
        free = limits.copy()
        remaining = cap
        used = set(placed.values())
        if len(used) != len(placed):
            result.conflicts.append("清单位置重复，请调整锁定安排。")
        for key, rank in placed.items():
            t = indexed[key]
            day = bucket(rank)
            free[day] -= t.minutes
            remaining -= t.minutes
            if not t.completed and (day < first_day or _issue(t)):
                result.conflicts.append(f"任务 {key} 的原清单位置已过期或不可用，请核对锁定安排")
        if remaining < 0:
            result.conflicts.append(f"保留项超出本周预算 {-remaining} 分钟，请调整预算或锁定安排")
        if daily:
            for i, left in enumerate(free):
                if left < 0:
                    result.conflicts.append(
                        f"周{'一二三四五六日'[i]}保留项超出日预算 {-left} 分钟。"
                    )

        latest: dict[str, int] = {}
        for t in reversed(indexed.values()):
            if t.completed:
                continue
            bound = placed.get(t.key, latest.get(t.key))
            if bound is not None:
                for parent in t.after:
                    latest[parent] = min(bound - 1, latest.get(parent, WEEK))
        pending = sorted(
            (t for t in indexed.values() if not t.completed),
            key=lambda t: (
                t.key not in placed,
                latest.get(t.key, WEEK),
                -t.score,
                t.due is None,
                t.due,
                t.order,
                t.key,
            ),
        )
        processed = {t.key for t in indexed.values() if t.completed}
        failed: set[str] = set()
        while pending:
            t = next(t for t in pending if processed.issuperset(t.after))
            pending.remove(t)
            processed.add(t.key)
            lower = max(
                (placed[k] + 1 for k in t.after if k in placed and not indexed[k].completed),
                default=0,
            )
            reason = _issue(t)
            if failed.intersection(t.after):
                reason = "必要前置任务未排妥"
            if t.key in placed:
                if placed[t.key] < lower:
                    reason = "清单锁定位置之前无法排妥必要前置"
            elif not reason:
                if t.minutes > remaining:
                    reason = "本周剩余预算不足"
                else:
                    for i in range(first_day, len(free)):
                        if free[i] < t.minutes:
                            continue
                        rank = max(lower, i * DAY)
                        while rank in used:
                            rank += 1
                        if bucket(rank) != i or rank > latest.get(t.key, WEEK):
                            continue
                        placed[t.key] = rank
                        used.add(rank)
                        free[i] -= t.minutes
                        remaining -= t.minutes
                        break
                    else:
                        reason = (
                            "锁定项之前无法排下前置" if t.key in latest else "没有足够的单日预算"
                        )
            if reason:
                failed.add(t.key)
                if t.key in placed:
                    result.conflicts.append(f"任务 {t.key} 的{reason}，请核对锁定安排")
                else:
                    result.waiting[t.key] = reason
        return result

    if any(t.former is not None for t in indexed.values()):
        local = attempt(True)
        if not local.conflicts and not local.waiting:
            return local
        week = attempt(False)
        return local if week.conflicts and not local.conflicts else week
    return replace(attempt(False), strategy="initial")
