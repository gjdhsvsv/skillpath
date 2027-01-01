"""M4 feedback, independent review and account boundaries for temporary learners."""

from uuid import uuid4

import conftest
import pytest
import test_study as study
from sqlalchemy import text
from test_study import (
    API,
    RECOMMENDATIONS,
    RECORDS,
    SESSIONS,
    data,
    error,
    finish,
    fragment,
    headers,
    login,
    post,
    start,
    transition,
    workspace,
)

DIFFICULTIES = f"{API}/difficulties"
d04 = study.d04
at = study.at
# Register a second function-scoped instance with its own cleanup, never a shared account.
other_learner = conftest.temporary_learner


def reports(client, **query):
    return data(client.get(DIFFICULTIES, params=query))["items"]


def test_difficulty_requires_exactly_one_source_even_when_both_match(client, d04):
    session = start(client, d04["筛选数据"])
    record = finish(client, session, "partial", duration_sec=120)
    both = {"session_id": session["id"], "record_id": record["id"]}
    for source in ({}, both):
        response = post(client, DIFFICULTIES, {"category": "knowledge", **source})
        error(response, 422, "VALIDATION_FAILED")
    assert not reports(client)
    assert data(client.get(f"{RECORDS}/{record['id']}")) == record


@pytest.mark.parametrize("operation", ["start", "resume", "settle"])
def test_resolved_knowledge_review_only_allows_settling_time_already_spent(
    client, d04, at, operation
):
    at("2026-12-22 18:00")
    original = transition(client, start(client, d04["筛选数据"]), "pause")
    body = {"session_id": original["id"], "category": "knowledge", "description": "筛选条件"}
    issue = data(post(client, DIFFICULTIES, body), 201)
    (pick,) = fragment(client, difficulty_id=issue["id"])["items"]
    choice = {"recommendation_id": pick["recommendation_id"]}
    review = data(post(client, SESSIONS, choice), 201)
    at("2026-12-22 18:04")
    paused = transition(client, review, "pause")
    assert paused["elapsed_sec"] == 240 and paused["estimated_min"] == 12
    path = f"{DIFFICULTIES}/{issue['id']}"
    tag = client.get(path).headers["etag"]
    resolved = data(client.patch(path, json={"state": "resolved"}, headers=headers(etag=tag)))
    assert resolved["state"] == "resolved" and resolved["advice"] is None
    assert not fragment(client, difficulty_id=issue["id"])["items"]
    url = f"{SESSIONS}/{review['id']}"
    saved = data(client.get(url))
    before = workspace(client)
    if operation == "settle":
        record = finish(client, saved, "partial", duration_mode="corrected", duration_sec=240)
        assert record["recommendation_id"] == issue["id"] and record["duration_sec"] == 240
        after = workspace(client)
        assert after["duration_sec"] == before["duration_sec"] + 240
        assert after["record_count"] == before["record_count"] + 1
        assert data(client.get(url))["state"] == "settled"
    else:
        if operation == "start":
            refused = post(client, SESSIONS, choice)
        else:
            request = {"version": saved["version"], "action": "resume"}
            refused = post(client, f"{url}/transitions", request)
        error(refused, 409, "STATE_CONFLICT")
        assert data(client.get(url)) == saved and saved["state"] == "paused"
        assert workspace(client) == before
    assert data(client.get(f"{SESSIONS}/{original['id']}"))["state"] == "paused"
    assert data(client.get(path))["state"] == "resolved"


