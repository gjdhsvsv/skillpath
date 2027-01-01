"""Pure selection tests. All input rows and chapter snapshots are in memory."""

from decimal import Decimal
from types import SimpleNamespace
from typing import Literal
from unittest.mock import Mock
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import Connection

from app.http import Problem
from app.route_planner import _Chapter
from app.study_options import Activity, Fragment, choose, fragments, options

TASK, GOAL, OTHER, REVIEW = (UUID(int=n) for n in range(1, 5))


def row(**changes):
    fields = dict(
        task_id=TASK,
        goal_ids=[GOAL, OTHER],
        routes=[{}, {}],
        sample=True,
        title="分组汇总",
        item_code=None,
        topic_code=None,
        reason=None,
        completion_rule=None,
        estimated_min=60,
        recommendation_id=None,
        source_item=None,
        done_steps=[],
        result=None,
        last_item=None,
        remaining_min=None,
        position=None,
        state=None,
        session_item=None,
        session_min=None,
        scope_kind=None,
        stop_at=None,
        session_position=None,
    )
    return SimpleNamespace(**(fields | changes))


@pytest.fixture
def catalog(monkeypatch):
    chapters = {}
    for item, topic in [
        ("dict", "py.dict"),
        ("rename", "py.rename"),
        ("statistics", "py.check"),
        ("subset", "py.select"),
        ("io", "py.read"),
        ("io", "py.export"),
        ("write-excel", "py.export"),
    ]:
        chapters[item, topic] = _Chapter(
            item_id=item,
            topic_id=topic,
            resource_id="lesson",
            resource_title="合成课程",
            title=item,
            url="https://example.invalid/" + item,
            language="zh-CN",
            cost=Decimal(0),
            minutes=8 if item == "dict" else 10,
            position=1,
            guidance="核对" + topic,
            coverage="practice",
            device="any" if item == "dict" else "computer",
        )
    monkeypatch.setattr("app.study_options.reviewed_chapters", lambda _, uid, **kw: chapters)
    return chapters


@pytest.fixture
def db(catalog):
    connection = Mock(spec=Connection)
    connection.execute.return_value = [row()]
    connection.scalar.return_value = 1
    return connection


def search(db, device: Literal["phone", "computer"] = "phone", **filters):
    query = Fragment(scene="fragment", device=device, available_min=15, **filters)
    return fragments(db, 1, query)


@pytest.mark.parametrize(
    "invalid",
    [
        {"scene": "stage"},
        {"device": "any"},
        {"available_min": "15"},
        {"available_min": 15.0},
        {"available_min": True},
        {"available_min": 0},
        {"available_min": -5},
        {"available_min": 1441},
        {"user_id": 2},
        {"difficulty_id": "bad-id"},
    ],
)
def test_fragment_rejects_invalid_requests(invalid):
    with pytest.raises(ValidationError):
        Fragment.model_validate(
            {"scene": "fragment", "device": "phone", "available_min": 15} | invalid
        )


def test_computer_activity_can_fit_the_time_but_still_need_a_phone_step(db):
    db.execute.return_value = [
        row(
            sample=False,
            topic_code="py.rename",
            item_code="rename",
            title="统一表头",
            completion_rule="核对py.rename",
            estimated_min=12,
        )
    ]
    [whole] = search(db, "computer")["items"]
    assert (whole["scope_kind"], whole["estimated_min"], whole["device"]) == (
        "task",
        12,
        "computer",
    )
    [step] = search(db)["items"]
    assert (step["scope_kind"], step["estimated_min"], step["device"]) == ("step", 8, "any")
    assert "映射" in step["stop_at"]
    assert choose(db, 1, TASK, None, step["stop_at"]) == Activity.model_validate(step)


def test_whole_dictionary_lesson_precedes_its_step_when_both_fit(db):
    db.execute.return_value = [
        row(
            sample=False,
            topic_code="py.dict",
            item_code="dict",
            title="字典映射",
            completion_rule="核对py.dict",
            estimated_min=8,
        )
    ]
    [whole] = search(db, goal_id=OTHER)["items"]
    assert whole["scope_kind"] == "task" and whole["stop_at"] is None
    assert whole["goal_ids"] == [str(GOAL), str(OTHER)]
    assert whole["estimate_source"] == "initial"


def test_sample_mapping_never_replaces_missing_or_modified_route_material(db, catalog):
    [step] = search(db)["items"]
    assert step["material"]["item_id"] == "statistics" and "字段" in step["stop_at"]
    del catalog["statistics", "py.check"]
    assert not options(db, 1)
    with pytest.raises(Problem) as error:
        choose(db, 1, TASK, None, step["stop_at"])
    assert error.value.status == 409
    db.execute.return_value = [
        row(title="未知样例"),
        row(sample=False, topic_code="py.select", item_code="subset", completion_rule="已改动"),
        row(sample=False, title="读取表格"),
    ]
    assert not options(db, 1)


