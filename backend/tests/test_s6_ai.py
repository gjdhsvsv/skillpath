"""S6-05. Stop at the transport boundary. No credential or outbound connection."""

import json
from collections.abc import Callable

import conftest
import pytest
from sqlalchemy import text
from test_analyses import CONSENTS, error
from test_goals import data, headers, login
from test_s1_history import enroll, route

from app import advice, goal_provider, review_provider
from app.config import GoalProvider
from app.service_policy import CATEGORIES

other_learner = conftest.temporary_learner
URL = "/api/v2/advice"
GOAL = "goal_parse"
HELP = "difficulty_review"
GOAL_TEXT = "我想学会整理每个月的门店报表"
HELP_TEXT = "合并后总额为什么变小了？"
TITLE = "用 Python 合并门店月报"
ACTION = "先核对两张表里金额列的名称和单位。"
TOPIC = "Python 合并 Excel 月报"


class OfflineTransport:
    """Runs the real two prompt formatters and decoders, replacing only HTTP."""

    def __init__(self, app, monkeypatch):
        assert app.state.settings.environment == "test"
        self.app = app
        self.events: list[dict] = []
        self.mode = "success"
        self.before: Callable | None = None
        self.after: Callable | None = None
        self.config = GoalProvider()
        app.state.goal_provider = self.config
        monkeypatch.setattr(goal_provider, "_post", self.transport)
        monkeypatch.setattr(
            goal_provider, "_connect", lambda *_: pytest.fail("no external network")
        )
        monkeypatch.setattr(advice, "configured_reviewer", lambda settings, cfg: self.review)
        self.enable(True)

    def enable(self, flag):
        self.app.state.goal_parser = self.parse if flag else None
        self.app.state.review_enabled = flag

    def parse(self, draft, before):
        return goal_provider.parse_goal(
            draft, "offline-placeholder", self.config, before_post=before
        )

    def review(self, draft, before):
        return review_provider.review_difficulty(
            draft, "offline-placeholder", self.config, before_post=before
        )

    def transport(self, payload, _secret, config, *, before_post):
        if self.before:
            self.before()
        before_post()
        messages = json.loads(payload)["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        context = json.loads(messages[1]["content"])
        goal = "topic" not in context
        self.events.append({"mode": self.mode, "purpose": GOAL if goal else HELP, "user": context})
        assert set(context) == ({"description"} if goal else {"topic", "description"})
        if self.after:
            self.after()
        if self.mode == "timeout":
            raise goal_provider.ProviderFailure("AI_TIMEOUT")
        candidate = (
            {"title": TITLE, "criteria": "核对合并前后的总额。", "missing": []}
            if goal
            else {
                "possible_cause": "表头可能不一致。",
                "next_action": ACTION,
                "check": "检查两份表是否都计入。",
            }
        )
        if self.mode == "invalid":
            candidate["plan"] = "不得自动修改学习计划"
        if self.mode == "unsafe":
            candidate["title" if goal else "next_action"] = "打开门店.xlsx并覆盖"
        return json.dumps(
            {
                "model": config.model,
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": json.dumps(candidate)},
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 32},
            }
        ).encode()


def footprint(admin, uid):
    """Compare actual unchanged business rows, including the concrete route."""
    with admin.connect() as db:
        return {
            table: db.scalars(
                text(f"SELECT to_jsonb(t)::text FROM {table} t WHERE user_id=:uid ORDER BY 1"),
                {"uid": uid},
            ).all()
            for table in (
                "goals",
                "route_heads",
                "route_nodes",
                "tasks",
                "plan_entries",
                "weekly_plans",
                "study_records",
                "study_sessions",
                "node_notes",
                "difficulties",
                "edit_drafts",
            )
        }


def ledger(admin, uid):
    with admin.connect() as db:
        return [
            dict(r)
            for r in db.execute(
                text(
                    """SELECT purpose,source_version,auth_rev,state,error_code,input_tokens,output_tokens,started_at IS NOT NULL AS handed_to_simulator FROM ai_calls WHERE user_id=:uid ORDER BY created_at,id"""
                ),
                {"uid": uid},
            ).mappings()
        ]


@pytest.fixture
def wire(client, temporary_learner, admin, monkeypatch):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    route(client, "仅供隔离验证的月报路线")
    transport = OfflineTransport(client.app, monkeypatch)
    before = footprint(admin, temporary_learner.id)
    assert before["goals"] and before["route_nodes"]
    yield transport
    assert footprint(admin, temporary_learner.id) == before


def allow(client, purpose, enabled=True, allowed=True):
    tag = client.get(CONSENTS).headers["etag"]
    res = client.put(
        CONSENTS,
        json={
            "ai_enabled": enabled,
            "items": [{"purpose": purpose, "allowed": allowed, "category": CATEGORIES[purpose]}],
        },
        headers={"If-Match": tag},
    )
    data(res)
    return res.headers["etag"]


def ask(client, purpose, **overrides):
    tag = client.get(CONSENTS).headers["etag"]
    content = {"text": GOAL_TEXT} if purpose == GOAL else {"text": HELP_TEXT, "topic": TOPIC}
    return client.post(
        URL,
        json={"confirmed": True, "purpose": purpose, **content, **overrides},
        headers=headers(match=tag),
    )


