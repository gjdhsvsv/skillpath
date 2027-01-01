"""Pure offline contract checks. No settings files, database, sockets or credentials."""

import json
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app import goal_provider, worker
from app import service_candidates as candidates
from app.config import GoalProvider, Settings
from app.goal_candidate import GoalInput
from app.goal_provider import ProviderFailure
from app.profile import DurationAdvice, DurationEvidence, DurationSummary
from app.review_provider import ReviewInput, review_difficulty, validate_review
from app.review_provider import reservation as review_size
from app.service_candidates import Context, Draft, Submission, resolve, validate
from app.service_templates import TEMPLATES, prompt, using_template

SOURCE = Context({"k1": ("py.read", "读取 Excel")}, {})
DRAFT = Draft("journal_extract", "今天读表20分钟，未做练习。", SOURCE, "journal-1")
ITEM = {
    "label": "读表",
    "duration_min": 20,
    "topic_refs": ["k1"],
    "difficulty": None,
    "evidence": "读表20分钟",
}
JOURNAL = {"activities": [ITEM], "questions": []}
CONFIG = GoalProvider()
SUMMARY = DurationSummary(sample_count=3, median_sec=1830, lower_min=15, upper_min=42)
EVIDENCE = DurationEvidence(SUMMARY, "local-revision", date(2026, 2, 1), date(2026, 2, 3))
PROFILE_DRAFT = Draft("profile_review", "", Context({}, {}, EVIDENCE), "profile-1")


@pytest.mark.parametrize(
    "change",
    [
        {"session_min": 30},
        {"session_min": 32},
        {"session_min": 42},
        {"session_min": True},
        {"session_min": "31"},
        {"session_min": 31.0},
        {"basis": "lower"},
        {"basis": "other"},
        {"basis": None},
        {"description": "不接受任意文字"},
        {"sample_count": 4},
        {"user_id": 12},
    ],
)
def test_profile_duration_must_match_a_real_statistic(change):
    with pytest.raises(ProviderFailure, match="AI_INVALID_OUTPUT"):
        validate(PROFILE_DRAFT, {"session_min": 31, "basis": "median"} | change)
    assert validate(PROFILE_DRAFT, {"session_min": 15, "basis": "lower"})
    assert validate(PROFILE_DRAFT, {"session_min": 42, "basis": "upper"})


def test_profile_offline_adapter_sends_exact_projection_only(monkeypatch):
    sent = []

    def loader(_settings, config, flag):
        assert config == CONFIG and flag == "SP_PROFILE_AI"
        return lambda: "synthetic-only"

    def reply(body, _secret, config, *, before_post):
        before_post()
        envelope = json.loads(body)
        assert envelope["messages"][0]["content"] == prompt("profile_review", "profile-1")
        sent.append(json.loads(envelope["messages"][1]["content"]))
        return json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"basis": "median", "session_min": 31})},
                    }
                ],
                "usage": {"input_tokens": 88, "output_tokens": 13},
            }
        ).encode()

    monkeypatch.setattr(candidates, "key_loader", loader)
    monkeypatch.setattr(goal_provider, "_post", reply)
    settings = Settings("test", "skillpath_test", 55434, Path("."), "http://localhost")
    adapter = candidates.configured_adapter(settings, CONFIG, "profile_review")
    assert adapter is not None
    checked = Mock()
    result = adapter(PROFILE_DRAFT, checked)
    checked.assert_called_once_with()
    assert sent == [{"sample_count": 3, "median_sec": 1830, "lower_min": 15, "upper_min": 42}]
    assert result.candidate == DurationAdvice(session_min=31, basis="median")
    assert (result.input_tokens, result.output_tokens) == (88, 13)


@pytest.mark.parametrize(
    "extra",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"purpose": "other"},
        {"model": "untrusted"},
        {"item_codes": ["io"]},
        {"public_review": True},
        {"text": " "},
        {"text": "甲" * 3001},
        {"purpose": "resource_recommendation", "item_codes": ["io", "io"]},
    ],
)
def test_submission_must_be_confirmed_and_bounded(extra):
    with pytest.raises(ValidationError):
        Submission.model_validate(
            {"purpose": "journal_extract", "confirmed": True, "text": "练习", **extra}
        )


