"""Pure M3 scheduling checks with synthetic week minutes only."""

from dataclasses import replace
from random import Random

import pytest

from app.scheduler import Task, schedule

DAY = 1440
WEEK = 10080


def days(*lengths):
    return [(i * DAY, i * DAY + n) for i, n in enumerate(lengths) if n]


def test_d04_shared_task_once_then_cancel_tuesday():
    a, b = 35 + 15 + 15 / 14, 17.5 + 15 / 14
    tasks = [
        Task("T1", 30, score=a),
        Task("T2", 45, ("T1",), score=a),
        Task("T3", 45, ("T1",), locked=True, former=2 * DAY, score=b),
        Task("T4", 60, ("T2",), score=a),
        Task("T5", 60, ("T3",), score=b),
    ]
    full = days(60, 60, 60, 60, 60)
    original = schedule([*tasks, tasks[0]], full)
    assert original.starts == {t.key: i * DAY for i, t in enumerate(tasks)}
    assert not original.conflicts and not original.waiting

    current = [replace(t, former=original.starts[t.key], completed=t.key == "T1") for t in tasks]
    cancelled = days(60, 0, 60, 60, 60)
    plan = schedule(current, cancelled, now=DAY)
    assert plan.strategy == "week" and not plan.conflicts
    assert plan.starts == {"T1": 0, "T2": 3 * DAY, "T3": 2 * DAY, "T4": 4 * DAY}
    assert set(plan.waiting) == {"T5"} and "预算" in plan.waiting["T5"]
    used = sum(t.minutes for t in current if t.key in plan.starts)
    assert used == 180 and sum(b - a for a, b in cancelled) * 4 // 5 - used == 12
    assert schedule(current[::-1], cancelled[::-1], now=DAY) == plan


def test_local_preserves_unrelated_position_and_moves_successor():
    tasks = [
        Task("old", 30, former=0),
        Task("next", 30, ("old",), former=DAY),
        Task("unrelated", 30, former=DAY + 30),
    ]
    plan = schedule(tasks, days(0, 60, 60))
    assert plan.strategy == "local"
    assert plan.starts == {"old": DAY, "next": 2 * DAY, "unrelated": DAY + 30}
    assert not plan.waiting and not plan.conflicts


def test_new_deadline_risk_reopens_week_but_due_is_not_a_lock():
    saved = Task("saved", 20, former=DAY - 20)
    urgent = Task("urgent", 20, score=1, due=DAY)
    slots = [(DAY - 20, DAY), (DAY, DAY + 30)]
    plan = schedule([saved, urgent], slots)
    assert plan.strategy == "week"
    assert plan.starts == {"urgent": DAY - 20, "saved": DAY}
    assert not plan.conflicts
    late = schedule([urgent], slots, now=DAY)
    assert late.starts == {"urgent": DAY} and not late.conflicts
    assert "逾期" in schedule([urgent], []).waiting["urgent"]

    existing = schedule([saved, replace(urgent, former=DAY)], slots)
    assert existing.strategy == "local"
    assert existing.starts == {"saved": DAY - 20, "urgent": DAY}


def test_shared_activity_uses_the_highest_score_and_one_budget_entry():
    shared = Task("shared", 20, score=1)
    tasks = [shared, Task("other", 20, score=2), replace(shared, score=3)]
    result = schedule(tasks, days(50))
    assert result.starts == {"shared": 0, "other": 20}
    assert not result.waiting and not result.conflicts
    assert result == schedule(tasks[::-1], days(50))


def test_deadline_retry_keeps_confirmable_local_plan_if_week_breaks_lock():
    tasks = [
        Task("long", 60, former=0),
        Task("short1", 30, score=2),
        Task("short2", 30, score=1),
        Task("lock", 30, ("long", "short1", "short2"), locked=True, former=3 * DAY),
        Task("urgent", 15, due=DAY),
    ]
    plan = schedule(tasks, days(60, 30, 30, 30, 60))
    assert not plan.conflicts and not plan.waiting
    assert plan.starts == {
        "long": 0,
        "short1": DAY,
        "short2": 2 * DAY,
        "lock": 3 * DAY,
        "urgent": 4 * DAY,
    }


