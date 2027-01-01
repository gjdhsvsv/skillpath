"""PostgreSQL regressions for independent facts, interventions, evidence and totals."""

from datetime import date, timedelta
from uuid import uuid4

import conftest
import pytest
import test_study as study
from journal_eval import read_fixture
from sqlalchemy import text
from test_journals import JOURNALS, decisions, extract, journal
from test_study import (
    API,
    RECORDS,
    STATS,
    WORKSPACE,
    data,
    error,
    finish,
    headers,
    login,
    post,
    start,
    workspace,
)

OUTCOMES = f"{API}/outcomes"
REPORTS = f"{API}/difficulties"
d04 = study.d04
monthly = study.monthly
other_learner = conftest.temporary_learner


def manual(day, **values):
    return {"title": "独立练习", "local_day": day, "origin_key": str(uuid4()), **values}


def patch(client, path, value, **changes):
    return data(client.patch(path, json=changes, headers=headers(etag=value["etag"])))


def test_f30_it08_link_existing_hour_and_add_only_thirty_minutes(client, temporary_learner):
    """IT-08 / F30: J16 links the old hour and credits only the new half hour."""
    login(client, temporary_learner)
    day = workspace(client)["week_start"]
    period = {
        "start_day": day,
        "end_day": (date.fromisoformat(day) + timedelta(days=1)).isoformat(),
    }

    def check_day(count, seconds):
        stats = data(client.get(STATS, params=period))
        assert (stats["record_count"], stats["duration_sec"]) == (count, seconds)
        assert stats["days"] == [{"day": day, "record_count": count, "duration_sec": seconds}]

    old = data(post(client, RECORDS, manual(day, title="文件操作", duration_sec=3600)), 201)
    samples = read_fixture("test/journals.json")["cases"]
    body = next(case["text"] for case in samples if case["id"] == "J16")
    entry = journal(client, day, body)
    url = f"{JOURNALS}/{entry['id']}"
    path = url + "/extraction-decisions"
    preview = data(extract(client, entry))
    morning, afternoon = preview["items"]
    assert (morning["duration_sec"], afternoon["duration_sec"]) == (3600, 1800)
    link = {"item_id": morning["item_id"], "decision": "link", "record_id": old["id"]}
    create = {
        "item_id": afternoon["item_id"],
        "decision": "create",
        "activity": {
            "title": "Pandas",
            "local_day": day,
            "duration_sec": afternoon["duration_sec"],
        },
    }
    # Fail after the create to check that the whole batch rolls back.
    invalid = decisions(preview, create, {**link, "record_id": str(uuid4())})
    error(post(client, path, invalid), 404, "NOT_FOUND")
    assert not data(extract(client, entry))["decisions"]
    check_day(1, 3600)

    command = decisions(preview, link, create)
    result = data(post(client, path, command))
    assert result["linked"] == [old["id"]] and result["added_duration_sec"] == 1800
    (new_id,) = result["created"]
    check_day(2, 5400)
    assert data(post(client, path, command)) == result  # Fresh request key, same decisions.
    check_day(2, 5400)

    saved = data(client.get(url))
    changed = patch(client, url, saved, body=body.replace("30 分钟", "20 分钟"))
    assert changed["body"] != body and changed["extraction_id"] is None
    assert set(changed["record_ids"]) == {old["id"], new_id}
    error(post(client, path, command), 409, "SOURCE_CHANGED")
    check_day(2, 5400)
    new_path = f"{RECORDS}/{new_id}"
    added = data(client.get(new_path))
    assert (added["source"], added["duration_sec"]) == ("journal", 1800)
    patch(client, new_path, added, duration_sec=1200)
    check_day(2, 4800)
    assert data(client.get(f"{RECORDS}/{old['id']}")) == old


