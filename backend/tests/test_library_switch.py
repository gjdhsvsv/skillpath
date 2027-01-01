"""Exercise course changes through HTTP using owned goals, sessions and material."""

from uuid import uuid4

import conftest
import pytest
import test_library as library
from psycopg.types.json import Jsonb
from sqlalchemy import text
from test_library import CONTEXT, RESOURCES, book, chapter, goal, patch, private
from test_study import (
    API,
    SESSIONS,
    data,
    error,
    finish,
    fragment,
    login,
    post,
    seed_d04,
    start,
    transition,
    workspace,
)

other_learner = conftest.temporary_learner
manager = library.manager
operator = library.operator
window_b = conftest.client
RECOMMEND = f"{API}/library/recommendations"


def stage(db, uid, doc, *, shared=False):
    primary = goal(db, uid, "active")
    params = {"uid": uid, "goal": primary.id, "resource": doc["id"]}
    ordinal = db.scalar(
        text("""
        INSERT INTO stages(user_id,goal_id,ordinal,title,milestone,primary_resource_code)
        VALUES (:uid,:goal,1,'月报实践','核对每项结果',:resource) RETURNING id
    """),
        params,
    )
    tasks = []
    for i, item in enumerate(doc["items"], 1):
        mapping = item["topics"][0]
        task = db.execute(
            text("""
            INSERT INTO tasks(user_id,title,estimated_min,state,item_code,topic_code,device,completion_rule)
            VALUES(:uid,:title,:minutes,'pending',:item,:topic,:device,:rule) RETURNING id,public_id
        """),
            {
                **params,
                "title": item["title"],
                "item": item["id"],
                "minutes": item["minutes"],
                "device": item["device"],
                "topic": mapping["topic_id"],
                "rule": mapping["guidance"],
            },
        ).one()
        db.execute(
            text("""
            INSERT INTO task_goals(user_id,goal_id,task_id,ordinal,stage_id)
            VALUES (:uid,:goal,:task,:pos,:stage)
        """),
            {**params, "task": task.id, "pos": i, "stage": ordinal},
        )
        tasks.append(str(task.public_id))
        if shared and i == 1:
            peer = goal(db, uid, "active")
            db.execute(
                text("""
                INSERT INTO task_goals(user_id,goal_id,task_id,ordinal) VALUES(:uid,:other,:task,1)
            """),
                {"uid": uid, "other": peer.id, "task": task.id},
            )
    return {"goal_id": str(primary.public_id), "stage": 1}, tasks


def compare(client, doc, body):
    return post(client, f"{RESOURCES}/{doc['id']}/replacement-previews", body)


def confirm(client, doc, body, preview, key=None, **extra):
    return post(
        client,
        f"{RESOURCES}/{doc['id']}/replacements",
        {
            **body,
            "input_revision": preview["input_revision"],
            "start_item_id": preview["suggested_start"],
            **extra,
        },
        key,
    )


@pytest.mark.parametrize("has_progress", [False, True])
def test_switch_uses_new_chapter_duration_only_before_progress(
    client, admin, temporary_learner, has_progress
):
    login(client, temporary_learner)
    old = data(client.get(RESOURCES + "/pandas-api"))
    old["items"] = [item for item in old["items"] if item["id"] == "read-excel"]
    new = data(client.get(RESOURCES + "/pandas-start"))
    with admin.begin() as db:
        body, (task,) = stage(db, temporary_learner.id, old)

    def short_list(minutes):
        return fragment(client, "computer", task_id=task, available_min=minutes)["items"]

    assert short_list(12)[0]["estimated_min"] == 12
    if has_progress:
        finish(client, start(client, task), "partial", duration_sec=120, remaining_min=6)
        assert short_list(6)[0]["estimated_min"] == 6
    preview = data(compare(client, new, body))
    assert preview["suggested_start"] == "io"
    data(confirm(client, new, body, preview), 201)
    item = next(t for t in workspace(client)["tasks"] if t["task_id"] == task)
    assert item["material"]["item_id"] == "io"
    assert not short_list(12)
    if has_progress:
        assert item["estimated_min"] is None and item["estimate_source"] == "unknown"
        assert not short_list(15)
        session = start(client, task)
        assert session["estimated_min"] is None
        error(
            post(
                client,
                f"{SESSIONS}/{session['id']}/finish",
                {
                    "version": session["version"],
                    "result": "completed",
                    "duration_mode": "estimated",
                },
            ),
            422,
            "VALIDATION_FAILED",
        )
    else:
        assert item["estimated_min"] == 15 and item["estimate_source"] == "initial"
        assert short_list(15)[0]["estimated_min"] == 15
        session = start(client, task)
        assert session["estimated_min"] == 15
        assert (
            finish(client, session, "completed", duration_mode="estimated")["duration_sec"] == 900
        )