def test_priority_ties_and_newly_ready_task():
    tasks = [
        Task("last", 10),
        Task("c", 10, due=WEEK, order=1),
        Task("b", 10, due=WEEK),
        Task("a", 10, due=WEEK),
        Task("early", 10, due=DAY),
        Task("first", 10, score=1),
        Task("second", 10, ("first",), score=2),
    ]
    result = schedule(tasks, days(90))
    assert result.strategy == "initial"
    order = ["first", "second", "early", "a", "b", "c", "last"]
    assert result.starts == {key: i * 10 for i, key in enumerate(order)}
    assert result == schedule(tasks[::-1], days(90))


def test_history_does_not_use_this_weeks_budget_and_protected_union_counts_once():
    tasks = [
        Task("history", 90, completed=True, available=False),
        Task("done", 20, completed=True, locked=True, former=0, available=False),
        Task("future", 60, ("history", "done")),
    ]
    result = schedule(tasks, days(40, 60), now=DAY)
    assert result.starts == {"done": 0, "future": DAY}
    assert not result.waiting and not result.conflicts
    over = schedule(tasks, days(0, 20), now=DAY)
    assert over.starts == {"done": 0} and set(over.waiting) == {"future"}
    assert any("预算" in message and "4 分钟" in message for message in over.conflicts)


def test_half_open_daily_slots_now_floor_and_end_of_week():
    task = Task("x", 45)
    gaps = [(0, 30), (60, 90)]
    assert "连续" in schedule([task], gaps).waiting["x"]
    assert "连续" in schedule([task], [(DAY - 30, DAY), (DAY, DAY + 30)]).waiting["x"]
    slots = [(WEEK - 60, WEEK)]
    assert schedule([task], slots, WEEK - 45).starts == {"x": WEEK - 45}
    assert not schedule([task], slots, WEEK - 44).starts
    assert not schedule([task], slots, WEEK).starts
    assert "预算" in schedule([Task("x", 5)], [(0, 6)]).waiting["x"]
    assert "预算" in schedule([task], []).waiting["x"]


def test_unavailable_material_and_invalid_duration_block_only_their_branches():
    tasks = [
        Task("gone", 10, former=0, available=False),
        Task("child", 10, ("gone",), former=10),
        Task("unknown", 0),
        Task("ok", 30),
    ]
    result = schedule(tasks, days(60))
    assert not result.conflicts and result.starts == {"ok": 0}
    assert "材料" in result.waiting["gone"]
    assert "前置" in result.waiting["child"]
    assert "时长" in result.waiting["unknown"]


@pytest.mark.parametrize(
    "tasks",
    [
        [Task("A", 10, ("B",)), Task("B", 10, ("A",), completed=True)],
        [Task("A", 10, ("A",))],
        [Task("A", 10, ("missing",))],
        [Task("A", 10), Task("A", 30)],
    ],
)
def test_invalid_graph_or_inconsistent_snapshots(tasks):
    with pytest.raises(ValueError, match="A"):
        schedule(tasks, [])


def test_alg14_one_swap_and_two_impossible_variants():
    a = Task("A", 30, score=2)
    b = Task("B", 60, score=1)
    c = Task("C", 30, ("A", "B"), locked=True, former=2 * DAY)
    slots = days(60, 30, 30, 30)
    result = schedule([a, b, c], slots)
    assert result.starts == {"A": DAY, "B": 0, "C": 2 * DAY}
    assert result.swapped == ("A", "B") and not result.waiting and not result.conflicts
    assert sum(t.minutes for t in (a, b, c) if t.key in result.starts) == 120

    locked = schedule([replace(a, former=0, locked=True), b, c], slots)
    assert locked.starts == {"A": 0, "C": 2 * DAY}
    assert locked.conflicts and "B" in locked.waiting and not locked.swapped
    cancelled = schedule([a, b, c], days(60, 0, 30, 30))
    assert cancelled.conflicts and cancelled.starts["C"] == 2 * DAY
    assert "预算" in cancelled.waiting["B"] and not cancelled.swapped