def test_manual_origin_concurrency_unknown_zero_correction_and_soft_delete(
    client, temporary_learner
):
    login(client, temporary_learner)
    day = workspace(client)["week_start"]
    body = manual(day)
    study.check_write_guards(client, RECORDS, body)
    left, right = study.race(
        lambda: post(client, RECORDS, body), lambda: post(client, RECORDS, body)
    )
    value = data(left, 201)
    assert value == data(right, 201)
    assert value["source"] == "manual" and value["duration_sec"] is None and not value["task_id"]
    assert data(client.get(WORKSPACE))["recent"]["duration_sec"] is None
    error(post(client, RECORDS, {**body, "duration_sec": 10}), 409, "ORIGIN_CONFLICT")
    for seconds in [0, 600, 600]:
        data(post(client, RECORDS, manual(day, duration_sec=seconds)), 201)
    stats = data(client.get(STATS))
    assert (stats["record_count"], stats["duration_sec"], stats["unknown_count"]) == (4, 1200, 1)
    path = f"{RECORDS}/{value['id']}"
    error(
        client.patch(path, json={"note": "a\x00b"}, headers=headers(etag=value["etag"])),
        422,
        "VALIDATION_FAILED",
    )
    revised = patch(client, path, value, duration_sec=300, position="第 18 页", note="独立笔记")
    assert revised["duration_sec"] == 300 and data(client.get(STATS))["unknown_count"] == 0
    assert data(client.get(STATS))["duration_sec"] == 1500
    revised = patch(client, path, revised, duration_sec=None)
    assert revised["duration_sec"] is None
    error(client.delete(path, headers=headers()), 428, "PRECONDITION_REQUIRED")
    error(client.delete(path, headers=headers(etag=value["etag"])), 412, "VERSION_MISMATCH")
    delete = headers(etag=revised["etag"])
    assert client.delete(path, headers=delete).status_code == 204
    assert client.delete(path, headers=delete).status_code == 204
    error(client.get(path), 404, "NOT_FOUND")
    error(post(client, RECORDS, body), 409, "RECORD_DELETED")
    after = data(client.get(STATS))
    assert (after["record_count"], after["duration_sec"], after["unknown_count"]) == (3, 1200, 0)
    assert workspace(client)["record_count"] == 3


