"""Offline journal, draft and extraction regressions on isolated PostgreSQL learners."""

from uuid import uuid4

import conftest
import pytest
import test_study as study
from sqlalchemy import text
from test_study import API, RECORDS, STATS, data, error, headers, login, post, workspace

DRAFTS = f"{API}/working-drafts"
JOURNALS = f"{API}/journals"
DIFFICULTIES = f"{API}/difficulties"
other_learner = conftest.temporary_learner


@pytest.fixture
def day(client, temporary_learner):
    login(client, temporary_learner)
    return workspace(client)["week_start"]


def create_draft(client, path, content, base=None):
    return client.put(
        path,
        json={"content": content, "base_version": base},
        headers={**headers(), "If-None-Match": "*"},
    )


def journal(client, day, body, **fields):
    return data(post(client, JOURNALS, {"local_day": day, "body": body, **fields}), 201)


def extract(client, value, **fields):
    return post(
        client,
        f"{JOURNALS}/{value['id']}/extractions",
        {"confirmed": True, "source_version": value["version"], **fields},
    )


def decisions(preview, *items):
    return {
        "source_version": preview["source_version"],
        "extraction_id": preview["extraction_id"],
        "items": list(items),
    }


@pytest.mark.parametrize("kind", ["journal", "note", "calendar", "outcome"])
def test_draft_versions_survive_login_but_never_cross_accounts(
    client,
    day,
    kind,
    temporary_learner,
    other_learner,
):
    key = day if kind == "calendar" else str(uuid4())
    path = f"{DRAFTS}/{kind}/{key}"
    body = {"content": {"body": "仅用于合成用例", "cells": [1, 2]}, "base_version": 3}
    error(client.put(path, json=body, headers=headers()), 428, "PRECONDITION_REQUIRED")
    creation = {**headers(), "If-None-Match": "*"}
    first = client.put(path, json=body, headers=creation)
    draft = data(first, 201)
    assert draft["version"] == 1 and draft["etag"] == first.headers["etag"]
    assert data(client.put(path, json=body, headers=creation), 201) == draft
    error(create_draft(client, path, body["content"], 3), 412, "VERSION_MISMATCH")
    login(client, other_learner)
    error(client.get(path), 404, "NOT_FOUND")
    error(client.delete(path, headers=headers(etag=draft["etag"])), 404, "NOT_FOUND")
    assert data(client.get(DRAFTS, params={"kind": kind})) == []
    mine = data(create_draft(client, path, {"body": "另一人"}, 3), 201)
    assert mine["etag"] != draft["etag"]
    login(client, temporary_learner)
    assert data(client.get(path)) == draft
    updated = {**body, "content": {"body": "新版本"}}
    edit = headers(etag=draft["etag"])
    latest = data(client.put(path, json=updated, headers=edit))
    assert latest["version"] == 2 and latest["base_version"] == 3
    error(client.put(path, json=body, headers=creation), 409, "SOURCE_CHANGED")
    error(client.put(path, json=body, headers=headers(etag=draft["etag"])), 412, "VERSION_MISMATCH")
    error(
        client.put(path, json={**body, "base_version": 4}, headers=headers(etag=latest["etag"])),
        409,
        "SOURCE_CHANGED",
    )
    error(client.delete(path, headers=headers(etag=draft["etag"])), 412, "VERSION_MISMATCH")
    assert data(client.get(path)) == latest
    delete = headers(etag=latest["etag"])
    assert client.delete(path, headers=delete).status_code == 204
    replacement = data(create_draft(client, path, {"body": "重建"}), 201)
    assert replacement["etag"] != draft["etag"]
    assert client.delete(path, headers=delete).status_code == 204
    assert data(client.get(path)) == replacement


