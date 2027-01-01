"""Search only synthetic rows inside s1_isolated. Never run on the user's catalog."""

from uuid import uuid4

import conftest
import pytest
from sqlalchemy import text
from test_goals import data, headers, login
from test_s1_history import ME, add, change, enroll, remember, route, window

SEARCH = "/api/v2/history/search"
another = conftest.temporary_learner


@pytest.fixture
def owner(admin, temporary_learner, client):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    return temporary_learner


def post(client, **body):
    return client.post(SEARCH, json=body, headers=headers())


def query(client, **body):
    return data(post(client, **body))


def test_visible_notes_and_validation(owner, client, admin, another):
    gid, nodes = route(client, "合并季度说明")
    nid = add(client, gid, nodes["py.rename"], "我的金额（元）")
    hit = query(client, q="金额（元）", goal_id=gid, topic_id="py.rename", kind="note", facets=True)
    assert hit["total"] == 1
    assert hit["items"][0]["key"] == "node~" + nid
    assert hit["items"][0]["extra"]["material"]["item_id"] == "rename"
    assert query(client, goal_id=gid, facets=True)["facets"]["py.rename"]["bookmark"] == 1
    assert query(client, item="node~" + nid)["items"][0]["body"] == "我的金额（元） 笔记"
    assert query(client, q="合并季度说明", kind="goal")["total"] == 1
    assert query(client, q="统一表头", kind="topic")["total"] >= 1
    assert any(
        row["id"] == "pandas-api" for row in query(client, q="pandas", kind="resource")["items"]
    )
    for params in (
        {"goal_id": "x"},
        {"topic_id": ""},
        {"page": 0},
        {"kind": "invalid"},
        {"start": "2026-03-10", "end": "2026-02-01"},
    ):
        assert post(client, **params).status_code == 422
    assert post(client, topic_id="unknown").status_code == 404
    assert post(client, goal_id=str(uuid4())).status_code == 404
    enroll(admin, owner, False)
    assert query(client, kind="note")["total"] == 1
    login(client, another.login())
    assert post(client).status_code == 404
    enroll(admin, another)
    assert query(client, q="我的金额（元）")["total"] == 0
    assert post(client, item="node~" + nid).status_code == 404
    assert post(client, goal_id=gid).status_code == 404


