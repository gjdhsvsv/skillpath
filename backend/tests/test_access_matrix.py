"""SEC-01 / D01. Only disposable accounts and synthetic private content on skillpath_test."""

from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import conftest
import test_goals as goals
import test_library as library
from test_accounts import ACCOUNTS
from test_goal_lifecycle import confirm
from test_journals import JOURNALS, journal
from test_study import (
    API,
    LOGIN,
    RECORDS,
    SESSIONS,
    WORKSPACE,
    data,
    error,
    finish,
    headers,
    login,
    post,
    start,
    transition,
)

peer = conftest.temporary_learner
operator = conftest.temporary_learner
manager = library.manager
second = conftest.client
staff = conftest.client
guest = conftest.client


def denied(response, status, code):
    error(response, status, code)
    assert set(response.json()) == {"error", "trace_id"}
    assert set(response.json()["error"]) == {"code", "message", "retryable"}
    assert "SEC01-" not in response.text


def personal_rows(client, label):
    mark = f"SEC01-{label}-"
    goal, steps = confirm(client, title=mark + "目标")
    task = steps[0]["task_id"]
    record = finish(client, start(client, task), "partial", duration_sec=60, note=mark + "记录")
    paused = transition(client, start(client, task), "pause", position=mark + "会话")
    session = f"{SESSIONS}/{paused['id']}"
    log = journal(client, record["local_day"], mark + "日志", record_ids=[record["id"]])
    material = library.private(client, {**library.book(), "title": mark + "材料"})
    draft = f"{goals.DRAFTS}/goal/{uuid4()}"
    body = {**goals.DRAFT, "content": {**goals.CONTENT, "description": mark + "草稿"}}
    data(client.put(draft, json=body, headers=goals.headers(create=True)), 201)

    # Owner read URL, attempted mutation, payload, distinct write URL if applicable.
    return [
        (goal, "PATCH", {"title": "改写目标"}, None),
        (draft, "DELETE", None, None),
        (f"{JOURNALS}/{log['id']}", "PATCH", {"body": "改写日志"}, None),
        (f"{library.RESOURCES}/{material['id']}", "PATCH", {"title": "改写材料"}, None),
        (f"{API}/tasks/{task}", "POST", {"task_id": task}, SESSIONS),
        (
            session,
            "POST",
            {"version": paused["version"], "action": "resume"},
            session + "/transitions",
        ),
        (f"{RECORDS}/{record['id']}", "PATCH", {"duration_sec": 120}, None),
    ]


def check_export(client, actor, own_label, foreign_id):
    path = API + "/me/exports"
    body = {
        "current_password": actor.password,
        "categories": ["goals", "journals", "resources", "sessions", "records"],
    }
    denied(client.post(path, json={**body, "user_id": foreign_id}), 422, "VALIDATION_FAILED")
    response = client.post(path, json=body)
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as package:
        content = b"\n".join(package.read(name) for name in package.namelist())
    for label in ("甲", "乙"):
        for kind in ("目标", "日志", "材料", "会话", "记录"):
            assert (f"SEC01-{label}-{kind}".encode() in content) == (label == own_label)


def test_private_reads_writes_and_exports(
    client, second, staff, guest, temporary_learner, peer, manager
):
    login(client, temporary_learner)
    login(second, peer)
    login(staff, manager)
    first_rows = personal_rows(client, "甲")
    second_rows = personal_rows(second, "乙")
    homes = [data(browser.get(WORKSPACE)) for browser in (client, second, staff)]
    for owner, other, rows in ((client, second, first_rows), (second, client, second_rows)):
        for path, method, body, target in rows:
            original = owner.get(path)
            before = data(original)
            # Use the real owner ETag wherever a version precondition is required.
            tag = original.headers["etag"] if method in ("PATCH", "DELETE") else None
            for actor, status, code in (
                (guest, 401, "AUTH_REQUIRED"),
                (other, 404, "NOT_FOUND"),
                (staff, 404, "NOT_FOUND"),
            ):
                denied(actor.get(path), status, code)
                attempt = actor.request(
                    method, target or path, json=body, headers=headers(etag=tag)
                )
                denied(attempt, status, code)
            assert data(owner.get(path)) == before
    check_export(client, temporary_learner, "甲", homes[1]["account_id"])
    check_export(second, peer, "乙", homes[0]["account_id"])
    check_export(staff, manager, None, homes[0]["account_id"])
    assert [data(browser.get(WORKSPACE)) for browser in (client, second, staff)] == homes


def test_review_and_account_actions_require_admin(
    client, second, staff, guest, temporary_learner, peer, manager
):
    login(client, temporary_learner)
    login(second, peer)
    login(staff, manager)
    item = library.book()
    item["title"] = "SEC01-审核-" + item["title"]
    proposal = {"operation": "create", "items": [item]}
    review = data(post(staff, library.INBOX, proposal), 201)
    assert review["state"] == "pending" and not review["issues"]
    review_path = f"{library.INBOX}/{review['id']}"
    change = {"status": "disabled", "reason": "security"}
    first_path = f"{ACCOUNTS}/{data(client.get(LOGIN))['account']['id']}"
    second_path = f"{ACCOUNTS}/{data(second.get(LOGIN))['account']['id']}"
    for actor, target, path in ((client, second, second_path), (second, client, first_path)):
        info = staff.get(path)
        assert set(data(info)) == {"id", "username", "role", "status", "version"}
        tag = info.headers["etag"]
        denied(actor.get(path), 403, "FORBIDDEN")
        denied(library.patch(actor, path, change, tag), 403, "FORBIDDEN")
        denied(actor.get(review_path), 403, "FORBIDDEN")
        denied(library.decide(actor, review), 403, "FORBIDDEN")
        assert data(staff.get(path)) == data(info)
        assert data(target.get(LOGIN))["account"]["id"] == data(info)["id"]

    # Only the administrator can disable this synthetic account. Its old cookie then loses access.
    tag = staff.get(first_path).headers["etag"]
    assert data(library.patch(staff, first_path, change, tag))["status"] == "disabled"
    export = {"current_password": temporary_learner.password, "categories": ["goals"]}
    for actor, code in ((guest, "AUTH_REQUIRED"), (client, "SESSION_EXPIRED")):
        denied(actor.get(WORKSPACE), 401, code)
        denied(actor.post(API + "/me/exports", json=export), 401, code)
        denied(actor.get(second_path), 401, code)
        denied(library.decide(actor, review), 401, code)
    assert data(staff.get(review_path)) == review
    assert not data(staff.get(library.CATALOG, params={"q": item["title"]}))["items"]
    assert data(library.decide(staff, review, "reject"))["state"] == "rejected"