def test_working_draft_list_and_validation(client, day):
    path = f"{DRAFTS}/journal"
    for k in ["a", "b"]:
        data(create_draft(client, f"{path}/{k}", {"body": "列表不显示正文"}), 201)
    page = client.get(DRAFTS, params={"kind": "journal", "limit": 1})
    (first,) = data(page)
    assert "content" not in first and "列表不显示正文" not in page.text
    more = data(
        client.get(
            DRAFTS,
            params={"kind": "journal", "limit": 1, "cursor": page.json()["meta"]["next_cursor"]},
        )
    )
    assert {first["key"], more[0]["key"]} == {"a", "b"}
    error(client.get(DRAFTS, params={"cursor": "broken"}), 422, "VALIDATION_FAILED")
    for k in ("goal", "unknown"):
        error(create_draft(client, f"{DRAFTS}/{k}/a", {}), 422, "VALIDATION_FAILED")
    error(create_draft(client, f"{path}/x", {"body": "长" * 50000}), 422, "VALIDATION_FAILED")
    error(create_draft(client, f"{path}/x", {"body": "x\x00y"}), 422, "VALIDATION_FAILED")
    invalid = create_draft(client, f"{path}/x", {"fields": [{"current_password": "invalid-field"}]})
    error(invalid, 422, "VALIDATION_FAILED")
    assert "invalid-field" not in invalid.text
    response = client.put(
        f"{path}/x",
        json={"content": {}},
        headers={**headers(), "If-None-Match": "*", "X-CSRF-Token": "invalid"},
    )
    error(response, 403, "CSRF_INVALID")


def test_journal_draft_atomic_consume_stale_edit_and_lost_response(client, day, temporary_learner):
    path = f"{DRAFTS}/journal/new"
    content = {"body": "练习 20 分钟", "local_day": day}
    first = data(create_draft(client, path, content), 201)
    newer = {**content, "title": "核对列名"}
    current = data(client.put(path, json={"content": newer}, headers=headers(etag=first["etag"])))
    stale = {**content, "draft": {"key": "new", "etag": first["etag"]}}
    error(post(client, JOURNALS, stale), 409, "SOURCE_CHANGED")
    assert data(client.get(path)) == current and not data(client.get(JOURNALS))["items"]
    body = {**newer, "draft": {"key": "new", "etag": current["etag"]}}
    error(post(client, JOURNALS, {**body, "record_ids": [str(uuid4())]}), 422, "INVALID_REFERENCE")
    assert data(client.get(path)) == current
    key = str(uuid4())
    value = data(post(client, JOURNALS, body, key), 201)
    login(client, temporary_learner)
    assert data(post(client, JOURNALS, body, key), 201) == value
    error(client.get(path), 404, "NOT_FOUND")
    (brief,) = data(client.get(JOURNALS))["items"]
    assert "body" not in brief
    url = f"{JOURNALS}/{value['id']}"
    copy_path = f"{DRAFTS}/journal/{value['id']}"
    copy = data(create_draft(client, copy_path, content, value["version"]), 201)
    updated = data(
        client.patch(url, json={"title": "另一窗口修改"}, headers=headers(etag=value["etag"]))
    )
    edit = {"body": "原窗口改动", "draft": {"key": value["id"], "etag": copy["etag"]}}
    error(
        client.patch(url, json=edit, headers=headers(etag=value["etag"])), 412, "VERSION_MISMATCH"
    )
    error(
        client.patch(url, json=edit, headers=headers(etag=updated["etag"])), 409, "SOURCE_CHANGED"
    )
    assert data(client.get(copy_path)) == copy and data(client.get(url)) == updated