def seed_long_history(admin, uid, node):
    """F: the earliest correction is older than 120 searchable personal notes."""
    p = {"uid": uid, "node": node}
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,title,local_day,occurred_at,duration_sec,
                source,item_code,origin_key,result,route_goal_id,route_node_id)
            SELECT :uid,n.task_id,'对照练习 '||i,date '2026-12-02'+(i / 8),
                timestamptz '2026-12-02 00:00:00+00'+ i * interval '3 hours',480,
                'session',n.item_code,'search-fixture-'||i,NULL,n.goal_id,n.id
            FROM route_nodes n CROSS JOIN generate_series(1,120) i
            WHERE n.id=:node AND n.user_id=:uid
        """),
            p,
        )
        db.execute(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,created_at)
            SELECT :uid,n.goal_id,n.id,'note','金额（元） · 第 '||i||' 份对照',
                timestamptz '2026-12-02 00:00:00+00' + i * interval '3 hours'
            FROM route_nodes n CROSS JOIN generate_series(1,120) i
            WHERE n.id=:node AND n.user_id=:uid
        """),
            p,
        )
        correction = db.scalar(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,exercise_code,edition,created_at)
            SELECT :uid,n.goal_id,n.id,'correction','早期订正：乙店的金额（元）未对齐','01',1,
                timestamptz '2026-12-01 07:00:00+00'
            FROM route_nodes n WHERE n.id=:node AND n.user_id=:uid RETURNING id
        """),
            p,
        )
        db.execute(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,exercise_code,created_at)
            SELECT :uid,n.goal_id,n.id,'exercise','月报练习 01','01',timestamptz '2026-12-02 00:00:00+00'
            FROM route_nodes n WHERE n.id=:node AND n.user_id=:uid
        """),
            p,
        )
        rid = db.scalar(
            text("""
            INSERT INTO study_records(user_id,task_id,title,local_day,occurred_at,duration_sec,
                source,item_code,origin_key,result,note,route_goal_id,route_node_id)
            SELECT :uid,n.task_id,'旧表读入','2026-12-01',timestamptz '2026-12-01 07:30:00+00',900,
                'session',n.item_code,'search-fixture',NULL,'活动备注检查',n.goal_id,n.id
            FROM route_nodes n WHERE n.id=:node AND n.user_id=:uid RETURNING id
        """),
            p,
        )
        journal = db.scalar(
            text("""
            INSERT INTO journals(user_id,kind,title,body,local_day)
            VALUES (:uid,'note','旧表记录','手写笔记正文查验 %_ 金额（元）','2026-12-02') RETURNING id
        """),
            p,
        )
        p.update(rid=rid, journal=journal)
        # Model an imported, pre-snapshot record regardless of the test host's
        # calendar. Keep its original chapter code and no catalog version.
        db.execute(
            text("UPDATE study_records SET history_material=NULL WHERE user_id=:uid AND id=:rid"), p
        )
        db.execute(text("INSERT INTO journal_records VALUES (:uid,:journal,:rid)"), p)
        db.execute(
            text("""
            INSERT INTO difficulties(user_id,record_id,category,description,resolution)
            VALUES (:uid,:rid,'knowledge','丙门店为何未合并金额（元）','排除中间表')
        """),
            p,
        )
        db.execute(
            text("""
            INSERT INTO outcomes(user_id,goal_id,kind,title,description,origin,topic_ids,local_day)
            SELECT :uid,n.goal_id,'project','月报成品','金额（元）经过复算','self',ARRAY[n.topic_code],'2026-12-03'
            FROM route_nodes n WHERE n.id=:node AND n.user_id=:uid
        """),
            p,
        )
    return str(correction)


def test_search_across_month_detail_paging_and_restore(owner, client, admin):
    goal, nodes = route(client, "跨周月报")
    early = seed_long_history(admin, owner.id, nodes["py.rename"])
    criteria = dict(start="2026-12-01", end="2026-12-21", topic_id="py.rename", goal_id=goal)
    match = {**criteria, "q": "金额（元）", "kind": "note"}
    hits = query(client, **match)
    assert hits["total"] == 122 and len(hits["items"]) == 20
    assert query(client, **match, page=7)["items"][-1]["id"] == early
    for scope in ({}, criteria):
        all_hits = [
            row
            for page in range(1, 8)
            for row in query(client, **scope, q="金额（元）", page=page)["items"]
        ]
        assert len(all_hits) == len({row["key"] for row in all_hits}) == 124
        assert {row["kind"] for row in all_hits} == {"note", "correction", "difficulty", "outcome"}
        for row in all_hits:
            if row["source"] == "node":
                assert row["extra"]["material"]["item_id"] == "rename"
            elif row["source"] in ("journal", "difficulty"):
                # The activity was backdated. Its explicit item survives without
                # attaching the current chapter version to a past event.
                assert row["extra"]["material"] is None
                assert row["extra"]["item_id"] == "rename"
    assert query(client, **match, page=30)["page"] == 7
    page2 = query(client, **match, page=2)
    assert all(h["id"] not in {i["id"] for i in hits["items"]} for h in page2["items"])
    for q, kind in (
        ("手写笔记正文查验", "note"),
        ("%_", "note"),
        ("丙门店", "difficulty"),
        ("排除中间表", "difficulty"),
        ("活动备注检查", "record"),
        ("旧表读入", "record"),
        ("为什么合计只有 200 元", "exercise"),
        ("经过复算", "outcome"),
    ):
        response = query(client, q=q, **criteria)
        if q == "旧表读入":
            # The linked problem carries this same activity caption.
            assert sorted(row["kind"] for row in response["items"]) == ["difficulty", "record"]
        else:
            assert response["total"] == 1 and response["items"][0]["kind"] == kind, q
    assert not query(client, **{**criteria, "start": "2026-12-02"}, q="早期订正")["items"]
    facts = query(client, **criteria, facets=True)["facets"]["py.rename"]
    assert facts == {"total": 246, "record": 121, "note": 123, "bookmark": 1, "outcome": 1}
    correction = query(client, item="node~" + early)["items"][0]
    original = query(client, kind="record", q="旧表读入")["items"][0]["key"]
    linked = query(client, item=original, goal_id=goal)["items"][0]["related"]
    assert sorted(row["kind"] for row in linked) == ["difficulty", "note"]
    assert correction["extra"]["exercise"] == "01" and correction["extra"]["edition"] == 1
    for version, action in enumerate(("trash", "restore"), 1):
        body = {"kind": "correction", "action": action, "version": version}
        res = client.post(ME + "/" + early + "/decisions", json=body, headers=headers())
        assert res.is_success, res.text
        assert post(client, item="node~" + early).status_code == (404 if version == 1 else 200)
        assert query(client, **match)["total"] == (121 if version == 1 else 122)


