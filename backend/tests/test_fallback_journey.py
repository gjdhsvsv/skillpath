"""F43/REC-02 and the offline adapter boundary of F38/EXT-02."""

from unittest.mock import Mock

import pytest
import test_analyses as ai
import test_library_switch as library
from test_calendar_m6 import confirm, following
from test_goal_lifecycle import GOALS
from test_goal_lifecycle import confirm as confirm_goal
from test_plans import change, preview, slot
from test_service_limits import goal as another_draft
from test_study import RECORDS, STATS, data, error, finish, post, start

from app.config import GoalProvider
from app.goal_provider import ProviderFailure

source = ai.source


def analyse(client, draft):
    return client.post(ai.ANALYSE, json=draft, headers=ai.analysis_key(client))


def manual_journey(client):
    path, steps = confirm_goal(
        client,
        title=ai.DESCRIPTION,
        criteria="列出工作簿并读取门店月报的表头",
        selected_resources={"1": "pandas-start"},
    )
    goal = data(client.get(path))
    assert goal["title"] == ai.DESCRIPTION and goal["state"] == "active"
    assert [step["topic_id"] for step in steps] == ["py.files", "py.read"]

    selection = {"goal_id": goal["id"], "stage": 1}
    choices = data(post(client, library.RECOMMEND, selection))
    assert choices["current"]["code"] == "pandas-start"
    assert "pandas-api" in {card["code"] for card in choices["items"]}
    replacement = data(client.get(library.RESOURCES + "/pandas-api"))
    shown = data(library.compare(client, replacement, selection))
    data(library.confirm(client, replacement, selection, shown), 201)
    assert data(post(client, library.RECOMMEND, selection))["current"]["code"] == "pandas-api"

    week = change(client, following(client), [slot(1), slot(2)], scope="future")
    assert week["available_min"] == 120
    plan = confirm(client, preview(client, week))
    assert plan["status"] == "current"
    assert {row["task_id"] for row in plan["items"] if row["day"]} == {
        step["task_id"] for step in steps
    }
    for step in steps:
        session = start(client, step["task_id"])
        record = finish(client, session, "completed", duration_sec=300)
        assert data(client.get(f"{RECORDS}/{record['id']}"))["goal_ids"] == [goal["id"]]
    totals = data(client.get(STATS, params={"goal_id": goal["id"]}))
    assert (totals["record_count"], totals["duration_sec"]) == (2, 600)


@pytest.mark.parametrize(
    "code,status,sends",
    [
        ("AI_DISABLED", 503, 0),
        ("CONSENT_REQUIRED", 403, 0),
        ("AI_TIMEOUT", 503, 1),
        ("AI_UNAVAILABLE", 503, 1),
        ("AI_BUDGET_EXHAUSTED", 503, 0),
    ],
)
def test_core_journey_survives_model_failure(client, source, code, status, sends):
    def fail(_, before_post):
        before_post()
        if not sends:
            pytest.fail("The request must be blocked before sending")
        raise ProviderFailure(code)

    adapter = Mock(side_effect=fail)
    state = client.app.state
    state.goal_provider = (
        GoalProvider(model="offline", monthly_tokens=0)
        if code == "AI_BUDGET_EXHAUSTED"
        else GoalProvider(model="offline")
    )
    state.goal_parser = None if code == "AI_DISABLED" else adapter
    ai.permit(client, allowed=code != "CONSENT_REQUIRED")
    error(analyse(client, source), status, code)
    assert data(client.get(ai.DRAFT))["content"]["description"] == ai.DESCRIPTION
    assert data(client.get(GOALS)) == []
    manual_journey(client)
    assert adapter.call_count == sends


def test_replacing_adapter_requires_fresh_permission_for_same_input(client, source):
    state = client.app.state
    first, second = (Mock(side_effect=ai.fake_provider(ai.RESPONSE)) for _ in range(2))
    state.goal_provider, state.goal_parser = GoalProvider(model="offline-a"), first
    ai.permit(client)
    original = data(analyse(client, source))
    other = another_draft(client, 2)
    state.goal_provider, state.goal_parser = GoalProvider(model="offline-b"), second
    error(analyse(client, other), 403, "CONSENT_REQUIRED")
    second.assert_not_called()
    ai.permit(client)
    changed = data(analyse(client, other))
    assert changed["analysis_id"] != original["analysis_id"]
    assert changed["candidate"] == original["candidate"] == ai.RESPONSE.candidate.model_dump()
    for adapter in (first, second):
        adapter.assert_called_once()
        assert adapter.call_args.args[0].model_dump() == {
            "description": ai.DESCRIPTION,
            "direction": "python",
        }
    assert data(client.get(GOALS)) == []