def test_deletion_rechecks_bookmark_edits_and_new_stage_even_at_same_version(
    client,
    window_b,
    admin,
    temporary_learner,
):
    login(client, temporary_learner)
    login(window_b, temporary_learner)
    old = private(client, book(chapter("原练习", "py.read")))
    target = private(client, book(chapter("新读法", "py.read")))
    with admin.begin() as db:
        body, _ = stage(db, temporary_learner.id, old)
    path = RESOURCES + "/" + target["id"]
    first = library.impact(client, path)
    assert not first["positions"] and not first["tasks"]
    for page in ("第 2 页", "第 3 页"):
        doc = data(client.get(path))
        updated = data(
            patch(
                window_b,
                library.position_url(doc),
                {"position": page},
                doc["items"][0]["position_etag"],
            )
        )
        error(library.remove(client, path, first, temporary_learner), 412, "VERSION_MISMATCH")
        next_preview = library.impact(client, path)
        assert first["version"] == next_preview["version"] == updated["version"]
        assert first["impact_etag"] != next_preview["impact_etag"]
        assert next_preview["positions"] == 1
        first = next_preview
    # A pending goal can reference the book before any stage or task exists.
    with admin.begin() as db:
        draft = goal(db, temporary_learner.id)
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE user_id=:uid AND id=:goal"),
            {
                "uid": temporary_learner.id,
                "goal": draft.id,
                "opts": Jsonb({"selected_resources": {"1": target["id"]}}),
            },
        )
    error(library.remove(client, path, first, temporary_learner), 412, "VERSION_MISMATCH")
    first = library.impact(client, path)
    assert first["route_goals"] == 1 and not first["tasks"]
    preview = data(compare(window_b, target, body))
    data(confirm(window_b, target, body, preview), 201)
    error(library.remove(client, path, first, temporary_learner), 412, "VERSION_MISMATCH")
    fresh = library.impact(client, path)
    assert fresh["version"] == first["version"]
    assert fresh["tasks"] == fresh["stages"] == fresh["changes"] == 1
    assert fresh["route_goals"] == 2
    assert data(client.get(path))["items"][0]["saved_position"] == "第 3 页"
    assert library.remove(client, path, fresh, temporary_learner).status_code == 204
    error(client.get(path), 404, "NOT_FOUND")
    with admin.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT route_options->'selected_resources' FROM goals WHERE user_id=:uid AND id=:goal"
                ),
                {"uid": temporary_learner.id, "goal": draft.id},
            )
            == {}
        )


def test_admin_has_personal_materials_without_private_catalog_access(
    client,
    admin,
    manager,
    temporary_learner,
):
    login(client, temporary_learner)
    foreign = private(client, book())
    foreign_path = RESOURCES + "/" + foreign["id"]
    foreign_preview = library.impact(client, foreign_path)
    login(client, manager)
    assert not data(client.get(RESOURCES, params={"q": foreign["title"]}))["items"]
    for suffix in ("", "/history", "/deletion-impact"):
        error(client.get(foreign_path + suffix), 404, "NOT_FOUND")
    error(patch(client, foreign_path, {"title": "越权编辑"}, foreign["etag"]), 404, "NOT_FOUND")
    error(library.remove(client, foreign_path, foreign_preview, manager), 404, "NOT_FOUND")
    personal = private(client, book(chapter("我的读表", "py.read")))
    path = RESOURCES + "/" + personal["id"]
    assert personal["scope"] == "private"
    assert data(client.get(RESOURCES, params={"scope": "mine"}))["items"][0]["id"] == personal["id"]
    assert not data(client.get(library.CATALOG, params={"q": personal["title"]}))["items"]
    error(client.get(library.CATALOG + "/" + personal["id"]), 404, "NOT_FOUND")
    error(
        post(
            client,
            library.INBOX,
            {
                "operation": "withdraw",
                "target_id": personal["id"],
                "base_version": personal["version"],
            },
        ),
        404,
        "NOT_FOUND",
    )
    data(patch(client, path, {"title": "本人修订"}, personal["etag"]))
    old = private(client, book(chapter("读表入门", "py.read")))
    with admin.begin() as db:
        body, _ = stage(db, manager.id, old)
    assert data(client.get(CONTEXT))["stages"][0]["goal_id"] == body["goal_id"]
    choices = data(post(client, RECOMMEND, body))["items"]
    assert personal["id"] in {c["code"] for c in choices}
    assert foreign["id"] not in {c["code"] for c in choices}
    data(confirm(client, personal, body, data(compare(client, personal, body))), 201)
    login(client, temporary_learner)
    error(client.get(path), 404, "NOT_FOUND")
    error(post(client, RECOMMEND, body), 404, "NOT_FOUND")
    login(client, manager)
    assert library.remove(client, path, library.impact(client, path), manager).status_code == 204


