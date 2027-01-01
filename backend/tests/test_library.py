"""F13–15, F18 and F46–47. All data belongs to disposable users in the test schema."""

from uuid import uuid4

import conftest
import pytest
from sqlalchemy import text
from test_study import API, data, error, headers, login, post

RESOURCES = f"{API}/resources"
INBOX = f"{API}/admin/material-reviews"
CATALOG = f"{API}/admin/materials"
CONTEXT = f"{API}/library/context"
other_learner = conftest.temporary_learner
operator = conftest.temporary_learner


@pytest.fixture
def manager(admin, operator):
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": operator.id})
    try:
        yield operator
    finally:
        # Only delete public rows created by this synthetic administrator, never starter entries.
        with admin.begin() as db:
            params = {"uid": operator.id}
            codes = db.scalars(
                text("""
                SELECT unnest(published_codes) FROM material_reviews
                 WHERE submitted_by=:uid AND operation='create'
            """),
                params,
            ).all()
            db.execute(text("DELETE FROM material_reviews WHERE submitted_by=:uid"), params)
            if codes:
                db.execute(
                    text("""
                    DELETE FROM resources WHERE owner_id IS NULL AND library_managed AND code=ANY(:codes)
                """),
                    {"codes": list(codes)},
                )


def chapter(title, *topics, coverage="practice", minutes=15):
    return {
        "title": title,
        "location": "第 38–42 页",
        "minutes": minutes,
        "device": "any",
        "topics": [
            {"topic_id": key, "coverage": coverage, "guidance": f"独立完成{title}并核对结果。"}
            for key in topics
        ],
    }


def book(*items):
    return {
        "kind": "book",
        "title": "月报教材 " + uuid4().hex[:10],
        "metadata": {
            "author": "测试编写组",
            "cost": 0,
            "currency": "CNY",
            "language": "zh-CN",
            "difficulty": 2,
            "audience": "入门",
            "source": "合成出版样本",
            "minutes": 90,
        },
        "items": list(items) or [chapter("筛选与读取", "py.read", "py.select")],
    }


def patch(client, path, body, tag=None, key=None):
    return client.patch(path, json=body, headers=headers(key, tag))


def private(client, body):
    return data(post(client, RESOURCES, body), 201)


def goal(db, uid, state="pending"):
    return db.execute(
        text("""
        INSERT INTO goals(user_id,title,criteria,state) VALUES(:uid,'月报学习','核对行数',:state)
        RETURNING id,public_id
    """),
        {"uid": uid, "state": state},
    ).one()


def position_url(doc):
    return f"{RESOURCES}/{doc['id']}/items/{doc['items'][0]['id']}/position"


def impact(client, path):
    response = client.get(path + "/deletion-impact")
    preview = data(response)
    assert response.headers["ETag"] == preview["impact_etag"]
    return preview


def remove(client, path, preview, learner, key=None, **changes):
    body = {
        "version": preview["version"],
        "current_password": learner.password,
        "confirm": True,
        **changes,
    }
    return client.post(path + "/deletions", json=body, headers=headers(key, preview["impact_etag"]))