@pytest.mark.parametrize(
    "change",
    [
        {"duration_min": 21},
        {"duration_min": -1},
        {"duration_min": "20"},
        {"duration_min": False},
        {"topic_refs": ["k1", "k1"]},
        {"topic_refs": ["k2"]},
        {"evidence": "训练了20分钟"},
        {"evidence": "读表"},
        {"label": "http://example.invalid"},
        {"difficulty": "参考 py.read"},
        {"label": "<script>payload</script>"},
        {"role": "admin"},
        {"write_record": True},
    ],
)
def test_journal_rejects_fabricated_or_executable_entries(change):
    with pytest.raises(ProviderFailure) as caught:
        validate(DRAFT, {"activities": [ITEM | change], "questions": []})
    assert caught.value.code == "AI_INVALID_OUTPUT" and caught.value.__context__ is None


def test_journal_does_not_duplicate_duration_or_invent_identifiers():
    result = resolve(validate(DRAFT, JOURNAL), SOURCE)
    assert result["activities"][0]["topic_codes"] == ["py.read"]
    assert "topic_refs" not in result["activities"][0]
    assert validate(DRAFT, {"activities": [], "questions": ["活动如何分配？"]})
    for second in (ITEM, ITEM | {"label": "其他", "evidence": "今天读表20分钟"}):
        with pytest.raises(ProviderFailure):
            validate(DRAFT, {"activities": [ITEM, second], "questions": []})


@pytest.mark.parametrize(
    "content,evidence,minutes",
    [
        ("练习20至30分钟", "练习20至30分钟", 30),
        ("练习20至30分钟", "30分钟", 30),
        ("练习二十到三十分钟", "三十分钟", 30),
        ("练习２０～３０分钟", "３０分钟", 30),
        ("练习20或30分钟", "30分钟", 30),
        ("练习两三分钟", "三分钟", 3),
        ("练习20分钟到半小时", "练习20分钟到半小时", 50),
        ("练习130分钟", "30分钟", 30),
        ("练习一个半小时", "半小时", 30),
        ("练习30分钟10秒", "练习30分钟", 30),
        ("复习和练习合计30分钟", "30分钟", 30),
        ("复习和练习共30分钟", "30分钟", 30),
        ("两项一共练习30分钟", "练习30分钟", 30),
        ("总共练习30分钟", "练习30分钟", 30),
        ("大约练习30分钟", "练习30分钟", 30),
        ("练习30分钟左右", "练习30分钟", 30),
        ("练习不到30分钟", "30分钟", 30),
        ("练习30分钟多", "练习30分钟", 30),
        ("练习30分钟？", "练习30分钟", 30),
        ("练习30分钟，复习30分钟", "30分钟", 30),
        ("练习半小时，复习30分钟", "练习半小时，复习30分钟", 60),
    ],
)
def test_uncertain_or_cropped_duration_must_stay_unknown(content, evidence, minutes):
    draft = Draft("journal_extract", content, SOURCE, "journal-1")
    item = ITEM | {"evidence": evidence, "duration_min": minutes}
    with pytest.raises(ProviderFailure, match="AI_INVALID_OUTPUT"):
        validate(draft, JOURNAL | {"activities": [item]})
    item["duration_min"] = None
    checked = resolve(validate(draft, JOURNAL | {"activities": [item]}), SOURCE)
    assert checked["activities"][0]["duration_min"] is None


def test_exact_minutes_use_local_rules_and_independent_source_clauses():
    content = "预计30分钟，今天读表一个半小时。练习２０分钟；复习1小时15分钟，整理笔记大约半小时。"
    draft = Draft("journal_extract", content, SOURCE, "journal-1")
    items = [
        ITEM | {"evidence": quote, "duration_min": minutes}
        for quote, minutes in [
            ("读表一个半小时。", 90),
            ("练习２０分钟", 20),
            ("复习1小时15分钟", 75),
        ]
    ]
    checked = resolve(validate(draft, JOURNAL | {"activities": items}), SOURCE)
    assert [a["duration_min"] for a in checked["activities"]] == [90, 20, 75]


def test_large_dictionary_prioritizes_mentioned_topics_and_preserves_source_version():
    entries = {f"k{i}": (f"test.{i}", f"公开词条 {i}") for i in range(1, 55)}
    entries["k55"] = ("py.text", "Python 文本处理")
    context = Context(entries, {})
    version = context.tag
    chosen = context.for_input("学习 PYTHON文本 处理")
    assert len(chosen.topics) == 32
    assert chosen.topics["k1"] == ("py.text", "Python 文本处理")
    assert len(context.topics) == 55 and context.tag == version
    assert chosen.for_input("其他词条") is chosen


