"""Compare live route choices against the planner without creating a draft or goal."""

import pytest
from sqlalchemy import text
from test_goals import PREVIEWS, data, login
from test_s3_plans import KNOWN, MONTHLY, snapshot
from test_s3_plans import pilot as pilot

from app.goal_candidate import PRESET_CODES
from app.s1 import FEATURES, configure

COMPARE = "/api/v2/discovery/preset-coverage"


def read(client, routes):
    return data(client.post(COMPARE, json={"routes": routes}))


def assert_preview(client, code, options, coverage):
    expected = data(client.post(PREVIEWS, json={"template_id": code, **options}))
    assert coverage["steps"] == [
        {
            "topic_id": step["topic_id"],
            "title": step["title"],
            "language": step["material"]["language"] if step["material"] else None,
        }
        for stage in expected["plan"]["stages"]
        for step in stage["steps"]
    ]


@pytest.mark.parametrize(
    "options",
    [
        {"reuse_confirmed": False},
        {"language": "zh-CN", "free_only": True},
        {
            "preferred_language": "en",
            "media_types": ["tutorial"],
            "session_min": 15,
            "free_only": False,
        },
        {"language": "en", "excluded_media_types": ["video", "tutorial", "reference"]},
    ],
)
def test_all_presets_match_real_filtered_previews_without_saving(client, admin, pilot, options):
    original = snapshot(admin, pilot)
    result = read(client, {key: options for key in PRESET_CODES})
    assert result["writable"] and result["s4_learning"]
    assert len(result["routes"]) == 8
    for code, summary in result["routes"].items():
        assert summary["removed"] == []
        assert_preview(client, code, options, summary)
    assert original == snapshot(admin, pilot)


def test_return_with_skips_and_rejected_pin_preserves_an_eligible_selection(client, admin, pilot):
    original = snapshot(admin, pilot)
    request = {
        "known_topic_ids": KNOWN,
        "selected_resources": {"1": "pandas-start", "4": "pandas-start"},
    }
    summary = read(client, {MONTHLY: request})["routes"][MONTHLY]
    assert summary["removed"] == ["1"]
    assert len(summary["steps"]) == 5 and summary["steps"][0]["topic_id"] == "py.rename"
    assert_preview(
        client, MONTHLY, {**request, "selected_resources": {"4": "pandas-start"}}, summary
    )
    chinese = {"language": "zh-CN", "known_topic_ids": KNOWN}
    assert_preview(client, MONTHLY, chinese, read(client, {MONTHLY: chinese})["routes"][MONTHLY])
    assert snapshot(admin, pilot) == original


def test_bad_scope_only_blocks_that_row_and_never_exposes_sources(client, pilot):
    result = read(client, {"html-tables": {"known_topic_ids": ["py.rename"]}, "public-api": {}})
    assert result["routes"]["html-tables"] is None
    steps = result["routes"]["public-api"]["steps"]
    assert len(steps) == 14 and all(set(s) == {"topic_id", "language", "title"} for s in steps)
    for routes in (
        {},
        {"arbitrary": {}},
        {MONTHLY: {"target_topic_ids": ["py.text"]}},
        {MONTHLY: {"draft": "secret"}},
    ):
        assert client.post(COMPARE, json={"routes": routes}).status_code == 422


def test_flags_stop_and_account_gate(client, admin, pilot, temporary_learner):
    body = {MONTHLY: {"language": "zh-CN"}}
    with admin.begin() as db:
        configure(db, pilot, write=True, features=FEATURES - {"s4_learning"})
    disabled = read(client, body)
    assert not disabled["s4_learning"] and disabled["writable"]
    with admin.begin() as db:
        configure(db, pilot, write=False)
    stopped = read(client, body)
    assert not stopped["writable"] and not stopped["s4_learning"]
    assert_preview(client, MONTHLY, body[MONTHLY], stopped["routes"][MONTHLY])
    with admin.begin() as db:
        db.execute(text("DELETE FROM s1_rollout WHERE user_id=:uid"), {"uid": pilot})
    login(client, temporary_learner.login())
    assert client.post(COMPARE, json={"routes": body}).status_code == 404