def test_private_directory_positions_history_and_association(
    client, admin, temporary_learner, other_learner
):
    with admin.begin() as db:
        pending = goal(db, temporary_learner.id)
        active = goal(db, temporary_learner.id, "active")
        foreign = goal(db, other_learner.id)
        paused = goal(db, temporary_learner.id, "paused")
    login(client, temporary_learner)
    ids = [str(pending.public_id), str(active.public_id)]
    body = {
        **book(chapter("首章", "py.select", "py.read"), chapter("后章", "py.check")),
        "goal_ids": ids,
    }
    error(client.post(RESOURCES, json=body), 400, "IDEMPOTENCY_KEY_REQUIRED")
    error(
        client.post(RESOURCES, json=body, headers={**headers(), "X-CSRF-Token": "stale"}),
        403,
        "CSRF_INVALID",
    )
    for key in ("owner_id", "status", "library_managed"):
        error(post(client, RESOURCES, {**body, key: None}), 422, "VALIDATION_FAILED")
    error(
        post(client, RESOURCES, {**body, "goal_ids": [*ids, str(foreign.public_id)]}),
        404,
        "NOT_FOUND",
    )
    error(
        post(client, RESOURCES, {**body, "goal_ids": [str(paused.public_id)]}),
        409,
        "STATE_CONFLICT",
    )
    assert not data(client.get(RESOURCES, params={"scope": "mine"}))["items"]
    key = str(uuid4())
    created = post(client, RESOURCES, body, key)
    doc = data(created, 201)
    path = f"{RESOURCES}/{doc['id']}"
    assert created.headers["location"] == path and created.headers["etag"] == doc["etag"]
    assert doc["scope"] == "private" and doc["status"] == "published"
    assert doc["url"] is None and doc["metadata"]["author"] == "测试编写组"
    assert doc["goal_ids"] == ids and not doc["used_goal_ids"]
    assert set(doc["topic_ids"]) == {"py.read", "py.select", "py.check"}
    assert data(post(client, RESOURCES, body, key), 201)["id"] == doc["id"]
    error(
        post(client, RESOURCES, {**body, "title": "不同的资料"}, key), 409, "IDEMPOTENCY_MISMATCH"
    )
    params = {
        "goal_id": ids[0],
        "topic_id": "py.read",
        "q": "首章",
        "max_cost": 0,
        "kind": "book",
        "difficulty": 2,
    }
    assert [r["id"] for r in data(client.get(RESOURCES, params=params))["items"]] == [doc["id"]]
    assert not data(client.get(CONTEXT))["stages"]
    item = doc["items"][0]
    body_pos = {"position": "第 39 页 表 2"}
    error(patch(client, position_url(doc), body_pos), 428, "PRECONDITION_REQUIRED")
    data(patch(client, position_url(doc), body_pos, item["position_etag"]))
    error(
        patch(client, position_url(doc), body_pos, item["position_etag"]), 412, "VERSION_MISMATCH"
    )
    assert data(client.get(path))["items"][0]["saved_position"] == body_pos["position"]
    error(
        patch(client, path, {"goal_ids": [ids[0], str(foreign.public_id)]}, doc["etag"]),
        404,
        "NOT_FOUND",
    )
    assert data(client.get(path))["goal_ids"] == ids
    first, second = doc["items"]
    changes = {
        "items": [
            {**src, "id": old["id"]}
            for src, old in zip(reversed(body["items"]), [second, first], strict=True)
        ]
    }
    new = data(patch(client, path, changes, doc["etag"]))
    assert new["goal_ids"] == ids and new["items"][1]["saved_position"] == body_pos["position"]
    assert new["items"][1]["id"] == first["id"]
    error(patch(client, path, {"goal_ids": []}, doc["etag"]), 412, "VERSION_MISMATCH")
    changes["items"][1]["title"] = "修订章节"
    edited = data(patch(client, path, changes, new["etag"]))
    assert edited["items"][1]["id"] != first["id"] and not edited["items"][1]["saved_position"]
    history = data(client.get(path + "/history"))
    assert history["versions"][0]["items"][1]["title"] == "首章"
    assert history["positions"][0]["position"] == body_pos["position"]
    detached = data(patch(client, path, {"goal_ids": []}, edited["etag"]))
    assert not detached["goal_ids"]
    assert not data(client.get(RESOURCES, params=params))["items"]
    preview = impact(client, path)
    old_csrf = client.headers["X-CSRF-Token"]
    login(client, other_learner)
    error(client.get(RESOURCES, headers={"X-CSRF-Token": old_csrf}), 403, "CSRF_INVALID")
    assert not data(client.get(RESOURCES, params={"q": body["title"]}))["items"]
    for suffix in ("", "/history", "/deletion-impact"):
        error(client.get(path + suffix), 404, "NOT_FOUND")
    error(client.get(RESOURCES, params={"goal_id": ids[0]}), 404, "NOT_FOUND")
    error(patch(client, path, {"title": "其他人修改"}, detached["etag"]), 404, "NOT_FOUND")
    error(patch(client, position_url(doc), body_pos, item["position_etag"]), 404, "NOT_FOUND")
    error(remove(client, path, preview, other_learner), 404, "NOT_FOUND")