def test_f37_shared_facts_and_knowledge_flags_scoped_to_owner(
    client,
    admin,
    temporary_learner,
    other_learner,
):
    tasks = study.seed_d04(client, admin, temporary_learner, shared_done=False)
    home = data(client.get(WORKSPACE))
    day = home["study"]["week_start"]
    a, b = [g["id"] for g in home["goals"]]
    shared = data(
        post(
            client,
            RECORDS,
            manual(
                day,
                goal_ids=[a, b],
                task_id=tasks["读取表格"],
                topic_ids=["py.files"],
                duration_sec=600,
            ),
        ),
        201,
    )
    assert shared["goal_count"] == 2
    for gid in (a, b):
        data(post(client, RECORDS, manual(day, goal_ids=[gid], duration_sec=600)), 201)
    data(post(client, RECORDS, manual(day, goal_ids=[a])), 201)
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level,needs_review,review_requested)
            VALUES(:uid,'py.files','struggling',true,false),(:uid,'py.read','applied',false,true),
                  (:other,'py.files','understood',false,true)
        """),
            {"uid": temporary_learner.id, "other": other_learner.id},
        )
        db.execute(
            text("""
            INSERT INTO knowledge_evidence(user_id,topic_code,level,reason,created_at)
            VALUES(:uid,'py.files','struggling','合成依据',CAST(:day AS date)+time '12:00')
        """),
            {"uid": temporary_learner.id, "day": day},
        )
    stats = data(client.get(STATS))
    assert (stats["duration_sec"], stats["record_count"], stats["unknown_count"]) == (1800, 4, 1)
    assert stats["completed_count"] == 0 and stats["task_count"] == len(tasks)
    assert stats["knowledge"] == {
        "unknown": 0,
        "learning": 0,
        "struggling": 1,
        "understood": 0,
        "applied": 1,
        "needs_review": 1,
        "review_requested": 1,
        "evidence_count": 1,
    }
    for gid in (a, b):
        scoped = data(client.get(STATS, params={"goal_id": gid}))
        assert scoped["duration_sec"] == 1200 and len(scoped["goals"]) == 1
        assert scoped["unknown_count"] == int(gid == a)
        assert scoped["knowledge"]["struggling"] == 1 and scoped["knowledge"]["applied"] == 0
        assert scoped["knowledge"]["evidence_count"] == 1
        assert scoped["completed_count"] == 0
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET state='paused' WHERE user_id=:uid AND public_id=:id"),
            {"uid": temporary_learner.id, "id": a},
        )
        db.execute(
            text("""
            UPDATE task_goals l SET skipped=true,removed=true FROM goals g
            WHERE g.user_id=:uid AND (g.user_id,g.id)=(l.user_id,l.goal_id) AND g.public_id=:id
        """),
            {"uid": temporary_learner.id, "id": a},
        )
    error(post(client, RECORDS, manual(day, goal_ids=[a])), 409, "STATE_CONFLICT")
    assert data(client.get(STATS, params={"goal_id": a}))["duration_sec"] == 1200
    assert data(client.get(f"{RECORDS}/{shared['id']}"))["goal_count"] == 2
    login(client, other_learner)
    error(client.get(STATS, params={"goal_id": a}), 404, "NOT_FOUND")
    assert not data(client.get(RECORDS, params={"goal_id": a}))["items"]
    error(
        client.delete(f"{RECORDS}/{shared['id']}", headers=headers(etag=shared["etag"])),
        404,
        "NOT_FOUND",
    )
    error(post(client, RECORDS, manual(day, task_id=tasks["读取表格"])), 422, "INVALID_REFERENCE")
    error(post(client, RECORDS, manual(day, goal_ids=[b])), 422, "INVALID_REFERENCE")


def test_deleted_shared_completion_counts_once_for_review_and_respects_owner(
    client, d04, admin, temporary_learner, other_learner
):
    before = data(client.get(STATS))
    assert (before["completed_count"], before["needs_review_count"]) == (1, 0)
    shared = next(
        item for item in data(client.get(RECORDS))["items"] if item["task_id"] == d04["读取表格"]
    )
    assert len(shared["goal_ids"]) == 2
    path = f"{RECORDS}/{shared['id']}"
    assert client.delete(path, headers=headers(etag=shared["etag"])).status_code == 204
    changed = data(client.get(STATS))
    assert changed["fact_rev"] != before["fact_rev"]
    assert changed["task_count"] == before["task_count"]
    assert (changed["completed_count"], changed["needs_review_count"]) == (0, 1)
    for goal in changed["goals"]:
        assert (goal["completed_count"], goal["needs_review_count"]) == (0, 1)
        scoped = data(client.get(STATS, params={"goal_id": goal["id"]}))
        assert scoped["goals"] == [goal]
        assert (scoped["completed_count"], scoped["needs_review_count"]) == (0, 1)
    assert changed["knowledge"]["needs_review"] == before["knowledge"]["needs_review"]

    login(client, other_learner)
    assert data(client.get(STATS))["needs_review_count"] == 0
    error(client.get(STATS, params={"goal_id": shared["goal_ids"][0]}), 404, "NOT_FOUND")
    login(client, temporary_learner)
    try:
        data(
            post(
                client,
                f"{API}/recycle-bin/record/{shared['id']}/decisions",
                {"decision": "restore", "version": shared["version"] + 1},
            )
        )
        restored = data(client.get(STATS))
        assert (restored["completed_count"], restored["needs_review_count"]) == (1, 0)
        assert restored["goals"] == before["goals"]
    finally:
        with admin.begin() as db:
            db.execute(
                text("DELETE FROM account_events WHERE actor_id=:uid"),
                {"uid": temporary_learner.id},
            )


def test_manual_validation_and_non_learning_goal_states(client, d04, admin, temporary_learner):
    home = data(client.get(WORKSPACE))
    day = home["study"]["week_start"]
    for invalid in (
        {"duration_sec": True},
        {"duration_sec": -1},
        {"duration_sec": 86401},
        {"local_day": "9999-12-31"},
        {"title": " "},
        {"item_id": "missing-item"},
        {"topic_ids": ["missing"]},
        {"topic_ids": ["py.files", "py.files"]},
        {"session_id": str(uuid4())},
        {"user_id": temporary_learner.id},
    ):
        assert post(client, RECORDS, manual(day, **invalid)).status_code == 422
    for state in ("pending", "paused", "completed", "archived", "trashed"):
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE goals SET state=:state,deleted_at=CASE WHEN :state='trashed' THEN now() END
                WHERE user_id=:uid
            """),
                {"state": state, "uid": temporary_learner.id},
            )
        error(post(client, RECORDS, manual(day, task_id=d04["筛选数据"])), 422, "INVALID_REFERENCE")
        error(
            post(client, RECORDS, manual(day, goal_ids=[home["goals"][0]["id"]])),
            409,
            "STATE_CONFLICT",
        )
    assert data(client.get(STATS))["record_count"] == home["study"]["record_count"]