def test_reopening_draft_cannot_remove_new_extraction_links(client, day, temporary_learner):
    value = journal(client, day, "练习 20 分钟。")
    url = f"{JOURNALS}/{value['id']}"
    path = f"{DRAFTS}/journal/{value['id']}"
    preview = data(extract(client, value))
    # The extraction already exists when A opens the editor. Only the links change later.
    original = data(client.get(url))
    content = {"body": "窗口 A 未提交的改动", "record_ids": [], "base_etag": original["etag"]}
    draft = data(create_draft(client, path, content, original["version"]), 201)
    decision = {
        "item_id": preview["items"][0]["item_id"],
        "action": "create",
        "local_day": day,
        "duration_sec": 1200,
    }
    applied = data(post(client, url + "/extraction-decisions", decisions(preview, decision)))

    login(client, temporary_learner)
    current = data(client.get(url))
    assert (
        current["record_ids"] == applied["created_record_ids"] and len(current["record_ids"]) == 1
    )
    assert current["version"] == original["version"]
    assert current["extraction_id"] == original["extraction_id"]
    assert current["etag"] != original["etag"]
    assert data(client.get(path))["content"]["base_etag"] == original["etag"]
    edit = {
        "body": content["body"],
        "record_ids": [],
        "draft": {"key": value["id"], "etag": draft["etag"]},
    }
    error(
        client.patch(url, json=edit, headers=headers(etag=original["etag"])),
        412,
        "VERSION_MISMATCH",
    )
    error(
        client.patch(url, json=edit, headers=headers(etag=current["etag"])), 409, "SOURCE_CHANGED"
    )
    rebased = {
        "base_version": current["version"],
        "content": {**content, "base_etag": current["etag"]},
    }
    error(
        client.put(path, json=rebased, headers=headers(etag=draft["etag"])), 409, "SOURCE_CHANGED"
    )
    assert data(client.get(path)) == draft
    assert data(client.get(url)) == current
    assert data(client.get(STATS))["duration_sec"] == 1200


@pytest.mark.parametrize("kind", ["journal", "note"])
def test_edit_copy_requires_the_original_etag_and_preserves_legacy_drafts(client, day, kind):
    entry = journal(client, day, "初稿", kind=kind)
    url = f"{JOURNALS}/{entry['id']}"
    path = f"{DRAFTS}/{kind}/{entry['id']}"
    content = {"body": "修改后的正文", "record_ids": []}
    legacy = data(create_draft(client, path, content, entry["version"]), 201)
    edit = {**content, "draft": {"key": entry["id"], "etag": legacy["etag"]}}
    error(client.patch(url, json=edit, headers=headers(etag=entry["etag"])), 409, "SOURCE_CHANGED")
    assert data(client.get(path)) == legacy
    assert client.delete(path, headers=headers(etag=legacy["etag"])).status_code == 204

    tagged = {**content, "base_etag": entry["etag"]}
    copy = data(create_draft(client, path, tagged, entry["version"]), 201)
    saved = data(
        client.put(
            path,
            json={"content": tagged, "base_version": entry["version"]},
            headers=headers(etag=copy["etag"]),
        )
    )
    edit["draft"]["etag"] = saved["etag"]
    result = data(client.patch(url, json=edit, headers=headers(etag=entry["etag"])))
    assert result["version"] == entry["version"] + 1 and result["body"] == content["body"]
    error(client.get(path), 404, "NOT_FOUND")


def test_note_and_outcome_consume_exact_draft_on_formal_save(client, day):
    key = str(uuid4())
    note_path = f"{DRAFTS}/note/{key}"
    outcome_path = f"{DRAFTS}/outcome/{key}"
    note = {"body": "练习步骤", "local_day": day, "kind": "note"}
    work = {"title": "独立完成", "local_day": day, "description": "练习成果"}
    copy = data(create_draft(client, note_path, note), 201)
    other = data(create_draft(client, outcome_path, work), 201)
    ref = {"key": key, "etag": copy["etag"]}
    error(post(client, f"{API}/outcomes", {**work, "draft": ref}), 409, "SOURCE_CHANGED")
    assert data(client.get(outcome_path)) == other
    assert data(post(client, JOURNALS, {**note, "draft": ref}), 201)["kind"] == "note"
    error(client.get(note_path), 404, "NOT_FOUND")
    assert data(client.get(outcome_path)) == other
    item = data(
        post(client, f"{API}/outcomes", {**work, "draft": {"key": key, "etag": other["etag"]}}),
        201,
    )
    assert item["description"] == work["description"]
    error(client.get(outcome_path), 404, "NOT_FOUND")
    assert data(client.get(STATS))["record_count"] == 0