def test_varied_media_untrusted_links_and_private_removal(client, temporary_learner):
    login(client, temporary_learner)
    for url in (
        "javascript:alert(0)",
        "data:text/plain,hello",
        "//example.org",
        "http://a@example.org",
        "https://127.0.0.1",
        "http://[::1]",
        "http://example.org:65536",
        "https://example.org/%0a",
        "http://localhost",
        "https://example.org\\x",
    ):
        error(
            post(client, RESOURCES, {"title": "测试", "kind": "video", "url": url}),
            422,
            "VALIDATION_FAILED",
        )
    bad = chapter("非法链接", "py.read")
    error(
        post(client, RESOURCES, book({**bad, "url": "file:///tmp/example"})),
        422,
        "VALIDATION_FAILED",
    )
    for kind, location in (
        ("course", "第三讲"),
        ("document", "第 2 节"),
        ("video", "第 3 集 02:15"),
        ("project", "步骤 4"),
    ):
        body = book({**chapter("条目", "py.read", "unconfirmed.topic"), "location": location})
        new = private(client, {**body, "kind": kind, "url": "https://materials.example.org/guide"})
        assert new["status"] == "preview" and new["topic_ids"] == ["py.read"]
        assert new["items"][0]["unmapped"] == ["unconfirmed.topic"]
        path = RESOURCES + "/" + new["id"]
        item = new["items"][0]
        data(patch(client, position_url(new), {"position": location}, item["position_etag"]))
        checked = data(patch(client, path, {"verified": True}, new["etag"]))
        assert (
            checked["status"] == "published" and checked["items"][0]["saved_position"] == location
        )
        changed = data(
            patch(client, path, {"url": "https://materials.example.org/new"}, checked["etag"])
        )
        assert changed["status"] == "preview" and changed["checked_on"] is None
        preview = impact(client, path)
        assert preview["positions"] == 1
        if kind == "video":
            error(
                remove(client, path, preview, temporary_learner, current_password="invalid"),
                403,
                "FORBIDDEN",
            )
            error(
                post(
                    client,
                    path + "/deletions",
                    {
                        "version": changed["version"],
                        "confirm": True,
                        "current_password": temporary_learner.password,
                    },
                ),
                428,
                "PRECONDITION_REQUIRED",
            )
        error(
            remove(client, path, preview, temporary_learner, confirm=False),
            422,
            "VALIDATION_FAILED",
        )
        error(
            remove(client, path, preview, temporary_learner, version=new["version"]),
            412,
            "VERSION_MISMATCH",
        )
        key = str(uuid4())
        assert remove(client, path, preview, temporary_learner, key).status_code == 204
        assert remove(client, path, preview, temporary_learner, key).status_code == 204
        error(client.get(path), 404, "NOT_FOUND")
    bare = private(client, {"kind": "book", "title": "纸质工具书"})
    assert bare["items"][0]["minutes"] is None and bare["metadata"]["cost"] is None
    error(
        post(client, RESOURCES, {"kind": "course", "title": "收费课", "metadata": {"cost": 1}}),
        422,
        "VALIDATION_FAILED",
    )


def decide(client, entry, decision="publish", key=None):
    path = f"{INBOX}/{entry['id']}/decisions"
    return post(
        client, path, {"decision": decision, "version": entry["version"], "reason": "人工核对"}, key
    )


