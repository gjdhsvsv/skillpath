"""M2 integration tests against the isolated PostgreSQL test database."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.catalog import Catalog

API = "/api/v1"
SESSION = f"{API}/auth/session"
DRAFTS = f"{API}/drafts"
GOALS = f"{API}/goals"
PREVIEWS = f"{API}/goal-previews"
GOAL = {
    "title": "合并 Excel 月报",
    "kind": "project",
    "domain_id": "python",
    "criteria": "核对金额",
    "template_id": "excel-monthly",
}
CONTENT = {
    "description": "我想用 Python 合并 Excel 月报",
    "title": GOAL["title"],
    "criteria": GOAL["criteria"],
}
DRAFT = {"base_version": None, "content": CONTENT}
OPTIONS = {"known_topic_ids": [], "language": "any", "selected_resources": {}}


def login(client, credentials):
    if "X-CSRF-Token" in client.headers:
        assert client.delete(SESSION).status_code == 204
        client.headers.pop("X-CSRF-Token")
        client.cookies.clear()
    response = client.post(SESSION, json=credentials)
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.json()["data"]["csrf_token"]


@pytest.fixture
def owner(client, temporary_learner):
    def relogin():
        login(client, temporary_learner.login())

    relogin()
    return temporary_learner.id, relogin


def headers(*, create=False, match=None):
    result = {"Idempotency-Key": str(uuid4())}
    if create:
        result["If-None-Match"] = "*"
    if match is not None:
        result["If-Match"] = match
    return result


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def check_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def counts(admin, uid):
    # Pending goals are not necessarily visible in the workspace.
    with admin.connect() as db:
        return tuple(
            db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": uid})
            for table in ("goals", "stages", "tasks", "task_goals")
        )


def from_draft(draft):
    return {
        **GOAL,
        "title": draft["content"]["title"],
        "criteria": draft["content"]["criteria"],
        "source_ref": draft["source_ref"],
        "source_version": draft["source_version"],
    }


def test_draft_stale_confirmation_and_lost_response(client, admin, owner):
    uid, relogin = owner
    url = f"{DRAFTS}/goal/d_monthly"
    create_key = headers(create=True)
    created = client.put(url, json=DRAFT, headers=create_key)
    first = data(created, 201)
    assert first["key"] == "d_monthly" and first["source_version"] == 1
    assert first["source_ref"]["kind"] == "goal_draft" and first["source_ref"]["id"]
    tag = created.headers["etag"]
    assert tag.startswith('"') and tag.endswith('"')
    replay = client.put(url, json=DRAFT, headers=create_key)
    assert data(replay, 201) == first and replay.headers["Idempotency-Replayed"] == "true"
    duplicate = client.put(url, json=DRAFT, headers=headers(create=True))
    check_error(duplicate, 412, "VERSION_MISMATCH")
    preview = data(client.post(PREVIEWS, json={"description": first["content"]["description"]}))
    assert preview["goal"]["title"] == GOAL["title"]

    # A second tab reads and edits the draft while the first keeps its original decision.
    detail = client.get(url)
    assert data(detail) == first and detail.headers["etag"] == tag
    update = {"base_version": None, "content": {**CONTENT, "criteria": "核对行数和金额"}}
    saved = client.put(url, json=update, headers=headers(match=detail.headers["etag"]))
    second = data(saved)
    assert second["source_ref"] == first["source_ref"] and second["source_version"] == 2
    assert second["content"]["criteria"] == "核对行数和金额" and saved.headers["etag"] != tag
    check_error(client.put(url, json=DRAFT, headers=headers(match=tag)), 412, "VERSION_MISMATCH")
    check_error(client.delete(url, headers=headers(match=tag)), 412, "VERSION_MISMATCH")
    stale = client.post(GOALS, json=from_draft(first), headers=headers())
    check_error(stale, 409, "SOURCE_CHANGED")
    assert data(client.get(url)) == second
    assert counts(admin, uid) == (0, 0, 0, 0)

    body, key = from_draft(second), headers()
    original = data(client.post(GOALS, json=body, headers=key), 201)
    assert client.get(url).status_code == 404
    relogin()
    assert data(client.get(DRAFTS, params={"kind": "goal"})) == []
    retry = client.post(GOALS, json=body, headers=key)
    assert data(retry, 201)["id"] == original["id"]
    assert retry.headers["Idempotency-Replayed"] == "true"
    duplicate_goal = client.post(GOALS, json=body, headers=headers())
    check_error(duplicate_goal, 409, "SOURCE_CHANGED")
    changed = client.post(GOALS, json={**body, "title": "另一项任务"}, headers=key)
    check_error(changed, 409, "IDEMPOTENCY_MISMATCH")
    goal = data(client.get(f"{GOALS}/{original['id']}"))
    assert goal["criteria"] == body["criteria"] and goal["state"] == "pending"
    assert counts(admin, uid) == (1, 0, 0, 0)


def test_draft_recovery_pagination_and_owner_only_discard(client, learners, owner, admin):
    uid, relogin = owner
    keys = [str(uuid4()), "d_recent"]
    url = f"{DRAFTS}/goal/{keys[0]}"
    check_error(client.put(url, json=DRAFT, headers=headers()), 428, "PRECONDITION_REQUIRED")
    for key in keys:
        saved = client.put(f"{DRAFTS}/goal/{key}", json=DRAFT, headers=headers(create=True))
        assert data(saved, 201)["key"] == key
    relogin()
    query = {"kind": "goal", "limit": 1}
    page = client.get(DRAFTS, params=query)
    assert [entry["key"] for entry in data(page)] == [keys[1]]
    cursor = page.json()["meta"]["next_cursor"]
    assert cursor
    last = client.get(DRAFTS, params={**query, "cursor": cursor})
    assert [entry["key"] for entry in data(last)] == [keys[0]]
    assert last.json()["meta"]["next_cursor"] is None
    for entry in data(page) + data(last):
        assert set(entry) == {"kind", "key", "base_version", "saved_at"}
        assert entry["kind"] == "goal" and entry["base_version"] is None
    detail = client.get(url)
    assert data(detail)["content"]["description"] == CONTENT["description"]
    tag = detail.headers["etag"]

    login(client, learners[1].login())
    assert data(client.get(DRAFTS, params={"kind": "goal"})) == []
    check_error(client.get(url), 404, "NOT_FOUND")
    check_error(client.delete(url, headers=headers(match=tag)), 404, "NOT_FOUND")
    before = counts(admin, learners[1].id)
    foreign = client.post(GOALS, json=from_draft(data(detail)), headers=headers())
    assert foreign.status_code in (404, 409)
    assert counts(admin, learners[1].id) == before
    relogin()
    assert data(client.get(url)) == data(detail)
    discard_key = headers(match=tag)
    assert client.delete(url, headers=discard_key).status_code == 204
    retry = client.delete(url, headers=discard_key)
    assert retry.status_code == 204 and retry.headers["Idempotency-Replayed"] == "true"
    assert client.get(url).status_code == 404
    assert [d["key"] for d in data(client.get(DRAFTS, params={"kind": "goal"}))] == [keys[1]]
    assert counts(admin, uid) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param({"known_topic_ids": ["py.unknown"]}, id="unknown-topic"),
        pytest.param({"selected_resources": {"4": "python"}}, id="wrong-primary"),
    ],
)
def test_invalid_goal_keeps_draft(client, owner, admin, invalid):
    uid, _ = owner
    url = f"{DRAFTS}/goal/d_valid"
    draft = data(client.put(url, json=DRAFT, headers=headers(create=True)), 201)
    result = client.post(GOALS, json=from_draft(draft) | invalid, headers=headers())
    remaining = client.get(url)
    assert (result.status_code, remaining.status_code, counts(admin, uid)) == (
        422,
        200,
        (0, 0, 0, 0),
    )
    assert data(remaining) == draft


def test_cursor_survives_deleted_last_draft(client, owner):
    for key in ("d_older", "d_recent"):
        url = f"{DRAFTS}/goal/{key}"
        assert client.put(url, json=DRAFT, headers=headers(create=True)).status_code == 201
    query = {"kind": "goal", "limit": 1}
    page = client.get(DRAFTS, params=query)
    assert [row["key"] for row in data(page)] == ["d_recent"]
    cursor = page.json()["meta"]["next_cursor"]
    assert cursor
    recent = f"{DRAFTS}/goal/d_recent"
    tag = client.get(recent).headers["etag"]
    assert client.delete(recent, headers=headers(match=tag)).status_code == 204
    next_page = client.get(DRAFTS, params={**query, "cursor": cursor})
    assert [row["key"] for row in data(next_page)] == ["d_older"]
    assert next_page.json()["meta"]["next_cursor"] is None


def test_concurrent_goal_creation_with_one_key(client, admin, owner):
    uid, _ = owner
    key = headers()
    start = Barrier(2, timeout=5)

    def submit():
        start.wait()
        return client.post(GOALS, json=GOAL, headers=key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(submit) for _ in range(2)]
        replies = [job.result() for job in pending]
    created = [
        r for r in replies if r.status_code == 201 and "Idempotency-Replayed" not in r.headers
    ]
    assert len(created) == 1
    other = next(r for r in replies if r is not created[0])
    if other.status_code == 409:
        check_error(other, 409, "REQUEST_IN_PROGRESS")
        assert int(other.headers["Retry-After"]) > 0
        other = client.post(GOALS, json=GOAL, headers=key)
    assert data(other, 201) == data(created[0], 201)
    assert other.headers["Idempotency-Replayed"] == "true"
    assert counts(admin, uid) == (1, 0, 0, 0)


def test_goal_preview_uses_reviewed_chapters_without_creating_a_goal(client, owner, admin):
    uid, _ = owner
    domains = data(client.get(f"{API}/domains"))
    assert isinstance(domains, list) and domains
    python = next(d for d in domains if d["id"] == GOAL["domain_id"])
    assert GOAL["template_id"] in {preset["id"] for preset in python["presets"]}
    vague = data(client.post(PREVIEWS, json={"description": "想学 Python"}))
    assert vague["missing"] and vague["plan"] is None
    preset = data(client.post(PREVIEWS, json={"template_id": GOAL["template_id"]}))
    assert preset["goal"]["title"] == GOAL["title"]
    manual = {**GOAL, "title": "合并三家门店月报", "known_topic_ids": [], "language": "any"}
    preview = data(client.post(PREVIEWS, json=manual))
    assert preview["goal"]["title"] == manual["title"]
    assert preview["goal"]["criteria"] == manual["criteria"]
    plan = preview["plan"]
    assert plan["gaps"] == []
    catalog = Catalog.load()
    approved = {(i.resource_code, i.code, i.url) for i in catalog.items}
    resources = {i.resource_code for i in catalog.items}
    assert len(approved) == 10 and len(resources) == 4
    assert [s["title"] for s in plan["stages"]] == [s.title for s in catalog.goals[0].stages]
    topics = [step["topic_id"] for s in plan["stages"] for step in s["steps"]]
    assert sorted(topics) == sorted(t.code for t in catalog.topics)
    for stage in plan["stages"]:
        assert stage["milestone"] and stage["primary"]["reason"] and stage["steps"]
        for pick in [stage["primary"], *stage["alternatives"]]:
            assert pick["resource_id"] in resources and pick["reason"]
        for step in stage["steps"]:
            item = step["material"]
            assert (item["resource_id"], item["item_id"], item["url"]) in approved
            assert step["reason"] and step["completion_rule"]
    assert plan["stages"][-1]["alternatives"]
    limited = data(client.post(PREVIEWS, json={**manual, "language": "zh-CN"}))["plan"]
    assert limited["gaps"] and limited["stages"][-1]["primary"] is None
    assert all(step["material"] is None for step in limited["stages"][-1]["steps"])
    assert counts(admin, uid) == (0, 0, 0, 0)


def test_goal_requires_csrf_key_and_paired_source(client, owner, admin):
    uid, _ = owner
    bad_csrf = {**headers(), "X-CSRF-Token": "wrong"}
    assert client.post(GOALS, json=GOAL, headers=bad_csrf).status_code == 403
    check_error(client.post(GOALS, json=GOAL), 400, "IDEMPOTENCY_KEY_REQUIRED")
    source = {"kind": "goal_draft", "id": str(uuid4())}
    for partial in ({"source_version": 1}, {"source_ref": source}):
        assert client.post(GOALS, json={**GOAL, **partial}, headers=headers()).status_code == 422
    assert counts(admin, uid) == (0, 0, 0, 0)


def test_route_activation_replay_and_account_isolation(client, owner, learners, admin):
    uid, _ = owner
    goal = data(client.post(GOALS, json=GOAL, headers=headers()), 201)
    assert goal["state"] == "pending" and goal["version"] == 1
    url = f"{GOALS}/{goal['id']}"
    request = {"scene": "stage", "goal_id": goal["id"]}
    recommendations = f"{API}/recommendations"
    check_error(client.post(recommendations, json=request), 400, "IDEMPOTENCY_KEY_REQUIRED")
    suggest_key = headers()
    suggested = data(client.post(recommendations, json=request, headers=suggest_key))
    assert suggested
    again = client.post(recommendations, json=request, headers=suggest_key)
    assert data(again) == suggested and again.headers["Idempotency-Replayed"] == "true"
    options = {**OPTIONS, "goal_version": goal["version"]}
    preview = data(client.post(f"{url}/route-previews", json=options))
    assert len(preview["plan"]["stages"]) == 4 and preview["input_revision"]
    assert data(client.get(url))["state"] == "pending"
    assert counts(admin, uid) == (1, 0, 0, 0)

    body = {"input_revision": preview["input_revision"], "selected_resources": {}}
    key = headers()
    confirmed = data(client.post(f"{url}/routes", json=body, headers=key), 201)
    assert data(client.get(url))["state"] == "active"
    route = data(client.get(f"{url}/route"))
    assert [s["title"] for s in route["stages"]] == [s["title"] for s in preview["plan"]["stages"]]
    assert all(s["steps"] for s in route["stages"])
    tasks = sum(len(s["steps"]) for s in route["stages"])
    assert tasks == sum(len(s["steps"]) for s in preview["plan"]["stages"])
    assert counts(admin, uid) == (1, 4, tasks, tasks)
    replay = client.post(f"{url}/routes", json=body, headers=key)
    assert data(replay, 201) == confirmed and replay.headers["Idempotency-Replayed"] == "true"
    assert data(client.get(f"{url}/route")) == route
    assert counts(admin, uid) == (1, 4, tasks, tasks)
    with admin.connect() as db:
        linked = db.execute(
            text("""
                SELECT s.ordinal, t.public_id::text, t.topic_code FROM task_goals l
                JOIN goals g ON g.id=l.goal_id JOIN stages s ON s.id=l.stage_id
                JOIN tasks t ON t.id=l.task_id
                WHERE l.user_id=:uid AND g.public_id=:goal AND s.goal_id=g.id
                ORDER BY l.ordinal
            """),
            {"uid": uid, "goal": goal["id"]},
        ).all()
        edges = db.execute(
            text("""
                SELECT p.topic_code, c.topic_code FROM task_links l
                JOIN tasks p ON p.id=l.before_id JOIN tasks c ON c.id=l.after_id
                WHERE l.user_id=:uid
            """),
            {"uid": uid},
        ).all()
    assert linked == [
        (s["ordinal"], step["task_id"], step["topic_id"])
        for s in route["stages"]
        for step in s["steps"]
    ]
    assert len(edges) == 7
    assert set(edges) == {(e.from_code, e.to_code) for e in Catalog.load().dependencies}

    login(client, learners[1].login())
    for path in (url, f"{url}/route"):
        check_error(client.get(path), 404, "NOT_FOUND")
    check_error(client.post(f"{url}/route-previews", json=options), 404, "NOT_FOUND")
    check_error(client.post(f"{url}/routes", json=body, headers=key), 404, "NOT_FOUND")
    foreign = client.post(recommendations, json=request, headers=suggest_key)
    check_error(foreign, 404, "NOT_FOUND")
    assert goal["id"] not in {g["id"] for g in data(client.get(f"{API}/workspace"))["goals"]}


def test_bad_selection_and_stale_preview_preserve_pending_goal(client, owner, admin):
    uid, _ = owner
    goal = data(client.post(GOALS, json=GOAL, headers=headers()), 201)
    url = f"{GOALS}/{goal['id']}"
    options = {**OPTIONS, "goal_version": goal["version"]}
    invalid = {**options, "selected_resources": {"4": "python"}}
    check_error(client.post(f"{url}/route-previews", json=invalid), 422, "INVALID_REFERENCE")
    preview = data(client.post(f"{url}/route-previews", json=options))
    body = {"input_revision": preview["input_revision"], "selected_resources": {}}
    changed = {**body, "selected_resources": {"4": "unlisted"}}
    assert client.post(f"{url}/routes", json=changed, headers=headers()).status_code in (409, 422)
    assert counts(admin, uid) == (1, 0, 0, 0)

    # M2 has no goal editor. Simulate a committed edit between preview and confirmation.
    with admin.begin() as db:
        db.execute(
            text(
                "UPDATE goals SET version=version+1, criteria='核对明细和总额' WHERE user_id=:uid"
            ),
            {"uid": uid},
        )
    assert client.post(f"{url}/route-previews", json=options).status_code == 409
    assert client.post(f"{url}/routes", json=body, headers=headers()).status_code == 409
    current = data(client.get(url))
    assert current["state"] == "pending" and current["version"] == goal["version"] + 1
    assert counts(admin, uid) == (1, 0, 0, 0)
    new_options = {**options, "goal_version": current["version"]}
    fresh = data(client.post(f"{url}/route-previews", json=new_options))
    assert fresh["input_revision"] != body["input_revision"]
    retry = {**body, "input_revision": fresh["input_revision"]}
    assert client.post(f"{url}/routes", json=retry, headers=headers()).status_code == 201
    assert data(client.get(url))["state"] == "active"
    assert counts(admin, uid)[:2] == (1, 4)


def preview_pending(client):
    goal = data(client.post(GOALS, json=GOAL, headers=headers()), 201)
    url = f"{GOALS}/{goal['id']}"
    options = {**OPTIONS, "goal_version": goal["version"]}
    preview = data(client.post(f"{url}/route-previews", json=options))
    return url, {"input_revision": preview["input_revision"], "selected_resources": {}}


def test_dependency_change_invalidates_preview(client, owner, admin):
    uid, _ = owner
    url, body = preview_pending(client)
    with admin.begin() as db:
        edge = (
            db.execute(
                text("""
            DELETE FROM topic_edges WHERE from_code='py.check' AND to_code='py.export'
                AND kind='required' RETURNING from_code, to_code, kind
        """)
            )
            .mappings()
            .one()
        )
    try:
        response = client.post(f"{url}/routes", json=body, headers=headers())
    finally:
        with admin.begin() as db:
            db.execute(
                text(
                    "INSERT INTO topic_edges (from_code,to_code,kind) VALUES (:from_code,:to_code,:kind)"
                ),
                edge,
            )
    check_error(response, 409, "PLAN_STALE")
    assert data(client.get(url))["state"] == "pending"
    assert counts(admin, uid) == (1, 0, 0, 0)


def test_changed_chapter_excluded_from_preview_and_saved_route(client, owner, admin):
    url, body = preview_pending(client)
    saved = data(client.post(f"{url}/routes", json=body, headers=headers()), 201)
    original = saved["stages"][0]["steps"][0]["material"]
    assert original["item_id"] == "glob"
    pending = data(client.post(GOALS, json=GOAL, headers=headers()), 201)
    changed = f"https://example.invalid/{uuid4()}"
    swap = text("UPDATE resource_items SET url=:new WHERE code='glob' AND url=:old RETURNING url")
    with admin.begin() as db:
        db.execute(swap, {"old": original["url"], "new": changed}).scalar_one()
    try:
        options = {**OPTIONS, "goal_version": pending["version"]}
        preview = data(client.post(f"{GOALS}/{pending['id']}/route-previews", json=options))
        stored = data(client.get(f"{url}/route"))
    finally:
        with admin.begin() as db:
            db.execute(swap, {"old": changed, "new": original["url"]}).scalar_one()
    leaked = [
        name
        for name, plan in (("preview", preview["plan"]), ("saved", stored))
        for stage in plan["stages"]
        for step in stage["steps"]
        if (item := step["material"]) and (item["item_id"] == "glob" or item["url"] == changed)
    ]
    assert not leaked