def test_uncertain_day_needs_confirmation_and_someone_elses_time_is_not_mine(client, day):
    value = journal(
        client,
        day,
        "室友练习了半小时。前几天我读了二十分钟书。今天我和同事练习了十分钟，"
        "我看懂了例子但不会独立写条件。后来终于自己写对了。",
    )
    preview = data(extract(client, value))
    earlier, current = preview["items"]
    assert earlier["local_day"] is None and earlier["duration_sec"] == 1200
    assert current["local_day"] == day and current["duration_sec"] == 600
    assert current["category"] == "practice" and preview["ability_hints"] == ["后来终于自己写对了"]
    assert data(extract(client, value)) == preview
    path = f"{JOURNALS}/{value['id']}/extraction-decisions"
    activity = {"title": "读书", "duration_sec": 1200, "local_day": None}
    item = {"item_id": earlier["item_id"], "decision": "create", "activity": activity}
    error(post(client, path, decisions(preview, item)), 422, "VALIDATION_FAILED")
    assert data(client.get(STATS))["record_count"] == 0
    activity["local_day"] = day
    data(post(client, path, decisions(preview, item)))
    assert data(client.get(STATS))["duration_sec"] == 1200


def test_local_journal_confirm_link_create_ignore_and_edit_without_duplicate_time(
    client,
    day,
    admin,
    temporary_learner,
):
    existing = data(
        post(
            client,
            RECORDS,
            {"local_day": day, "origin_key": "first", "title": "教程", "duration_sec": 1800},
        ),
        201,
    )
    body = "今天看了半小时 Pandas 教程，又花四十分钟合并两张表，还是不知道怎么处理重复列名。昨天学的列表推导式今天能自己写了。"
    value = journal(client, day, body)
    url = f"{JOURNALS}/{value['id']}"
    error(extract(client, value, confirmed=False), 403, "CONSENT_REQUIRED")
    assert data(client.get(url))["extraction_id"] is None
    preview = data(extract(client, value))
    assert data(extract(client, value)) == preview
    a, b = preview["items"]
    assert [a["duration_sec"], b["duration_sec"]] == [1800, 2400]
    assert preview["ability_hints"] == ["昨天学的列表推导式今天能自己写了"]
    assert b["difficulty"] and not a["difficulty"]
    assert data(client.get(STATS))["duration_sec"] == 1800
    assert not data(client.get(DIFFICULTIES))["items"]
    link = {"item_id": a["item_id"], "decision": "link", "record_id": existing["id"]}
    create = {
        "item_id": b["item_id"],
        "decision": "create",
        "activity": {"local_day": day, "duration_sec": 2400, "title": "手动修正为合并表格"},
        "difficulty": b["difficulty"],
        "category": "practice",
    }
    path = url + "/extraction-decisions"
    key = str(uuid4())
    command = decisions(preview, link, create)
    study.check_write_guards(client, path, command)
    result = data(post(client, path, command, key))
    assert result["linked"] == [existing["id"]] and len(result["created"]) == 1
    assert result["added_duration_sec"] == 2400
    assert result["created_record_ids"] == result["created"]
    assert result["linked_record_ids"] == result["linked"]
    flat = decisions(
        preview,
        {"item_id": a["item_id"], "action": "link", "record_id": existing["id"]},
        {
            "item_id": b["item_id"],
            "action": "create",
            **create["activity"],
            "difficulty": create["difficulty"],
            "category": "practice",
        },
    )
    assert data(post(client, path, flat)) == result
    assert data(post(client, path, command, key)) == data(post(client, path, command)) == result
    assert len(data(extract(client, value))["decisions"]) == 2
    stats = data(client.get(STATS))
    assert (stats["duration_sec"], stats["record_count"]) == (4200, 2)
    (report,) = data(client.get(DIFFICULTIES))["items"]
    assert report["record_id"] == result["created"][0] and report["job_id"] is None
    stored = data(client.get(url))
    assert set(stored["record_ids"]) == {existing["id"], *result["created"]}
    related = data(client.get(RECORDS, params={"journal_id": value["id"]}))["items"]
    assert {r["id"] for r in related} == set(stored["record_ids"])
    changed = data(
        client.patch(url, json={"body": "今天学习了一会儿。"}, headers=headers(etag=stored["etag"]))
    )
    assert changed["extraction_id"] is None and changed["record_ids"] == stored["record_ids"]
    error(post(client, path, command), 409, "SOURCE_CHANGED")
    error(extract(client, value), 409, "SOURCE_CHANGED")
    current = data(extract(client, changed))
    (item,) = current["items"]
    assert item["duration_sec"] is None
    ignore = {"item_id": item["item_id"], "decision": "ignore"}
    ignored = data(post(client, path, decisions(current, ignore)))
    assert not ignored["created"] and ignored["ignored_item_ids"] == [item["item_id"]]
    assert data(client.get(STATS)) == stats
    tag = client.get(url).headers["etag"]
    assert client.delete(url, headers=headers(etag=tag)).status_code == 204
    error(client.get(url), 404, "NOT_FOUND")
    assert not data(client.get(RECORDS, params={"journal_id": value["id"]}))["items"]
    assert data(client.get(STATS)) == stats
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM ai_calls WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )
            == 0
        )