def test_mapping_separates_unmatched_terms_and_never_accepts_unknown_keys():
    draft = Draft("resource_mapping", "读表\n新算法", SOURCE, "mapping-1")
    chapter = {"title": "读表", "topic_refs": ["k1"], "unknown_topics": ["新算法"]}
    valid = resolve(validate(draft, {"chapters": [chapter], "gaps": ["缺少练习"]}), SOURCE)
    assert valid["chapters"][0]["unknown_topics"] == ["新算法"]
    assert valid["chapters"][0]["topic_names"] == ["读取 Excel"]
    for change in (
        {"title": "编造章节"},
        {"topic_refs": ["k8"]},
        {"unknown_topics": ["未提到"]},
        {"status": "published"},
    ):
        with pytest.raises(ProviderFailure):
            validate(draft, {"chapters": [chapter | change], "gaps": []})


def test_recommendation_aliases_are_local_only():
    context = Context(
        {}, {"r1": {"item_code": "internal-code", "title": "读表", "revision": "local"}}
    )
    draft = Draft("resource_recommendation", "十分钟练习", context, "recommendation-1")
    assert b"internal-code" not in draft.body(CONFIG) and b"revision" not in draft.body(CONFIG)
    valid = {"ref": "r1", "reason": "有读表练习"}
    result = resolve(validate(draft, {"choices": [valid], "missing_topics": []}), context)
    assert result["choices"] == [
        {"title": "读表", "item_code": "internal-code", "reason": "有读表练习"}
    ]
    for choices in ([valid, valid], [valid | {"ref": "r2"}], [valid | {"url": "example"}], []):
        with pytest.raises(ProviderFailure):
            validate(draft, {"choices": choices, "missing_topics": []})


def test_template_scope_affects_the_real_transport_and_reservation_only_in_context():
    goal = GoalInput(description="练习", direction="python")
    review = ReviewInput(topic="自主学习练习", description="列名不匹配")
    before = goal_provider.reservation(goal, CONFIG)
    with using_template("goal-3"):
        assert goal_provider.reservation(goal, CONFIG) > before
        assert goal_provider.reservation(goal, CONFIG) == goal_provider.reservation(
            goal, CONFIG, "goal-3"
        )
    assert goal_provider.reservation(goal, CONFIG) == before
    with using_template("difficulty-2"):
        assert review_size(review, CONFIG) > review_size(review, CONFIG, "difficulty-1")
    assert all(len(set(versions.values())) >= 2 for versions in TEMPLATES.values())


def test_review_transport_rejects_user_defined_topic_even_on_model_copy():
    draft = ReviewInput(topic="自主学习练习", description="结果不一致")
    with pytest.raises(ValidationError):
        ReviewInput.model_validate(draft.model_dump() | {"topic": "我填写的目标名称"})
    with pytest.raises(ValidationError):
        review_size(draft.model_copy(update={"topic": "我填写的目标名称"}), CONFIG)


def test_difficulty_three_can_be_selected_and_reverted_offline(monkeypatch):
    versions = TEMPLATES["difficulty_review"]
    assert prompt("difficulty_review") == versions["difficulty-1"]
    draft = ReviewInput(topic="自主学习练习", description="无法复现上次的结果")
    advice = {
        "possible_cause": "输入可能不同。",
        "next_action": "用相同输入再做一次。",
        "check": "对比两次结果。",
    }
    sent = []

    def reply(body, _secret, config, *, before_post):
        before_post()
        envelope = json.loads(body)
        assert envelope["max_tokens"] == 800 and review_size(draft, config) == len(body) + 1056
        system, user = envelope["messages"]
        assert json.loads(user["content"]) == draft.model_dump()
        sent.append(system["content"])
        return json.dumps(
            {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(advice)}}]}
        ).encode()

    monkeypatch.setattr(goal_provider, "_post", reply)
    for version in ("difficulty-1", "difficulty-2", "difficulty-3", "difficulty-1"):
        with using_template(version):
            response = review_difficulty(draft, "synthetic-only", CONFIG, before_post=lambda: None)
            assert response.candidate.model_dump() == advice
    assert sent == [*versions.values(), versions["difficulty-1"]]
    assert prompt("difficulty_review") == sent[0]
    skeleton = json.loads(sent[2][sent[2].index("{") :])
    assert skeleton == dict.fromkeys(advice, "")
    assert all(
        phrase in sent[2] for phrase in ("约30字", "中文短句", "代码围栏", "推理", "额外字段")
    )
    for bad in (skeleton, advice | {"reasoning": "多余字段"}, advice | {"check": "~~~示例~~~"}):
        with pytest.raises(ProviderFailure, match="AI_INVALID_OUTPUT"):
            validate_review(bad)