def test_switch_preserves_shared_completed_skipped_tasks_and_partial_coverage(
    client,
    admin,
    temporary_learner,
    other_learner,
):
    uid = temporary_learner.id
    login(client, other_learner)
    hidden = private(client, book())
    login(client, temporary_learner)
    old = private(
        client,
        book(
            chapter("共同读取", "py.read"),
            chapter("独立筛选", "py.select"),
            chapter("补充分组", "py.check"),
            chapter("已学导出", "py.export"),
            chapter("已跳过", "py.files"),
        ),
    )
    with admin.begin() as db:
        body, tasks = stage(db, uid, old, shared=True)
        db.execute(
            text("""
            UPDATE tasks SET state='completed', completed_at=now() WHERE user_id=:uid AND title='已学导出'
        """),
            {"uid": uid},
        )
        db.execute(
            text("UPDATE task_goals SET skipped=true WHERE user_id=:uid AND ordinal=5"),
            {"uid": uid},
        )
    assert data(client.get(CONTEXT))["goals"]
    error(compare(client, hidden, body), 404, "NOT_FOUND")
    new = private(
        client,
        book(
            chapter("短筛选", "py.select", minutes=10),
            chapter("新读法", "py.read"),
            chapter("再筛选", "py.select"),
            chapter("导出", "py.export"),
        ),
    )
    paid = book()
    paid["metadata"]["cost"] = 10
    unverified = private(client, {**book(), "url": "https://materials.example.org/new"})
    excluded = {
        hidden["id"],
        unverified["id"],
        private(client, paid)["id"],
        private(client, book(chapter("只有讲解", "py.select", coverage="concept")))["id"],
    }
    body.update(session_min=10, preferred_language="en")
    options = data(post(client, RECOMMEND, body))
    assert options["remaining"] == 3 and options["free_only"]
    assert excluded.isdisjoint(i["code"] for i in options["items"])
    assert not options["items"][0]["gaps"]
    picked = next(i for i in options["items"] if i["code"] == new["id"])
    assert picked["personal"] and picked["gaps"] == ["补充分组"] and picked["reason"]
    assert [s["topic_id"] for s in picked["supplements"]] == ["py.check"]
    preview = data(compare(client, new, body))
    assert preview["current"]["code"] == old["id"] and not preview["blocked"]
    assert preview["requirements"][0]["shared"] and not preview["requirements"][0]["change"]
    assert preview["requirements"][0]["shared_goals"] == ["月报学习"]
    assert preview["requirements"][0]["chapter"]["item_id"] == old["items"][0]["id"]
    assert preview["uncovered"][0]["supplement"]["item_id"] == old["items"][2]["id"]
    assert preview["suggested_start"] == new["items"][0]["id"]
    assert {c["item_id"] for c in preview["choices"]} == {new["items"][i]["id"] for i in (0, 2)}
    error(
        confirm(client, new, body, preview, start_item_id=new["items"][1]["id"]),
        422,
        "INVALID_REFERENCE",
    )
    fresh = data(patch(client, RESOURCES + "/" + new["id"], {"title": "第一版校订"}, new["etag"]))
    error(confirm(client, new, body, preview), 409, "STATE_CONFLICT")
    preview = data(compare(client, fresh, body))
    key = str(uuid4())
    choice = {"start_item_id": new["items"][2]["id"], "reason": "需要更多实操"}
    changed = data(confirm(client, fresh, body, preview, key, **choice), 201)
    assert changed["start_item_id"] == choice["start_item_id"]
    assert data(confirm(client, fresh, body, preview, key, **choice), 201)["id"] == changed["id"]
    error(confirm(client, fresh, body, preview, **choice), 409, "STATE_CONFLICT")
    with admin.connect() as db:
        actual = dict(
            db.execute(
                text("""
            SELECT public_id::text,item_code FROM tasks WHERE user_id=:uid
        """),
                {"uid": uid},
            )
            .tuples()
            .all()
        )
        assert [actual[t] for t in tasks] == [
            choice["start_item_id"] if i == 1 else chapter["id"]
            for i, chapter in enumerate(old["items"])
        ]
        assert (
            db.scalar(
                text("SELECT primary_resource_code FROM stages WHERE user_id=:uid"), {"uid": uid}
            )
            == new["id"]
        )
    assert (
        data(client.get(RESOURCES + "/" + old["id"] + "/history"))["changes"][0]["reason"]
        == choice["reason"]
    )
    assert data(client.get(RESOURCES + "/" + new["id"]))["used_goal_ids"] == [body["goal_id"]]
    reverse = data(compare(client, old, body))
    assert data(confirm(client, old, body, reverse), 201)["reason"] is None
    with admin.begin() as db:
        db.execute(text("UPDATE goals SET state='paused' WHERE user_id=:uid"), {"uid": uid})
    error(compare(client, new, body), 409, "STATE_CONFLICT")
    login(client, other_learner)
    error(post(client, RECOMMEND, body), 404, "NOT_FOUND")