def test_failed_swap_cannot_move_a_task_past_its_scheduled_successor():
    tasks = [
        Task("A", 30, score=3),
        Task("D", 30, ("A",), score=2, former=DAY),
        Task("B", 60, score=1),
        Task("C", 30, ("D", "B"), locked=True, former=3 * DAY),
        Task("after", 30, ("C",)),
    ]
    plan = schedule(tasks, days(60, 30, 30, 30, 60))
    assert plan.conflicts and not plan.swapped
    assert plan.starts == {"A": 0, "D": DAY, "C": 3 * DAY}
    assert "前置" in plan.waiting["after"] and "B" in plan.waiting


def test_locked_chain_precedes_higher_score_and_respects_future_lock():
    tasks = [
        Task("unrelated", 30, score=50),
        Task("first", 30, former=DAY),
        Task("middle", 30, ("first",)),
        Task("lock", 30, ("middle",), locked=True, former=2 * DAY),
        Task("after", 30, ("lock",), score=60),
    ]
    result = schedule(tasks, days(30, 30, 30, 30, 30))
    assert not result.conflicts
    assert result.starts == {"first": 0, "middle": DAY, "lock": 2 * DAY, "after": 3 * DAY}
    assert set(result.waiting) == {"unrelated"}
    unavailable = schedule([replace(tasks[1], available=False), *tasks[2:]], days(30, 30, 30, 30))
    assert unavailable.conflicts and unavailable.starts == {"lock": 2 * DAY}
    assert "材料" in unavailable.waiting["first"] and "前置" in unavailable.waiting["after"]


def test_invalid_locks_are_retained_and_block_confirmation():
    a = Task("A", 30, locked=True, former=0)
    b = Task("B", 30, locked=True, former=15)
    overlap = schedule([a, b, Task("new", 10)], days(90))
    assert overlap.starts == {"A": 0, "B": 15}
    assert any("重叠" in reason for reason in overlap.conflicts)
    for plan in (
        schedule([a], days(0, 60)),
        schedule([a], days(60), now=1),
        schedule([replace(a, available=False)], days(60)),
    ):
        assert plan.starts == {"A": 0} and plan.conflicts
    reversed_locks = schedule([replace(a, after=("B",)), replace(b, former=30)], days(90))
    assert reversed_locks.conflicts and reversed_locks.starts == {"A": 0, "B": 30}


def test_seeded_weeks_against_independent_minute_sets():
    rng = Random(20261227)
    for case in range(200):
        slots = days(*(rng.choice([0, 30, 60, 90]) for _ in range(7)))
        opened = {minute for a, b in slots for minute in range(a, b)}
        now = rng.choice([0, 15, DAY, 2 * DAY])
        scores = [rng.randrange(100) for _ in range(rng.randint(1, 5))]
        tasks = {}
        references = []
        for i in range(rng.randint(1, 30)):
            parents = rng.sample(list(tasks), rng.randint(0, min(i, 2)))
            former = rng.randrange(7) * DAY if rng.random() < 0.3 else None
            goals = rng.sample(scores, rng.randint(1, len(scores)))
            task = Task(
                str(i),
                rng.choice([10, 15, 30, 45, 60]),
                tuple(parents),
                completed=rng.random() < 0.1,
                locked=former is not None and rng.random() < 0.2,
                former=former,
                score=max(goals),
                due=rng.choice([None, DAY, 4 * DAY]),
                available=rng.random() > 0.1,
            )
            tasks[task.key] = task
            references.extend([task] * len(goals))

        result = schedule(references, slots, now)
        assert result == schedule(references[::-1], slots[::-1], now), case
        assert not result.starts.keys() & result.waiting.keys(), case
        assert result.starts.keys() | result.waiting.keys() == {
            k for k, t in tasks.items() if not t.completed or t.former is not None
        }, case
        for key, task in tasks.items():
            if (task.completed or task.locked) and task.former is not None:
                assert result.starts[key] == task.former, case
        if result.conflicts:
            continue
        used = set()
        for key, start in result.starts.items():
            task = tasks[key]
            minutes = set(range(start, start + task.minutes))
            assert used.isdisjoint(minutes), case
            used.update(minutes)
            if task.completed:
                continue
            assert task.available and start >= now and minutes <= opened, case
            for parent in task.after:
                if not tasks[parent].completed:
                    assert result.starts[parent] + tasks[parent].minutes <= start, case
        assert len(used) <= len(opened) * 4 // 5, case