@pytest.mark.parametrize("purpose", [GOAL, HELP])
def test_no_transfer_if_off_declined_revoked_private_or_read_only(
    wire, client, admin, temporary_learner, purpose
):
    wire.enable(False)
    error(ask(client, purpose), "AI_DISABLED", 503)
    wire.enable(True)
    error(ask(client, purpose), "CONSENT_REQUIRED", 403)
    allow(client, GOAL if purpose == HELP else HELP)
    error(ask(client, purpose), "CONSENT_REQUIRED", 403)
    allow(client, purpose, allowed=False)
    error(ask(client, purpose), "CONSENT_REQUIRED", 403)
    allow(client, purpose)
    error(ask(client, purpose, confirmed=False), "CONFIRM_REQUIRED", 422)
    for sentence in (
        "a@example.org",
        "月报.xlsx",
        "实测.xlsx应如何导入",
        "甲店,120,20",
        "乙店，230",
        "第一列\t第二列",
        "列名\n第二行",
        "D:\\示例\\数字",
        "https://example.invalid/test",
    ):
        res = ask(client, purpose, text=sentence)
        error(res, "PRIVATE_INPUT", 422)
        assert sentence not in res.text
    for extra in (
        {"file": "月报.xlsx"},
        {"text": "a" * 601},
        {"topic": "真实个人内容"},
        {"confirmed": "yes"},
    ):
        error(ask(client, purpose, **extra), "VALIDATION_FAILED", 422)
    allow(client, purpose, enabled=False, allowed=False)
    error(ask(client, purpose), "CONSENT_REQUIRED", 403)
    allow(client, purpose)
    enroll(admin, temporary_learner, write=False)
    error(ask(client, purpose), "FEATURE_DISABLED", 409)
    assert not wire.events and not ledger(admin, temporary_learner.id)


@pytest.mark.parametrize("purpose", [GOAL, HELP])
def test_checked_one_shot_owner_consent_and_no_automatic_adoption(
    wire, client, admin, temporary_learner, other_learner, purpose
):
    tag = allow(client, purpose)
    key = headers(match=tag)
    content = (
        {"description": GOAL_TEXT}
        if purpose == GOAL
        else {"description": HELP_TEXT, "topic": "自主学习练习"}
    )
    body = {"confirmed": True, "purpose": purpose, "text": content["description"]}
    if purpose == HELP:
        body["topic"] = content["topic"]
    result = data(client.post(URL, json=body, headers=key))
    assert result["candidate"]["title" if purpose == GOAL else "next_action"] == (
        TITLE if purpose == GOAL else ACTION
    )
    error(client.post(URL, json=body, headers=key), "ADVICE_ALREADY_REQUESTED", 409)
    path = f"{URL}/{result['analysis_id']}/check"
    assert data(client.post(path, headers=headers(match=tag))) == {"purpose": purpose}
    assert wire.events == [{"mode": "success", "purpose": purpose, "user": content}]
    allow(client, purpose, allowed=False)
    error(client.post(path, headers=headers(match=tag)), "CONSENT_REQUIRED", 403)
    new = allow(client, purpose)
    error(client.post(path, headers=headers(match=new)), "SOURCE_CHANGED", 409)
    assert ledger(admin, temporary_learner.id)[0]["state"] == "succeeded"
    enroll(admin, other_learner)
    login(client, other_learner.login())
    error(client.post(path, headers=headers(match=allow(client, purpose))), "NOT_FOUND", 404)
    assert len(wire.events) == 1


@pytest.mark.parametrize("purpose", [GOAL, HELP])
@pytest.mark.parametrize("event,state,count", [("before", "cancelled", 0), ("after", "stale", 1)])
def test_revoke_while_request_open(
    wire, client, admin, temporary_learner, purpose, event, state, count
):
    allow(client, purpose)
    setattr(wire, event, lambda: allow(client, purpose, allowed=False))
    res = ask(client, purpose)
    error(res, "CONSENT_REQUIRED", 403)
    assert "candidate" not in res.text
    assert len(wire.events) == count
    (row,) = ledger(admin, temporary_learner.id)
    assert row["state"] == state and row["handed_to_simulator"] == bool(count)


@pytest.mark.parametrize("purpose", [GOAL, HELP])
def test_failure_no_retry_no_writes_and_ledger(wire, client, admin, temporary_learner, purpose):
    allow(client, purpose)
    for mode, code in (("timeout", "AI_TIMEOUT"), ("invalid", "AI_INVALID_OUTPUT")):
        wire.mode = mode
        response = ask(client, purpose)
        error(response, code, 503)
        assert "candidate" not in response.text
    assert [event["mode"] for event in wire.events] == ["timeout", "invalid"]
    assert [r["state"] for r in ledger(admin, temporary_learner.id)] == ["uncertain", "invalid"]


@pytest.mark.parametrize("purpose", [GOAL, HELP])
def test_changed_model_and_untrusted_candidate(wire, client, admin, temporary_learner, purpose):
    tag = allow(client, purpose)
    wire.mode = "unsafe"
    error(ask(client, purpose), "AI_INVALID_OUTPUT", 503)
    wire.mode = "success"
    call = data(ask(client, purpose))["analysis_id"]
    wire.app.state.goal_provider = GoalProvider(wire.config.base_url, "test-other-model")
    error(ask(client, purpose), "CONSENT_REQUIRED", 403)
    error(client.post(f"{URL}/{call}/check", headers=headers(match=tag)), "CONSENT_REQUIRED", 403)
    assert len(wire.events) == 2
    assert [r["state"] for r in ledger(admin, temporary_learner.id)] == ["invalid", "succeeded"]