def test_use_mastery_to_suggest_start_and_keep_concept_goal_constraints(
    client, admin, temporary_learner
):
    uid = temporary_learner.id
    login(client, temporary_learner)
    old = private(client, book(chapter("读表", "py.read"), chapter("筛选", "py.select")))
    new = private(
        client,
        book(
            chapter("读取入门", "py.read", coverage="concept"),
            chapter("筛选讲解", "py.select", coverage="concept"),
        ),
    )
    with admin.begin() as db:
        body, _ = stage(db, uid, old)
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level) VALUES (:uid,'py.read','understood')
        """),
            {"uid": uid},
        )
    error(compare(client, new, body), 422, "INVALID_REFERENCE")
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE goals SET kind='course', route_options=:opts WHERE user_id=:uid
        """),
            {"uid": uid, "opts": Jsonb({"required_level": "understood", "language": "zh-CN"})},
        )
    preview = data(compare(client, new, body))
    assert preview["suggested_start"] == new["items"][1]["id"]
    assert not preview["uncovered"]
    data(confirm(client, new, body, preview), 201)
    gaps = data(post(client, RECOMMEND, {**body, "max_difficulty": 1}))
    assert not gaps["items"] and set(gaps["gaps"]) == {"读表", "筛选"}
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT level FROM knowledge_status WHERE user_id=:uid"), {"uid": uid})
            == "understood"
        )