def test_link_only_the_original_session_then_resolve(client, d04, admin, temporary_learner):
    session = start(client, d04["筛选数据"])
    body = {
        "session_id": session["id"],
        "category": "knowledge",
        "description": "不同门店的金额列名不一致",
    }
    study.check_write_guards(client, DIFFICULTIES, body)
    key = str(uuid4())
    issue = data(post(client, DIFFICULTIES, body, key), 201)
    retry = post(client, DIFFICULTIES, body, key)
    assert data(retry, 201) == issue and retry.headers["Idempotency-Replayed"] == "true"
    assert issue["record_id"] is None and issue["state"] == "open" and issue["advice"]
    assert issue["task_id"] == session["task_id"] and issue["description"] == body["description"]
    assert reports(client, session_id=session["id"]) == [issue]
    assert workspace(client)["difficulties"] == [issue]
    record = finish(client, session, "partial", duration_sec=240)
    other = finish(client, start(client, session["task_id"]), "partial", duration_sec=240)
    login(client, temporary_learner)
    url = f"{DIFFICULTIES}/{issue['id']}"
    detail = client.get(url)
    assert data(detail) == issue
    tag = detail.headers["etag"]
    link = {"record_id": record["id"]}
    wrong = {"record_id": other["id"]}
    study.check_write_guards(client, url, link, etag=tag)
    error(client.patch(url, json=link, headers=headers()), 428, "PRECONDITION_REQUIRED")
    mismatch = client.patch(url, json=wrong, headers=headers(etag=tag))
    error(mismatch, 409, "RECORD_MISMATCH")
    assert data(client.get(url)) == issue

    conditions = headers(etag=tag)
    response = client.patch(url, json=link, headers=conditions)
    linked = data(response)
    current = response.headers["etag"]
    assert current != tag and linked["version"] == issue["version"] + 1
    assert linked["source_version"] == issue["source_version"]
    assert linked["record_id"] == record["id"] and linked["session_id"] == session["id"]
    replay = client.patch(url, json=link, headers=conditions)
    assert data(replay) == linked and replay.headers["Idempotency-Replayed"] == "true"
    assert data(client.patch(url, json=link, headers=headers(etag=current))) == linked
    error(client.patch(url, json=wrong, headers=headers(etag=current)), 409, "RECORD_MISMATCH")
    assert reports(client, record_id=record["id"], state="open") == [linked]
    assert not reports(client, record_id=other["id"])
    with admin.connect() as db:
        rows = db.execute(
            text("""
                SELECT d.id::text, r.public_id::text FROM difficulties d
                JOIN study_records r ON (d.user_id,d.session_id,d.record_id)=(r.user_id,r.session_id,r.id)
                WHERE d.user_id=:uid
            """),
            {"uid": temporary_learner.id},
        ).all()
    assert rows == [(issue["id"], record["id"])]

    choice = {
        "scene": "fragment",
        "device": "phone",
        "available_min": 15,
        "difficulty_id": issue["id"],
    }
    study.check_write_guards(client, RECOMMENDATIONS, choice)
    choice_key = str(uuid4())
    pick = data(post(client, RECOMMENDATIONS, choice, choice_key))
    assert [item["recommendation_id"] for item in pick["items"]] == [issue["id"]]
    resolution = {"state": "resolved", "result": "已核对两张表的列名"}
    error(client.patch(url, json=resolution, headers=headers(etag=tag)), 412, "VERSION_MISMATCH")
    resolved = data(client.patch(url, json=resolution, headers=headers(etag=current)))
    assert resolved["state"] == "resolved" and resolved["advice"] is None
    assert resolved["source_version"] == linked["source_version"] + 1
    assert resolved["description"] == body["description"] and resolved["record_id"] == record["id"]
    assert not workspace(client)["difficulties"] and reports(client, state="resolved") == [resolved]
    error(post(client, RECOMMENDATIONS, choice, choice_key), 409, "PLAN_STALE")
    assert not data(post(client, RECOMMENDATIONS, choice))["items"]
    assert post(client, SESSIONS, {"recommendation_id": issue["id"]}).status_code == 409


def test_phone_review_is_separate_from_paused_exercise_and_counted_once(client, d04):
    task = d04["筛选数据"]
    original = start(client, task)
    report = {"session_id": original["id"], "category": "knowledge", "description": "筛选条件"}
    issue = data(post(client, DIFFICULTIES, report), 201)
    paused = transition(client, original, "pause", position="已选金额列")
    before = workspace(client)
    main = next(t for t in before["tasks"] if t["task_id"] == task and not t["recommendation_id"])
    assert main["device"] == "computer" and main["estimated_min"] == 45
    assert before["tasks"][0]["recommendation_id"] is None
    choices = fragment(client)
    (review,) = choices["items"]
    assert review["recommendation_id"] == issue["id"] and review["task_id"] == task
    assert review["estimated_min"] == 12 and review["device"] in ("any", "phone")
    assert review["completion_rule"] and review["material"] and review["reason"]
    assert fragment(client, goal_id=main["goal_ids"][0], difficulty_id=issue["id"]) == choices
    assert not fragment(client, task_id=d04["写入工作表"])["items"]

    entry = {"recommendation_id": issue["id"]}
    learning = data(post(client, SESSIONS, entry), 201)
    assert learning["id"] != original["id"] and learning["recommendation_id"] == issue["id"]
    assert data(post(client, SESSIONS, entry))["id"] == learning["id"]
    opened = data(client.get(SESSIONS))["items"]
    assert {s["id"]: s["state"] for s in opened} == {
        original["id"]: "paused",
        learning["id"]: "running",
    }
    resume = {"action": "resume", "version": paused["version"]}
    assert post(client, f"{SESSIONS}/{original['id']}/transitions", resume).status_code == 409
    path = f"{SESSIONS}/{learning['id']}/finish"
    body = {"version": learning["version"], "result": "completed", "duration_mode": "estimated"}
    key = str(uuid4())
    record = data(post(client, path, body, key), 201)
    assert record["duration_sec"] == 720 and record["recommendation_id"] == issue["id"]
    assert record["task_id"] == task and record["session_id"] == learning["id"]
    assert data(post(client, path, body, key), 201) == record
    error(post(client, path, body), 409, "SESSION_ALREADY_SETTLED")
    assert post(client, SESSIONS, entry).status_code == 409
    assert not fragment(client, difficulty_id=issue["id"])["items"]
    after = workspace(client)
    assert after["record_count"] == before["record_count"] + 1
    assert after["duration_sec"] == before["duration_sec"] + 720
    assert after["sessions"] == [paused]
    assert (
        after["tasks"][0]["task_id"] == task and after["tasks"][0]["position"] == paused["position"]
    )
    assert d04["分组汇总"] not in {t["task_id"] for t in after["tasks"]}
    resumed = transition(client, paused, "resume")
    assert resumed["id"] == original["id"] and resumed["position"] == paused["position"]
    finish(client, resumed, "completed", duration_sec=300)
    assert d04["分组汇总"] in {t["task_id"] for t in workspace(client)["tasks"]}