def test_difficulty_multi_cause_followup_preserves_original_and_resolution(
    client,
    monthly,
    admin,
    temporary_learner,
    other_learner,
):
    session = start(client, monthly["py.files"])
    body = {
        "session_id": session["id"],
        "category": "knowledge",
        "description": "示例与实操有差异",
        "categories": ["knowledge", "practice", "time", "practice"],
        "review_auth_rev": 0,
    }
    key = str(uuid4())
    issue = data(post(client, REPORTS, body, key), 201)
    assert data(post(client, REPORTS, body, key), 201) == issue
    assert issue["categories"] == ["knowledge", "practice", "time"]
    assert issue["topic_id"] == "py.files" and issue["item_id"] and issue["item_title"]
    assert issue["job_id"] is None and len(workspace(client)["difficulties"]) == 1
    record = finish(client, session, "partial", duration_sec=120)
    url = f"{REPORTS}/{issue['id']}"
    linked = patch(client, url, issue, record_id=record["id"])
    assert linked["source_version"] == issue["source_version"]
    assert data(client.get(REPORTS, params={"topic_id": "py.files"}))["items"] == [linked]
    action = {"action": "换表重新练习", "result": "已能找到列名"}
    conditions = headers(etag=linked["etag"])
    followed = data(client.patch(url, json=action, headers=conditions))
    assert data(client.patch(url, json=action, headers=conditions)) == followed
    assert len(followed["actions"]) == 1 and followed["actions"][0]["action"] == action["action"]
    assert followed["state"] == "open" and followed["description"] == body["description"]
    error(
        client.patch(url, json=action, headers=headers(etag=issue["etag"])), 412, "VERSION_MISMATCH"
    )
    refused = patch(client, url, followed, decision="reject")
    assert refused["advice"] is None and refused["advice_rejected"]
    closed = patch(client, url, refused, action="独立重做", state="resolved", result="已解决")
    assert closed["state"] == "resolved" and closed["resolution"] == "已解决"
    assert len(closed["actions"]) == 2 and closed["source_version"] == issue["source_version"] + 1
    assert not workspace(client)["difficulties"]
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM knowledge_status WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )
            == 0
        )
    login(client, other_learner)
    error(client.get(url), 404, "NOT_FOUND")
    error(client.patch(url, json=action, headers=headers(etag=closed["etag"])), 404, "NOT_FOUND")