def test_unfinished_session_blocks_switch_and_erasure_preserves_record(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    old = private(client, book(chapter("选择一行", "py.select")))
    new = private(client, book(chapter("另一种选择", "py.select")))
    with admin.begin() as db:
        body, tasks = stage(db, temporary_learner.id, old)
    session = start(client, tasks[0])
    assert session["material"]["url"] is None and session["material"]["location"] == "第 38–42 页"
    session = transition(client, session, "pause", segment_sec=0)
    preview = data(compare(client, new, body))
    assert preview["blocked"] and preview["requirements"][0]["busy"]
    error(
        confirm(client, new, body, preview, start_item_id=new["items"][0]["id"]),
        409,
        "STATE_CONFLICT",
    )
    path = RESOURCES + "/" + old["id"]
    busy = library.impact(client, path)
    error(library.remove(client, path, busy, temporary_learner), 409, "SESSION_ACTIVE")
    record = finish(
        client,
        session,
        "partial",
        duration_mode="corrected",
        duration_sec=180,
        remaining_min=10,
        position="第 40 页",
    )
    assert data(client.get(path + "/history"))["records"][0]["id"] == record["id"]
    assert data(client.get(path))["items"][0]["saved_position"] == "第 40 页"
    impact = library.impact(client, path)
    assert impact["records"] == impact["tasks"] == 1 and not impact["open_sessions"]
    error(library.remove(client, path, busy, temporary_learner), 412, "VERSION_MISMATCH")
    assert library.remove(client, path, impact, temporary_learner).status_code == 204
    assert data(client.get(f"{API}/records/{record['id']}"))["duration_sec"] == 180
    fresh = data(compare(client, new, body))
    data(confirm(client, new, body, fresh), 201)
    action = next(t for t in workspace(client)["tasks"] if t["task_id"] == tasks[0])
    assert action["material"]["resource_id"] == new["id"] and not action["position"]
    assert action["estimated_min"] is None and action["estimate_source"] == "unknown"


def test_d04_supplements_include_transitive_prerequisites_and_no_foreign_material(
    client,
    admin,
    temporary_learner,
    other_learner,
):
    login(client, other_learner)
    foreign = private(client, book())
    tasks = seed_d04(client, admin, temporary_learner)
    personal = private(client, book())
    goals = data(client.get(CONTEXT))["goals"]
    target = next(g["id"] for g in goals if g["title"] == "分析销售数据")
    body = {"goal_id": target, "stage": 0}
    preview = data(compare(client, personal, body))
    data(confirm(client, personal, body, preview), 201)
    assert data(post(client, RECOMMEND, body))["current"]["code"] == personal["id"]
    with admin.connect() as db:
        opts = db.scalar(
            text("SELECT route_options FROM goals WHERE user_id=:uid AND public_id=:goal"),
            {"uid": temporary_learner.id, "goal": target},
        )
        assert "0" not in opts.get("selected_resources", {})
    session = start(client, tasks["筛选数据"])
    assert session["material"]["resource_id"] == personal["id"]
    difficulty = data(
        post(
            client,
            f"{API}/difficulties",
            {
                "session_id": session["id"],
                "category": "knowledge",
                "description": "核对行列",
            },
        ),
        201,
    )
    url = f"{API}/library/support?difficulty_id={difficulty['id']}"
    result = data(client.get(url))
    assert result["topic_id"] == "py.select"
    assert {s["topic_id"] for s in result["items"] if s["prerequisite"]} >= {"py.rename", "py.read"}
    assert any(
        s["resource_id"] == personal["id"] and not s["prerequisite"] for s in result["items"]
    )
    assert all(s["resource_id"] != foreign["id"] for s in result["items"])
    login(client, other_learner)
    error(client.get(url), 404, "NOT_FOUND")


def test_replace_withdrawn_public_course_keeps_record_and_private_book_is_not_shared(
    client,
    admin,
    manager,
    temporary_learner,
    other_learner,
):
    login(client, manager)
    entry = data(
        post(
            client,
            library.INBOX,
            {"operation": "create", "items": [book(chapter("旧课", "py.read"))]},
        ),
        201,
    )
    code = data(library.decide(client, entry))["published_codes"][0]
    login(client, temporary_learner)
    path = RESOURCES + "/" + code
    course = data(client.get(path))
    with admin.begin() as db:
        body, tasks = stage(db, temporary_learner.id, course)
    record = finish(
        client,
        start(client, tasks[0]),
        "partial",
        duration_sec=180,
        remaining_min=9,
        position="第二页",
    )
    copy = private(client, {**book(chapter("接续练习", "py.read")), "goal_ids": [body["goal_id"]]})
    stale = data(compare(client, copy, body))
    login(client, manager)
    withdrawal = data(
        post(
            client,
            library.INBOX,
            {"operation": "withdraw", "target_id": code, "base_version": course["version"]},
        ),
        201,
    )
    data(library.decide(client, withdrawal))
    login(client, temporary_learner)
    error(confirm(client, copy, body, stale), 409, "STATE_CONFLICT")
    fresh = data(compare(client, copy, body))
    assert fresh["current"]["status"] == "withdrawn" and all(
        c["code"] != code for c in fresh["items"]
    )
    data(confirm(client, copy, body, fresh), 201)
    history = data(client.get(path + "/history"))
    assert [r["id"] for r in history["records"]] == [record["id"]]
    assert history["changes"][0]["new_title"] == copy["title"]
    # Direct links and route references stay independent, even after withdrawal.
    detached = data(patch(client, RESOURCES + "/" + copy["id"], {"goal_ids": []}, copy["etag"]))
    assert detached["used_goal_ids"] == [body["goal_id"]] and not detached["goal_ids"]
    assert detached["items"][0]["task_titles"] == ["旧课"]
    assert [
        r["id"] for r in data(client.get(RESOURCES, params={"goal_id": body["goal_id"]}))["items"]
    ] == [copy["id"]]
    login(client, other_learner)
    error(client.get(RESOURCES + "/" + copy["id"]), 404, "NOT_FOUND")
    error(client.get(path + "/history"), 404, "NOT_FOUND")