def test_reject_foreign_unknown_duplicate_and_partial_batch(
    client, day, temporary_learner, other_learner
):
    login(client, other_learner)
    other = data(post(client, RECORDS, {"local_day": day, "origin_key": "mine"}), 201)
    login(client, temporary_learner)
    error(
        post(client, JOURNALS, {"local_day": day, "body": "学习", "record_ids": [other["id"]]}),
        422,
        "INVALID_REFERENCE",
    )
    value = journal(client, day, "练习 10 分钟。看了教材 20 分钟。")
    path = f"{JOURNALS}/{value['id']}/extraction-decisions"
    preview = data(extract(client, value))
    a, b = preview["items"]
    first = {
        "item_id": a["item_id"],
        "decision": "create",
        "activity": {"local_day": day, "duration_sec": 420},
    }
    second = {"item_id": b["item_id"], "decision": "link", "record_id": other["id"]}
    error(post(client, path, decisions(preview, first, second)), 404, "NOT_FOUND")
    for item in (first, {**second, "item_id": str(uuid4())}):
        error(post(client, path, decisions(preview, first, item)), 422, "INVALID_REFERENCE")
    assert not data(client.get(RECORDS))["items"] and not data(extract(client, value))["decisions"]
    replies = study.race(*(lambda: post(client, path, decisions(preview, first)) for _ in range(2)))
    assert data(replies[0]) == data(replies[1])
    assert data(client.get(STATS))["duration_sec"] == 420
    error(
        post(client, path, decisions(preview, {"item_id": a["item_id"], "decision": "ignore"})),
        409,
        "ALREADY_DECIDED",
    )
    login(client, other_learner)
    error(client.get(f"{JOURNALS}/{value['id']}"), 404, "NOT_FOUND")
    error(extract(client, value), 404, "NOT_FOUND")
    error(post(client, path, decisions(preview, first)), 404, "NOT_FOUND")


def test_only_original_journal_can_be_extracted(client, day, admin, temporary_learner):
    note = journal(client, day, "练习 20 分钟", kind="note")
    error(extract(client, note), 409, "INVALID_REFERENCE")
    local = journal(client, day, "看了一个半小时的教程，没看懂字典。")
    error(extract(client, local, use_accepted=True), 409, "NO_ACCEPTED_JOB")
    (lesson,) = data(extract(client, local))["items"]
    assert lesson["duration_sec"] == 5400 and lesson["category"] == "knowledge"
    assert lesson["difficulty"] == "没看懂字典"
    assert not data(extract(client, journal(client, day, "今天没学 Python。太累了。")))["items"]
    (actual,) = data(extract(client, journal(client, day, "打算学两小时，实际半小时。")))["items"]
    assert actual["duration_sec"] == 1800
    value = journal(client, day, "学了一个小时二十分钟。")
    assert data(extract(client, value))["items"][0]["duration_sec"] == 4800
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE journals SET kind='summary',source='generated' WHERE user_id=:uid AND id=:id
        """),
            {"uid": temporary_learner.id, "id": value["id"]},
        )
    error(extract(client, value), 409, "INVALID_REFERENCE")
    assert data(client.get(STATS))["record_count"] == 0
