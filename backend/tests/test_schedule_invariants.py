"""M3 black-box checks from docs/10 §6.2. Each pytest id replays one small DAG."""

from random import Random

import pytest

from app.scheduler import Task, schedule

DAY = 24 * 60
WEEK = 7 * DAY


def open_minutes(rng: Random) -> set[int]:
    # Union raw availability and subtract one-off cancellations minute by minute.
    minutes: set[int] = set()
    cancelled: set[int] = set()
    for day in rng.sample(range(7), rng.randrange(8)):
        start = day * DAY + rng.randrange(0, DAY, 30)
        for _ in range(rng.randint(1, 3)):
            left = start + rng.randrange(60)
            minutes.update(range(left, min(WEEK, left + rng.randint(15, 150))))
        if rng.randrange(2):
            left = start + rng.randrange(90)
            cancelled.update(range(left, left + rng.randint(15, 90)))
    return minutes - cancelled


def daily_slots(minutes: set[int]) -> list[tuple[int, int]]:
    slots: list[tuple[int, int]] = []
    for minute in sorted(minutes):
        if slots and slots[-1][1] == minute and minute % DAY:
            slots[-1] = (slots[-1][0], minute + 1)
        else:
            slots.append((minute, minute + 1))
    return slots


def scenario(rng: Random):
    keys = [f"t{i}" for i in range(rng.randint(1, 30))]
    rng.shuffle(keys)
    scores = [rng.randint(0, 100) for _ in range(rng.randint(1, 5))]
    tasks: list[Task] = []
    exact_fit = len(keys) >= 4 and rng.randrange(4) == 0
    duration = 4 * rng.randint(2, 8)
    if exact_fit:
        # One continuous window. Any topological order of the remaining tasks fits.
        # The first task belongs to an earlier week, so it costs nothing this week.
        start = rng.randrange(7) * DAY
        minutes = set(range(start, start + (len(keys) - 1) * duration * 5 // 4))
        now = start + duration
        tasks.extend(
            [
                Task(keys[0], duration, completed=True),
                Task(keys[1], duration, (keys[0],), completed=True, locked=True, former=start),
                Task(keys[2], duration, (keys[1],), locked=True, former=now),
            ]
        )
    else:
        minutes = open_minutes(rng)
        now = rng.choice((0, rng.randrange(WEEK + 1), rng.choice(sorted(minutes) or [0])))
        # Disjoint past and future reservations each consume at most half their window.
        slots = daily_slots(minutes)
        for past in (True, False):
            windows = [(a, min(b, now)) if past else (max(a, now), b) for a, b in slots]
            choices = [(a, b) for a, b in windows if b - a >= 20]
            if choices and len(tasks) < len(keys) and rng.randrange(2):
                a, b = rng.choice(choices)
                length = rng.randint(10, (b - a) // 2)
                locked = not past and bool(rng.randrange(2))
                key = keys[len(tasks)]
                tasks.append(Task(key, length, completed=past, locked=locked, former=a))

    for i in range(len(tasks), len(keys)):
        # A shared task enters this API once with the highest of its goals' scores.
        goals = rng.sample(scores, rng.randint(1, len(scores)))
        parents = rng.sample(keys[:i], rng.randint(0, min(3, i)))
        tasks.append(
            Task(
                keys[i],
                duration if exact_fit else rng.randint(5, 90),
                after=tuple(parents),
                score=max(goals),
                order=i,
                due=rng.choice((None, DAY * rng.randint(1, 7))),
                available=exact_fit or rng.randrange(8) != 0,
            )
        )
    rng.shuffle(tasks)
    return tasks, minutes, now, exact_fit


@pytest.mark.parametrize("seed", Random(20261227).sample(range(10**9), 200))
def test_weekly_schedule_invariants(seed):
    tasks, minutes, now, exact_fit = scenario(Random(seed))
    slots = daily_slots(minutes)
    plan = schedule(tasks.copy(), slots.copy(), now)
    assert plan == schedule(tasks.copy(), slots.copy(), now)
    assert not plan.conflicts
    assert plan.strategy in {"initial", "local", "week"}

    by_key = {t.key: t for t in tasks}
    previous = {t.key for t in tasks if t.completed and t.former is None}
    assert plan.starts.keys().isdisjoint(plan.waiting)
    assert plan.starts.keys() | plan.waiting.keys() == by_key.keys() - previous
    for key, reason in plan.waiting.items():
        assert any("\u4e00" <= char <= "\u9fff" for char in reason), (key, reason)
    for t in tasks:
        if t.former is not None and (t.completed or t.locked):
            assert plan.starts[t.key] == t.former

    occupied: set[int] = set()
    for key, start in plan.starts.items():
        task = by_key[key]
        assert type(start) is int and task.available, key
        assert task.completed or start >= now, key
        end = start + task.minutes
        assert 0 <= start < end <= WEEK and start // DAY == (end - 1) // DAY, key
        block = set(range(start, end))
        assert block <= minutes and occupied.isdisjoint(block), key
        occupied.update(block)
        for parent in task.after:
            if parent not in previous:
                assert parent in plan.starts, (parent, key)
                assert plan.starts[parent] + by_key[parent].minutes <= start, (parent, key)

    cap = len(minutes) * 4 // 5
    assert len(occupied) <= cap
    if exact_fit:
        assert not plan.waiting and len(occupied) == cap