@pytest.mark.parametrize(
    "reasons,expected",
    [
        (["length"], "AI_OUTPUT_LIMIT"),
        (["stop"], "AI_INVALID_OUTPUT"),
        ([None], "AI_INVALID_OUTPUT"),
        (["other"], "AI_INVALID_OUTPUT"),
        (["length", "stop"], "AI_INVALID_OUTPUT"),
    ],
)
def test_only_explicit_single_length_reason_marks_limit(monkeypatch, reasons, expected):
    draft = ReviewInput(topic="自主学习练习", description="步骤怎么检查？")
    choices = []
    for reason in reasons:
        choice = {"message": {"content": "synthetic-truncated", "reasoning": "synthetic-hidden"}}
        if reason:
            choice["finish_reason"] = reason
        choices.append(choice)
    payload = {"choices": choices, "usage": {"input_tokens": 164, "output_tokens": 800}}
    checked = Mock()

    def truncated(_body, _secret, _config, *, before_post):
        before_post()
        return json.dumps(payload).encode()

    monkeypatch.setattr(goal_provider, "_post", truncated)
    with using_template("difficulty-3"), pytest.raises(ProviderFailure) as caught:
        review_difficulty(draft, "synthetic-only", CONFIG, before_post=checked)
    checked.assert_called_once_with()
    failure = caught.value
    assert failure.code == "AI_INVALID_OUTPUT" and failure.record_code == expected
    assert (failure.input_tokens, failure.output_tokens) == (164, 800)
    assert failure.__context__ is None and "synthetic" not in repr(vars(failure))


def test_maintenance_only_uses_no_provider_configuration_or_queue(monkeypatch):
    settings, db = Mock(), object()
    engine = settings.engine.return_value
    engine.begin.return_value = nullcontext(db)
    maintenance = Mock()
    monkeypatch.setattr(worker.Settings, "load", lambda: settings)
    monkeypatch.setattr(worker, "maintain", maintenance)
    monkeypatch.setattr(sys, "argv", ["worker", "--maintenance-only", "--once"])
    for name in ("configured_reviewer", "configured_adapter", "run_once", "run_service_once"):
        monkeypatch.setattr(worker, name, Mock(side_effect=AssertionError))
    assert worker.main() == 0
    settings.goal_provider.assert_not_called()
    maintenance.assert_called_once_with(db)
    engine.dispose.assert_called_once_with()


def test_transport_rechecks_before_post_and_rejects_nested_echo(monkeypatch):
    expected = []
    synthetic = "local-synthetic-material"
    monkeypatch.setattr(candidates, "key_loader", lambda *_: lambda: synthetic)
    item = ITEM.copy()

    def fake(body, _secret, config, *, before_post):
        assert config == CONFIG and json.loads(body)["model"] == CONFIG.model
        assert len(body) + 1056 == goal_provider.reserve_bytes(DRAFT.body(CONFIG))
        before_post()
        return json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"activities": [item], "questions": []})},
                    }
                ],
                "usage": {"input_tokens": 65, "output_tokens": 21},
            }
        ).encode()

    monkeypatch.setattr(goal_provider, "_post", fake)
    local = Settings("test", "skillpath_test", 55434, Path("."), "http://localhost")
    invoke = candidates.configured_adapter(local, CONFIG, "journal_extract")
    assert invoke is not None
    reply = invoke(DRAFT, lambda: expected.append(1))
    assert (reply.input_tokens, reply.output_tokens) == (65, 21)
    item["label"] = synthetic
    with pytest.raises(ProviderFailure) as caught:
        invoke(DRAFT, lambda: expected.append(1))
    assert caught.value.code == "AI_INVALID_OUTPUT" and (
        caught.value.input_tokens,
        caught.value.output_tokens,
    ) == (65, 21)
    assert expected == [1, 1]


def test_same_synthetic_journal_can_be_compared_and_rolled_back_offline():
    requests = []
    for key in ("journal-1", "journal-2", "journal-1"):
        source = Draft(DRAFT.purpose, DRAFT.content, DRAFT.context, key)
        system, user = json.loads(source.body(CONFIG))["messages"]
        requests.append(system["content"])
        assert json.loads(user["content"]) == DRAFT.payload()
        assert validate(source, JOURNAL) == validate(DRAFT, JOURNAL)
    assert requests[0] == requests[2] != requests[1]