def test_all_local_advice_types_are_distinct_and_do_not_change_knowledge(client, temporary_learner):
    login(client, temporary_learner)
    day = workspace(client)["week_start"]
    choices = data(client.get(f"{API}/journal-options"))
    material = choices["materials"][0]
    entry = data(
        post(client, RECORDS, manual(day, topic_ids=["py.files"], item_id=material["id"])), 201
    )
    assert entry["item_id"] == material["id"]
    before = data(client.get(STATS))
    seen = set()
    for category in (
        "knowledge",
        "practice",
        "prerequisite",
        "resource",
        "time",
        "environment",
        "condition",
        "motivation",
    ):
        value = data(
            post(
                client,
                REPORTS,
                {"record_id": entry["id"], "categories": [category], "review_auth_rev": 0},
            ),
            201,
        )
        assert value["topic_id"] == "py.files" and value["category"] == category
        assert value["item_id"] == material["id"] and value["item_title"] in material["title"]
        assert value["job_id"] is None and value["advice"] not in seen
        seen.add(value["advice"])
    free = data(post(client, REPORTS, {"record_id": entry["id"], "description": "自由描述"}), 201)
    assert free["category"] == "other" and free["session_id"] is None
    other = data(post(client, RECORDS, manual(day)), 201)
    error(
        client.patch(
            f"{REPORTS}/{free['id']}",
            json={"record_id": other["id"]},
            headers=headers(etag=free["etag"]),
        ),
        409,
        "RECORD_MISMATCH",
    )
    assert before["knowledge"] == data(client.get(STATS))["knowledge"]


def test_outcome_sources_archiving_editing_deletion_and_owner(client, d04, other_learner):
    home = data(client.get(WORKSPACE))
    a, b = [g["id"] for g in home["goals"]]
    day = home["study"]["week_start"]
    before = data(client.get(STATS))
    body = {
        "kind": "project",
        "goal_id": a,
        "title": "月报",
        "origin": "reference",
        "url": "https://example.org/work",
        "topic_ids": ["py.files"],
        "local_day": day,
    }
    study.check_write_guards(client, OUTCOMES, body)
    key = str(uuid4())
    item = data(post(client, OUTCOMES, body, key), 201)
    assert data(post(client, OUTCOMES, body, key), 201) == item
    path = f"{OUTCOMES}/{item['id']}"
    assert item["goal_id"] == a and item["origin"] == "reference"
    assert data(client.get(STATS, params={"goal_id": a}))["outcome_count"] == 1
    assert data(client.get(STATS, params={"goal_id": b}))["outcome_count"] == 0
    archived = patch(client, path, item, archived=True)
    assert data(client.get(OUTCOMES, params={"archived": True, "goal_id": a}))["items"] == [
        archived
    ]
    assert not data(client.get(OUTCOMES, params={"archived": False}))["items"]
    error(
        client.patch(path, json={"url": None}, headers=headers(etag=archived["etag"])),
        422,
        "VALIDATION_FAILED",
    )
    revised = patch(client, path, archived, url=None, origin="self", description="独立完成")
    assert revised["archived"] and revised["url"] is None
    assert data(client.get(WORKSPACE))["goals"] == home["goals"]
    error(client.delete(path, headers=headers(etag=item["etag"])), 412, "VERSION_MISMATCH")
    deletion = headers(etag=revised["etag"])
    assert client.delete(path, headers=deletion).status_code == 204
    assert client.delete(path, headers=deletion).status_code == 204
    error(client.get(path), 404, "NOT_FOUND")
    assert data(client.get(STATS)) == before
    saved = data(post(client, OUTCOMES, {**body, "kind": "exam"}), 201)
    login(client, other_learner)
    path = f"{OUTCOMES}/{saved['id']}"
    assert not data(client.get(OUTCOMES))["items"]
    error(client.get(path), 404, "NOT_FOUND")
    error(client.delete(path, headers=headers(etag=saved["etag"])), 404, "NOT_FOUND")
    error(post(client, OUTCOMES, body), 422, "INVALID_REFERENCE")


@pytest.mark.parametrize(
    "url",
    [None, "javascript:alert(1)", "file:///tmp/demo", "https://x@example.org/a", "//example.org"],
)
def test_outcome_requires_a_checkable_reference(client, temporary_learner, url):
    login(client, temporary_learner)
    body = {
        "title": "里程碑",
        "kind": "milestone",
        "origin": "reference",
        "description": "自主完成",
        "url": url,
    }
    error(post(client, OUTCOMES, body), 422, "VALIDATION_FAILED")
    assert not data(client.get(OUTCOMES))["items"]