def test_hidden_browsing_is_not_searchable(owner, client, admin):
    event = remember(client, window())
    key = "browse~" + event["id"]
    assert query(client, kind="browse")["total"] == 1
    assert query(client, item=key)["expires"]
    change(client, enabled=False)
    assert query(client, kind="browse")["total"] == 0
    assert post(client, item=key).status_code == 404
    change(client, enabled=True)
    assert query(client, item=key)["total"] == 1
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE browsing_events SET opened_at=statement_timestamp()-interval '336 hours',
                expires_at=statement_timestamp() WHERE user_id=:uid
        """),
            {"uid": owner.id},
        )
    assert query(client, kind="browse")["total"] == 0
    assert post(client, item=key).status_code == 404


def test_private_material_belongs_only_to_owner(owner, client, admin, another):
    from test_library import book, chapter, private

    doc = private(client, book(chapter("本人合并表头讲义", "py.rename")))
    key = "resource~" + doc["id"]
    assert query(client, kind="resource", q="本人合并表头讲义")["items"][0]["key"] == key
    assert query(client, item=key)["items"][0]["title"] == doc["title"]
    with admin.begin() as db:
        db.execute(
            text("UPDATE resources SET status='withdrawn' WHERE owner_id=:uid AND code=:code"),
            {"uid": owner.id, "code": doc["id"]},
        )
    assert query(client, kind="resource", q="本人合并表头讲义")["items"] == []
    assert post(client, item=key).status_code == 404
    with admin.begin() as db:
        db.execute(
            text("UPDATE resources SET status='published' WHERE owner_id=:uid AND code=:code"),
            {"uid": owner.id, "code": doc["id"]},
        )
    enroll(admin, another)
    login(client, another.login())
    assert post(client, item=key).status_code == 404
    assert not query(client, kind="resource", q="本人合并表头讲义")["items"]


def test_use_is_searchable_by_actual_day(owner, client, admin):
    from test_s1_routes import pending
    from test_s5_reuse import finish_goal, usage

    gid = pending(client)
    finish_goal(client, gid)
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET achieved_at='2024-12-30 08:00+08' WHERE user_id=:uid"),
            {"uid": owner.id},
        )
    body = usage(day="2025-01-02", checklist="再验年月与币种")
    result = data(client.post(f"/api/v2/goals/{gid}/uses", json=body, headers=headers()), 201)
    selected = dict(kind="use", goal_id=gid, q="再验年月")
    hit = query(client, **selected, start="2025-01-02", end="2025-01-02")["items"][0]
    assert hit["key"] == "use~" + result["id"] and hit["day"] == "2025-01-02"
    assert query(client, item=hit["key"])["items"][0]["body"].endswith("再验年月与币种")
    assert not query(client, **selected, end="2025-01-01")["items"]
