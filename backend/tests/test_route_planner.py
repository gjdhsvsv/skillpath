"""Pure M2 rules. No account, database or model service required."""

import pytest
from pydantic import ValidationError

from app.catalog import Stage, Topic
from app.http import Problem
from app.route_planner import (
    RouteOptions,
    StagePlan,
    _Chapter,
    _ordered_topics,
    _plan_stage,
    _score,
)


def chapter(resource, topic, **changes):
    fields = dict(
        resource_id=resource,
        resource_title=resource,
        item_id=f"{resource}-{topic}",
        title=f"{resource} 的 {topic} 章节",
        url="https://example.org/lesson",
        language="en",
        topic_id=topic,
        coverage="practice",
        guidance=f"练习 {topic}",
        minutes=10,
        device="computer",
        cost=0,
        position=1,
    )
    return _Chapter.model_validate(fields | changes)


def stage(codes):
    return Stage(title="月报", topics=codes, milestone="核对结果")


def plan(codes, chapters, **options):
    topics = [
        Topic(code=c, name=f"学习 {c}", description="独立操作", minutes=15, difficulty=2)
        for c in codes
    ]
    return _plan_stage(1, stage(codes), topics, {}, chapters, RouteOptions(**options))


def test_practice_before_score_and_concrete_supplements():
    assert _score(1, 1, 1, 0, 1, 0.5) == 82.5
    assert _score(0.6, 1, 1, 1, 1, 0.5) == 85.5
    codes = ["py.read", "py.rename", "py.select", "py.concat", "py.check"]
    full = [chapter("full", c) for c in codes]
    partial = [chapter("partial", c, language="zh-CN") for c in codes[:3]]
    options = dict(preferred_language="zh-CN", session_min=15)
    result = plan(codes, partial + full, **options)
    assert result.primary and result.primary.resource_id == "full"
    with pytest.raises(Problem):
        plan(codes, partial + full, selected_resources={"1": "partial"})

    extra = [chapter("extra", c) for c in codes[3:]]
    result = plan(codes, partial + extra, **options)
    assert result.primary and result.primary.resource_id == "partial"
    assert not result.gaps and "补练" in result.primary.reason
    assert StagePlan.model_validate_json(result.model_dump_json()) == result
    for step in result.steps[3:]:
        assert step.material and step.material.item_id == f"extra-{step.topic_id}"
        assert (
            step.material.title in step.reason and step.completion_rule == f"练习 {step.topic_id}"
        )

    result = plan(codes, partial, **options)
    assert result.primary is None and len(result.gaps) == 2
    assert len(result.steps) == 5 and result.steps[0].material
    assert result.steps[3].material is None and "py.concat" in result.gaps[0]


def test_hard_limits_also_apply_to_supplements_and_selected_resource():
    codes = ["py.files", "py.read"]
    items = [
        chapter("python", "py.files", language="zh-CN"),
        chapter("paid", "py.read", language="zh-CN", cost=5),
        chapter("en", "py.read"),
        chapter("intro", "py.read", language="zh-CN", coverage="concept"),
    ]
    result = plan(codes, items, language="zh-CN", preferred_language="en")
    assert result.primary is None and result.steps[1].material is None
    assert len(result.gaps) == 1 and "练习" in result.gaps[0]
    for resource in ("paid", "en", "intro", "missing"):
        with pytest.raises(Problem) as error:
            plan(["py.read"], items, language="zh-CN", selected_resources={"1": resource})
        assert error.value.status == 422 and error.value.code == "INVALID_REFERENCE"
    paid = plan(codes, items, language="zh-CN", free_only=False)
    assert paid.steps[1].material and paid.steps[1].material.resource_id == "paid"


def test_known_foundations_do_not_erase_practice_or_other_prerequisites():
    codes = ["py.files", "py.read", "py.dict", "py.rename"]
    result = plan(codes, [], known_topic_ids=codes[1:])
    assert result.skipped == ["学习 py.read", "学习 py.dict"]
    assert [s.topic_id for s in result.steps] == ["py.files", "py.rename"]
    assert len(result.gaps) == 2
    skipped = plan(codes[:2], [], known_topic_ids=codes[:2])
    assert skipped.primary is None and not skipped.steps and not skipped.gaps
    concept = plan(["py.dict"], [chapter("python", "py.dict", coverage="concept")])
    assert concept.primary and concept.steps[0].material


def test_stable_ties_time_preference_and_preserving_an_eligible_choice():
    assert _score(1, 0.75, 0.75, 1, 0.5, 1) == 85
    assert _score(1, 1, 1, 0.5, 1, 0) == 87.5
    codes = ["py.export"]
    items = [chapter("b", "py.export"), chapter("a", "py.export", minutes=30)]
    first = plan(codes, items)
    assert first == plan(codes, items[::-1])
    assert first.primary and first.primary.resource_id == "a"
    short = plan(codes, items, session_min=10)
    assert short.primary and short.primary.resource_id == "b"
    chosen = plan(codes, items, session_min=10, selected_resources={"1": "a"})
    assert chosen.primary and chosen.primary.resource_id == "a"
    assert [pick.resource_id for pick in chosen.alternatives] == ["b"]


def test_ready_chapter_wins_tie_before_resource_id():
    codes = ["py.files", "py.read"]
    topics = [Topic(code=c, name=c, description=c, minutes=10, difficulty=1) for c in codes]
    items = [chapter("a", "py.read"), chapter("z", "py.files")]
    result = _plan_stage(1, stage(codes), topics, {"py.read": {"py.files"}}, items, RouteOptions())
    assert result.primary and result.primary.resource_id == "z"
    assert result.steps[1].material and result.steps[1].material.resource_id == "a"


def test_dependency_closure_order_reuse_and_cycle_location():
    stages = [stage(["py.read"]), stage(["py.rename", "py.select"])]
    parents = {
        "py.read": {"py.files"},
        "py.rename": {"py.read", "py.dict"},
        "py.select": {"py.rename"},
        "unrelated": {"unrelated"},
    }
    assert _ordered_topics(stages, parents) == [
        ["py.files", "py.read"],
        ["py.dict", "py.rename", "py.select"],
    ]
    parents["py.files"] = {"py.read"}
    with pytest.raises(Problem, match="py.read → py.files → py.read") as error:
        _ordered_topics(stages, parents)
    assert error.value.code == "DEPENDENCY_CYCLE"


def test_options_are_closed_and_session_is_positive():
    for fields in ({"user_id": 123}, {"session_min": 0}, {"language": "unknown"}):
        with pytest.raises(ValidationError):
            RouteOptions.model_validate(fields)
