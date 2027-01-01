"""Changing chapters must preserve user choices and shared study facts."""

import pytest
from psycopg.types.json import Jsonb
from sqlalchemy import text
from test_library import RESOURCES, book, chapter, goal, patch, private
from test_library_switch import compare, confirm, stage
from test_study import API, SESSIONS, data, error, finish, fragment, login, post, start, workspace


def test_switch_orders_prerequisites_before_page_numbers(client, admin, temporary_learner):
    login(client, temporary_learner)
    uid = temporary_learner.id
    old = private(client, book(chapter("旧列目录", "py.files"), chapter("旧读表", "py.read")))
    new = private(client, book(chapter("先讲读表", "py.read"), chapter("后讲目录", "py.files")))
    with admin.begin() as db:
        body, (first, second) = stage(db, uid, old)
        db.execute(
            text("""
            INSERT INTO task_links(user_id,before_id,after_id)
            SELECT x.user_id,x.id,y.id FROM tasks x JOIN tasks y USING (user_id)
            WHERE x.user_id=:uid AND x.public_id=:first AND y.public_id=:second
        """),
            {"uid": uid, "first": first, "second": second},
        )
    preview = data(compare(client, new, body))
    assert preview["suggested_start"] == new["items"][1]["id"]
    assert preview["choices"][0]["prerequisites"] == ["旧列目录"]
    assert not preview["choices"][1]["prerequisites"]
    data(confirm(client, new, body, preview), 201)
    error(post(client, SESSIONS, {"task_id": second}), 409, "STATE_CONFLICT")
    finish(client, start(client, first), "completed", duration_sec=60)
    assert start(client, second)["material"]["item_id"] == new["items"][0]["id"]