def test_review_is_private_until_checked_and_rejects_stale_editions(
    client,
    manager,
    temporary_learner,
    other_learner,
):
    first = book(chapter("基础", "py.dict", coverage="concept"))
    second = {**book(), "url": "https://materials.example.org/practice"}
    incomplete = book(chapter("待核对", "unknown.topic"))
    submission = {"operation": "create", "items": [first, incomplete]}
    login(client, temporary_learner)
    personal = private(client, book())
    error(post(client, INBOX, submission), 403, "FORBIDDEN")
    error(client.get(CATALOG), 403, "FORBIDDEN")
    login(client, manager)
    error(client.get(CATALOG + "/" + personal["id"]), 404, "NOT_FOUND")
    error(client.get(RESOURCES + "/" + personal["id"]), 404, "NOT_FOUND")
    error(
        post(
            client,
            INBOX,
            {
                "operation": "update",
                "target_id": personal["id"],
                "base_version": 1,
                "items": [first],
            },
        ),
        404,
        "NOT_FOUND",
    )
    error(
        post(
            client, INBOX, {"operation": "create", "items": [{**second, "url": "file:///tmp/page"}]}
        ),
        422,
        "VALIDATION_FAILED",
    )
    key = str(uuid4())
    entry = data(post(client, INBOX, submission, key), 201)
    assert entry["state"] == "pending" and entry["issues"] and not entry["published_codes"]
    assert data(post(client, INBOX, submission, key), 201)["id"] == entry["id"]
    error(decide(client, entry), 422, "INVALID_REFERENCE")
    assert not data(client.get(CATALOG, params={"q": first["title"]}))["items"]
    path = f"{INBOX}/{entry['id']}"
    original = client.get(path)
    assert original.headers["etag"] == entry["etag"]
    correction = {"items": [first, second]}
    fixed = data(patch(client, path, correction, entry["etag"]))
    assert not fixed["issues"] and fixed["version"] > entry["version"]
    error(patch(client, path, correction, entry["etag"]), 412, "VERSION_MISMATCH")
    error(decide(client, entry), 409, "STATE_CONFLICT")
    approval_key = str(uuid4())
    published = data(decide(client, fixed, key=approval_key))
    restored = data(decide(client, fixed, key=approval_key))
    assert restored["published_codes"] == published["published_codes"]
    assert published["state"] == "published" and len(published["published_codes"]) == 2
    error(decide(client, fixed), 409, "STATE_CONFLICT")
    error(patch(client, path, correction, published["etag"]), 409, "STATE_CONFLICT")
    code = published["published_codes"][1]
    material_path = f"{RESOURCES}/{code}"
    original = data(client.get(CATALOG + "/" + code))
    change = {
        "operation": "update",
        "target_id": code,
        "base_version": original["version"],
        "items": [{**second, "title": "修订 " + second["title"]}],
    }
    a = data(post(client, INBOX, change), 201)
    b = data(post(client, INBOX, change), 201)
    data(decide(client, a))
    error(decide(client, b), 409, "STATE_CONFLICT")
    assert data(client.get(INBOX + "/" + b["id"]))["issues"]
    assert data(decide(client, b, "reject"))["state"] == "rejected"
    updated = data(client.get(CATALOG + "/" + code))
    assert updated["version"] == original["version"] + 1
    assert updated["title"] == change["items"][0]["title"]
    assert updated["items"][0]["id"] == original["items"][0]["id"]
    error(post(client, INBOX, change), 409, "STATE_CONFLICT")
    login(client, temporary_learner)
    assert [
        i["id"]
        for i in data(client.get(RESOURCES, params={"scope": "public", "q": second["title"]}))[
            "items"
        ]
    ] == [code]
    doc = data(client.get(material_path))
    assert doc["scope"] == "public" and doc["url"] == second["url"]
    error(patch(client, material_path, {"title": "私人修改"}, doc["etag"]), 404, "NOT_FOUND")
    data(
        patch(client, position_url(doc), {"position": "第 40 页"}, doc["items"][0]["position_etag"])
    )
    login(client, other_learner)
    assert data(client.get(material_path))["items"][0]["saved_position"] is None
    login(client, manager)
    assert data(client.get(CATALOG + "/" + code))["items"][0]["saved_position"] is None
    withdraw = data(
        post(
            client,
            INBOX,
            {"operation": "withdraw", "target_id": code, "base_version": updated["version"]},
        ),
        201,
    )
    assert data(client.get(CATALOG + "/" + code))["status"] == "published"
    data(decide(client, withdraw))
    login(client, other_learner)
    error(client.get(material_path), 404, "NOT_FOUND")
    login(client, temporary_learner)
    assert not data(client.get(RESOURCES, params={"scope": "public", "q": second["title"]}))[
        "items"
    ]
    removed = data(client.get(material_path))
    assert removed["status"] == "withdrawn" and removed["url"] is None
    assert removed["items"][0]["saved_position"] == "第 40 页"
    assert data(client.get(material_path + "/history"))["versions"][0]["title"] == updated["title"]
    error(
        patch(
            client, position_url(removed), {"position": "42"}, removed["items"][0]["position_etag"]
        ),
        409,
        "STATE_CONFLICT",
    )
    login(client, manager)
    again = data(post(client, INBOX, {**change, "base_version": removed["version"]}), 201)
    assert data(client.get(CATALOG + "/" + code))["status"] == "withdrawn"
    data(decide(client, again))
    assert data(client.get(CATALOG + "/" + code))["status"] == "published"