def test_failed_feedback_can_be_retried_without_resettling_or_creating_a_review(client, d04):
    task = d04["筛选数据"]
    session = start(client, task)
    record = finish(client, session, "partial", duration_sec=1800, position="选择门店列")
    before = workspace(client)
    note = {"record_id": record["id"], "description": "通勤时没有电脑"}
    key = str(uuid4())
    invalid = post(client, DIFFICULTIES, {**note, "category": "unknown"}, key)
    assert invalid.status_code == 422 and not reports(client)
    path = f"{RECORDS}/{record['id']}"
    detail = client.get(path)
    assert data(detail) == record
    valid = {**note, "category": "environment"}
    issue = data(post(client, DIFFICULTIES, valid, key), 201)
    assert issue["session_id"] == session["id"] and issue["record_id"] == record["id"]
    assert issue["advice"] and issue["category"] == "environment"
    assert data(post(client, DIFFICULTIES, valid, key), 201) == issue
    assert reports(client) == [issue]
    after = workspace(client)
    assert after["record_count"] == before["record_count"]
    assert after["duration_sec"] == before["duration_sec"]
    assert post(client, SESSIONS, {"recommendation_id": issue["id"]}).status_code == 409
    for device in ("phone", "computer"):
        empty = fragment(client, device, task_id=task)
        assert not empty["items"] and empty["gaps"]

    # Studying 30 of 45 minutes does not imply that 15 remain. A learner estimate does.
    update = client.patch(
        path, json={"remaining_min": 12}, headers=headers(etag=detail.headers["etag"])
    )
    assert data(update)["duration_sec"] == 1800
    (match,) = fragment(client, "computer", task_id=task)["items"]
    assert match["estimate_source"] == "user" and match["estimated_min"] == 12
    assert match["recommendation_id"] is None and match["scope_kind"] == "task"
    assert not fragment(client, "phone", task_id=task)["items"]


def test_feedback_session_record_and_recommendation_ownership(
    client, d04, admin, temporary_learner, other_learner
):
    assert temporary_learner.id != other_learner.id
    owner_session = start(client, d04["筛选数据"])
    report = {"category": "knowledge", "session_id": owner_session["id"]}
    issue = data(post(client, DIFFICULTIES, report), 201)
    owner_record = finish(client, owner_session, "partial", duration_sec=120)
    problem = f"{DIFFICULTIES}/{issue['id']}"
    record = f"{RECORDS}/{owner_record['id']}"
    session = f"{SESSIONS}/{owner_session['id']}"
    owner_tag = client.get(problem).headers["etag"]
    record_tag = client.get(record).headers["etag"]

    other = study.seed_d04(client, admin, other_learner)
    other_session = start(client, other["筛选数据"])
    other_record = finish(client, other_session, "partial", duration_sec=300)
    before = workspace(client)
    for url in (problem, session, record):
        error(client.get(url), 404, "NOT_FOUND")
    assert not reports(client, session_id=owner_session["id"])
    assert owner_record["id"] not in {r["id"] for r in data(client.get(RECORDS))["items"]}
    error(post(client, DIFFICULTIES, report), 404, "NOT_FOUND")
    foreign = {"category": "environment", "record_id": owner_record["id"]}
    error(post(client, DIFFICULTIES, foreign), 404, "NOT_FOUND")
    error(post(client, SESSIONS, {"recommendation_id": issue["id"]}), 404, "NOT_FOUND")
    error(post(client, SESSIONS, {"task_id": d04["筛选数据"]}), 404, "NOT_FOUND")
    query = {
        "scene": "fragment",
        "device": "phone",
        "available_min": 15,
        "difficulty_id": issue["id"],
    }
    error(post(client, RECOMMENDATIONS, query), 404, "NOT_FOUND")
    for url, body, tag in (
        (record, {"duration_sec": 999}, record_tag),
        (problem, {"state": "resolved"}, owner_tag),
    ):
        error(client.patch(url, json=body, headers=headers(etag=tag)), 404, "NOT_FOUND")
    assert workspace(client) == before

    login(client, temporary_learner)
    wrong = {"record_id": other_record["id"]}
    error(client.patch(problem, json=wrong, headers=headers(etag=owner_tag)), 404, "NOT_FOUND")
    assert data(client.get(problem)) == issue
    assert data(client.get(record)) == owner_record