@pytest.mark.parametrize("explicit", [False, True])
def test_one_chapter_can_cover_familiar_and_required_practice(
    client, admin, temporary_learner, explicit
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    old = private(client, book(chapter("读表", "py.read"), chapter("按列取数", "py.select")))
    new = private(client, book(chapter("从读表到取列", "py.read", "py.select")))
    with admin.begin() as db:
        body, tasks = stage(db, uid, old)
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level) VALUES(:uid,'py.read','applied')
        """),
            {"uid": uid},
        )
        if explicit:
            db.execute(
                text("UPDATE goals SET route_options=:opts WHERE user_id=:uid"),
                {"uid": uid, "opts": Jsonb({"target_topic_ids": ["py.read"]})},
            )
    preview = data(compare(client, new, body))
    [choice] = preview["choices"]
    assert choice["item_id"] == preview["suggested_start"] == new["items"][0]["id"]
    assert choice["focus_topic_ids"] == (["py.read", "py.select"] if explicit else ["py.select"])
    assert [i["topic_id"] for i in preview["familiar"]] == ([] if explicit else ["py.read"])
    data(confirm(client, new, body, preview), 201)
    assert all(
        t["material"]["item_id"] == choice["item_id"]
        for t in workspace(client)["tasks"]
        if t["task_id"] in tasks
    )
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM tasks WHERE user_id=:uid AND item_code=:item"),
                {"uid": uid, "item": choice["item_id"]},
            )
            == 2
        )


def test_restore_rechecks_shared_restrictions_without_blocking_the_other_goal(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    free = private(client, book(chapter("免费读表", "py.read")))
    priced = book(chapter("收费读表", "py.read"))
    priced["metadata"]["cost"] = 15
    paid = private(client, priced)
    with admin.begin() as db:
        body, (task,) = stage(db, uid, free, shared=True)
        other = db.scalar(
            text("""
            UPDATE goals SET route_options=:opts WHERE user_id=:uid AND public_id<>:id
            RETURNING public_id
        """),
            {"uid": uid, "id": body["goal_id"], "opts": Jsonb({"free_only": True})},
        )
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE user_id=:uid AND public_id=:id"),
            {"uid": uid, "id": body["goal_id"], "opts": Jsonb({"free_only": False})},
        )
    other_path = f"{API}/goals/{other}"

    def edit(action):
        version = data(client.get(other_path))["version"]
        return post(
            client, other_path + "/tasks", {"version": version, "action": action, "task_id": task}
        )

    data(edit("skip"))
    data(confirm(client, paid, body, data(compare(client, paid, body))), 201)
    version = data(client.get(other_path))["version"]
    error(edit("restore"), 409, "STATE_CONFLICT")
    assert data(client.get(other_path))["version"] == version
    task_info = data(client.get(f"{API}/tasks/{task}"))
    assert task_info["material"]["resource_id"] == paid["id"]
    assert fragment(client, "computer", task_id=task, available_min=20)["items"]
    data(confirm(client, free, body, data(compare(client, free, body))), 201)
    data(edit("restore"))
    assert data(client.get(other_path + "/progress"))["total"] == 1
    assert start(client, task)["material"]["resource_id"] == free["id"]


def test_repairing_a_shared_supplement_retains_the_other_goals_primary(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    original = private(client, book(chapter("原补充章节", "py.read")))
    new = private(client, book(chapter("替代补充章节", "py.read")))
    main = private(client, book(chapter("独立主课", "py.select")))
    with admin.begin() as db:
        body, (task,) = stage(db, uid, original)
        other, _ = stage(db, uid, main)
        params = {"uid": uid, "peer": other["goal_id"], "task": task}
        db.execute(
            text("""
            INSERT INTO task_goals(user_id,goal_id,task_id,ordinal,stage_id)
            SELECT g.user_id,g.id,t.id,2,s.id FROM goals g
            JOIN stages s ON (g.user_id,g.id)=(s.user_id,s.goal_id)
            JOIN tasks t ON t.user_id=g.user_id
            WHERE g.user_id=:uid AND g.public_id=:peer AND t.public_id=:task
        """),
            params,
        )
        db.execute(
            text("UPDATE resources SET status='withdrawn' WHERE code=:id"), {"id": original["id"]}
        )
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE user_id=:uid AND public_id=:peer"),
            {**params, "opts": Jsonb({"selected_resources": {"1": main["id"]}})},
        )
    preview = data(compare(client, new, body))
    assert preview["requirements"][0]["repair_shared"]
    data(confirm(client, new, body, preview, confirm_shared=True), 201)
    with admin.connect() as db:
        options, primary = db.execute(
            text("""
          SELECT g.route_options,s.primary_resource_code FROM goals g
          JOIN stages s ON (g.user_id,g.id)=(s.user_id,s.goal_id)
          WHERE g.user_id=:uid AND g.public_id=:peer
        """),
            params,
        ).one()
    assert primary == main["id"] == options["selected_resources"]["1"]


def test_switch_repairs_unavailable_shared_chapter_only_when_confirmed(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    old = private(client, book(chapter("原资料", "py.read")))
    new = private(client, book(chapter("共用中文练习", "py.read")))
    with admin.begin() as db:
        body, (task,) = stage(db, uid, old, shared=True)
        peer = db.execute(
            text("""
            SELECT id,version FROM goals WHERE user_id=:uid AND public_id<>:gid
        """),
            {"uid": uid, "gid": body["goal_id"]},
        ).one()
        db.execute(
            text("""
            WITH s AS (
                INSERT INTO stages(user_id,goal_id,ordinal,title,milestone,primary_resource_code)
                VALUES (:uid,:peer,1,'共用阶段','核对合计',:old) RETURNING id)
            UPDATE task_goals SET stage_id=s.id FROM s WHERE user_id=:uid AND goal_id=:peer
        """),
            {"uid": uid, "peer": peer.id, "old": old["id"]},
        )
    finish(client, start(client, task), "partial", duration_sec=90, remaining_min=5)
    with admin.begin() as db:
        db.execute(
            text("UPDATE resources SET status='withdrawn' WHERE code=:id"), {"id": old["id"]}
        )
        db.execute(
            text("""
            UPDATE goals SET state='archived',route_options=:opts
            WHERE user_id=:uid AND public_id<>:key
        """),
            {"uid": uid, "key": body["goal_id"], "opts": Jsonb({"language": "en"})},
        )
    incompatible = data(compare(client, new, body))
    assert incompatible["blocked"] and not incompatible["choices"]
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE state='archived' AND user_id=:uid"),
            {
                "uid": uid,
                "opts": Jsonb({"language": "zh-CN", "selected_resources": {"1": old["id"]}}),
            },
        )
    preview = data(compare(client, new, body))
    assert not preview["blocked"] and preview["requirements"][0]["repair_shared"]
    assert "peers" not in preview["requirements"][0]
    error(confirm(client, new, body, preview), 409, "STATE_CONFLICT")
    data(confirm(client, new, body, preview, confirm_shared=True), 201)
    assert start(client, task)["material"]["resource_id"] == new["id"]
    with admin.connect() as db:
        assert db.execute(
            text("SELECT item_code, duration_sec FROM study_records WHERE user_id=:uid"),
            {"uid": uid},
        ).one() == (old["items"][0]["id"], 90)
        assert (
            db.scalar(text("SELECT count(*) FROM task_goals WHERE user_id=:uid"), {"uid": uid}) == 2
        )
        version, options, primary = db.execute(
            text("""
             SELECT g.version,g.route_options,s.primary_resource_code
             FROM goals g JOIN stages s ON s.goal_id=g.id WHERE g.user_id=:uid AND g.id=:id
        """),
            {"uid": uid, "id": peer.id},
        ).one()
        assert version == peer.version + 1 and primary == new["id"]
        assert "1" not in options["selected_resources"] and options["language"] == "zh-CN"


@pytest.mark.parametrize("partial", [False, True])
def test_preview_explains_reservation_after_chapter_change(
    client, admin, temporary_learner, partial
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    old = private(client, book(chapter("原练习", "py.read")))
    new = private(
        client,
        book(chapter("长练习", "py.read", minutes=45), chapter("短练习", "py.read", minutes=10)),
    )
    with admin.begin() as db:
        body, (task,) = stage(db, uid, old)
    if partial:
        finish(client, start(client, task), "partial", duration_sec=60, remaining_min=9)
    with admin.begin() as db:
        db.execute(
            text("""
            WITH p AS (
                INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                        strategy,available_min,cap_min,scheduled_min)
                VALUES(:uid,DATE_TRUNC('week',current_date)::date+7,1,1,'sample','current','initial',60,48,20)
                RETURNING id,week_start)
            INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                                     minutes,completed,locked,change,reason)
            SELECT :uid,p.id,t.id,t.title,ARRAY['月报学习'],p.week_start,720,20,false,false,'added','练习'
              FROM p,tasks t WHERE t.user_id=:uid AND t.public_id=:task
        """),
            {"uid": uid, "task": task},
        )
    preview = data(compare(client, new, body))
    warnings = preview["requirements"][0]["schedule_warnings"]
    assert ("补充剩余估时" if partial else "超过原安排的 20 分钟") in warnings[
        new["items"][0]["id"]
    ]
    assert (new["items"][1]["id"] in warnings) == partial
    data(confirm(client, new, body, preview), 201)
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT minutes FROM plan_entries WHERE user_id=:uid"), {"uid": uid})
            == 20
        )


def test_editing_material_links_retains_dormant_goals(client, admin, temporary_learner):
    login(client, temporary_learner)
    uid = temporary_learner.id
    with admin.begin() as db:
        a, b, c = [str(goal(db, uid, "active").public_id) for _ in range(3)]
    doc = private(client, {**book(), "goal_ids": [a, b]})
    path = RESOURCES + "/" + doc["id"]
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET state='archived' WHERE public_id=:a AND user_id=:uid"),
            {"uid": uid, "a": a},
        )
    before = data(client.get(path))
    updated = data(patch(client, path, {"goal_ids": [c]}, before["etag"]))
    assert updated["goal_ids"] == [a, c]
    again = data(patch(client, path, {"goal_ids": [a, b]}, updated["etag"]))
    assert again["goal_ids"] == [a, b]


@pytest.mark.parametrize("change", [{"cost": 15}, {"language": "en"}])
def test_eligibility_rechecked_after_material_metadata_changes(
    client, admin, temporary_learner, change
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    doc = private(client, book(chapter("读表练习", "py.read")))
    with admin.begin() as db:
        body, (task,) = stage(db, uid, doc)
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE user_id=:uid"),
            {"uid": uid, "opts": Jsonb({"language": "zh-CN", "free_only": True})},
        )
    assert fragment(client, "computer", task_id=task, available_min=20)["items"]
    path = RESOURCES + "/" + doc["id"]
    saved = data(patch(client, path, {"metadata": change}, doc["etag"]))
    assert saved["items"][0]["id"] == doc["items"][0]["id"]
    assert not fragment(client, "computer", task_id=task, available_min=20)["items"]
    route = data(client.get(f"{API}/goals/{body['goal_id']}/route"))
    assert route["stages"][0]["steps"][0]["material"] is None
    assert data(client.get(f"{API}/tasks/{task}"))["material"] is None
    error(post(client, SESSIONS, {"task_id": task}), 409, "STATE_CONFLICT")


def test_new_topics_can_be_reviewed_without_completing_the_original_task(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    doc = private(client, book(chapter("处理多条字典记录", "py.records")))
    with admin.begin() as db:
        _, (task,) = stage(db, temporary_learner.id, doc)
    session = start(client, task)
    issue = data(
        post(
            client,
            f"{API}/difficulties",
            {"session_id": session["id"], "category": "knowledge", "description": "读错了字段"},
        ),
        201,
    )
    finish(client, session, "partial", duration_sec=60, remaining_min=30)
    choices = fragment(client, "phone", task_id=task, available_min=15)["items"]
    review = next(c for c in choices if c["recommendation_id"] == issue["id"])
    assert "预期结果" in review["completion_rule"]
    attempt = data(post(client, SESSIONS, {"recommendation_id": issue["id"]}), 201)
    finish(client, attempt, "completed", duration_sec=120)
    pending = [c for c in workspace(client)["tasks"] if c["task_id"] == task]
    assert len(pending) == 1 and pending[0]["recommendation_id"] is None


def test_replacing_an_exercise_warns_about_locked_review_and_shows_price(
    client, admin, temporary_learner
):
    login(client, temporary_learner)
    uid = temporary_learner.id
    old = private(client, book(chapter("读表", "py.read")))
    replacement = book(chapter("替换练习", "py.read"))
    replacement["metadata"].update(cost=25, currency="USD")
    new = private(client, replacement)
    with admin.begin() as db:
        body, (task,) = stage(db, uid, old)
        db.execute(
            text("UPDATE goals SET route_options=:opts WHERE user_id=:uid"),
            {"uid": uid, "opts": Jsonb({"free_only": False})},
        )
    session = start(client, task)
    issue = data(
        post(
            client,
            f"{API}/difficulties",
            {"session_id": session["id"], "category": "knowledge", "description": "表头如何读取"},
        ),
        201,
    )
    finish(client, session, "partial", duration_sec=60)
    with admin.begin() as db:
        week = db.scalar(
            text("""
            WITH p AS (
                INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                        strategy,available_min,cap_min,scheduled_min)
                VALUES(:uid,DATE_TRUNC('week',current_date)::date+7,1,1,'sample','current','initial',60,48,12)
                RETURNING id,week_start)
            INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                                     minutes,completed,locked,change,reason,recommendation_id)
            SELECT :uid,p.id,t.id,t.title,ARRAY['月报学习'],p.week_start,720,12,false,true,'added','补学',:review
              FROM p,tasks t WHERE t.user_id=:uid AND t.public_id=:task RETURNING day
        """),
            {"uid": uid, "task": task, "review": issue["id"]},
        )
    preview = data(compare(client, new, body))
    [step] = preview["requirements"]
    assert step["chapter"]["currency"] == "USD" and float(step["chapter"]["cost"]) == 25
    message = step["schedule_warnings"][new["items"][0]["id"]]
    assert str(week) in message and "解锁" in message and "补学" in message
    data(confirm(client, new, body, preview), 201)
    with admin.connect() as db:
        assert db.scalar(text("SELECT locked FROM plan_entries WHERE user_id=:uid"), {"uid": uid})