def test_step_is_revalidated_against_history_and_exact_stop(db):
    [step] = search(db)["items"]
    with pytest.raises(Problem):
        choose(db, 1, TASK, None, step["stop_at"] + "另加一步")
    db.execute.return_value = [
        row(
            done_steps=["statistics"],
            result="partial",
            last_item="statistics",
            position="已核对字段",
        )
    ]
    [main] = options(db, 1)
    assert main.position == "已核对字段" and main.estimated_min is None
    assert main.scope_kind == "task" and main.estimate_source == "unknown"
    result = search(db)
    assert not result["items"] and result["gaps"]
    with pytest.raises(Problem):
        choose(db, 1, TASK, None, step["stop_at"])

    db.execute.return_value[0].remaining_min = 14
    [remaining] = search(db, "computer")["items"]
    assert remaining["scope_kind"] == "task" and remaining["estimate_source"] == "user"
    assert remaining["estimated_min"] == 14 and not search(db)["items"]


@pytest.mark.parametrize("state", ["paused", "running"])
def test_open_session_cannot_silently_switch_scope_or_fall_back_to_whole_estimate(db, state):
    [step] = search(db)["items"]
    current = row(state=state, session_item="statistics", session_min=60, scope_kind="task")
    db.execute.return_value = [current]
    assert not search(db)["items"]
    with pytest.raises(Problem):
        choose(db, 1, TASK, None, step["stop_at"])

    current.scope_kind = "step"
    current.stop_at = step["stop_at"]
    current.session_min = 8
    current.session_position = "已找到门店列"
    [resumed] = search(db, "computer")["items"]
    assert resumed == {**step, "position": current.session_position}
    with pytest.raises(Problem):
        choose(db, 1, TASK, None, None)
    current.session_min = None
    assert not options(db, 1)
    assert not search(db, "computer")["items"]


def test_review_stays_on_its_chapter_and_expires_independently(db):
    main = row(
        result="partial",
        last_item="statistics",
        remaining_min=12,
        position="汇总第二列",
    )
    review = row(recommendation_id=REVIEW, source_item="statistics")
    db.execute.return_value = [main, review]
    [supplement, step] = search(db, task_id=TASK)["items"]
    assert supplement["recommendation_id"] == str(REVIEW)
    assert supplement["estimated_min"] == 12 and supplement["device"] == "any"
    assert supplement["position"] is None and supplement["scope_kind"] == "task"
    assert step["recommendation_id"] is None and step["position"] == main.position
    assert search(db, difficulty_id=REVIEW)["items"] == [supplement]
    assert choose(db, 1, None, REVIEW, None) == Activity.model_validate(supplement)

    review.source_item = "old-chapter"
    assert not search(db, difficulty_id=REVIEW)["items"]
    with pytest.raises(Problem) as stale:
        choose(db, 1, None, REVIEW, None)
    assert stale.value.status == 409
    [original] = options(db, 1)
    assert original.estimate_source == "user" and original.estimated_min == 12
    assert original.position == main.position


def test_unreliable_progress_does_not_fabricate_a_remaining_duration(db):
    exercise = row(
        title="筛选数据",
        estimated_min=45,
        result="partial",
        last_item="subset",
        position="读完示例",
        remaining_min=None,
    )
    db.execute.return_value = [exercise]
    assert not search(db, "computer")["items"]
    exercise.remaining_min = 15
    [item] = search(db, "computer")["items"]
    assert item["estimated_min"] == 15 and item["estimate_source"] == "user"
    assert not search(db)["items"]
    exercise.last_item = "different"
    [updated] = options(db, 1)
    assert updated.position is None and updated.estimated_min is None
    assert updated.estimate_source == "unknown"
    assert not search(db, "computer")["items"]


def test_missing_reference_and_known_ineligible_activity_are_distinct(db):
    db.execute.return_value = []
    assert search(db, difficulty_id=REVIEW)["gaps"]
    with pytest.raises(Problem) as expired:
        choose(db, 1, None, REVIEW, None)
    assert expired.value.status == 409
    db.scalar.return_value = None
    with pytest.raises(Problem) as hidden:
        search(db, difficulty_id=REVIEW)
    assert hidden.value.status == 404
    with pytest.raises(Problem) as invalid:
        choose(db, 1, None, REVIEW, "自行指定停止点")
    assert invalid.value.status == 422
