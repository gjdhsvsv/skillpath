"""NEW-14 / X-08. Compare identical public books through both ordering endpoints."""

from uuid import uuid4

import conftest
import pytest
from sqlalchemy import text
from test_accounts import GROUP
from test_goal_lifecycle import GOALS, confirm, preview
from test_study import API, data, headers, login, post

from app.route_planner import aggregate_quality
from app.s1 import configure

operator = conftest.temporary_learner
first = conftest.temporary_learner
second = conftest.temporary_learner
third = conftest.temporary_learner
fourth = conftest.temporary_learner
fifth = conftest.temporary_learner
voter = conftest.client


@pytest.fixture
def books(admin):
    """Publish a temporary tie with its own topic. Restore only this test's rows."""
    topic = "vote." + uuid4().hex[:8]
    codes = [f"{topic}-{suffix}" for suffix in "abc"]
    with admin.begin() as db:
        prior = db.execute(text("SELECT version,group_minimum FROM catalog_revision")).one()
        db.execute(
            text("""
                INSERT INTO topics(code,name,description,minutes,difficulty,domain_id)
                VALUES (:topic,'核对数字','按行核对数字',12,2,'python')
            """),
            {"topic": topic},
        )
        for code in codes:
            db.execute(
                text("""
                    INSERT INTO resources(code,title,kind,language,cost,currency,difficulty,
                                          source,status,library_managed,checked_on,minutes)
                    VALUES (:code,:code,'book','zh-CN',0,'CNY',2,'合成样本','published',
                            true,current_date,12)
                """),
                {"code": code},
            )
            db.execute(
                text("""
                    INSERT INTO resource_items(code,resource_code,title,position,location,minutes,device)
                    VALUES (:item,:code,'示例',1,'第一页',12,'any')
                """),
                {"code": code, "item": code + ".1"},
            )
            db.execute(
                text("""
                    INSERT INTO item_topics(item_code,topic_code,coverage,guidance)
                    VALUES (:item,:topic,'practice','核对每行数字。')
                """),
                {"topic": topic, "item": code + ".1"},
            )
        # Synthetic publication receipt for this tie only. S4 checks that the
        # version of a managed public book has a matching decision.
        receipt = db.scalar(
            text("""
                INSERT INTO material_reviews(operation,items,state,published_codes,decided_at)
                VALUES ('create',to_jsonb(CAST(:codes AS text[])),'published',:codes,now())
                RETURNING id
            """),
            {"codes": codes},
        )
    try:
        yield topic, codes
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM material_reviews WHERE id=:id"), {"id": receipt})
            db.execute(text("DELETE FROM resources WHERE code=ANY(:codes)"), {"codes": codes})
            db.execute(text("DELETE FROM topics WHERE code=:topic"), {"topic": topic})
            db.execute(
                text("UPDATE catalog_revision SET version=:version,group_minimum=:group_minimum"),
                dict(prior._mapping),
            )


def threshold(client, minimum):
    url = API + "/admin/knowledge"
    batch = {"version": data(client.get(url))["version"], "group_minimum": minimum}
    shown = data(post(client, url + "/previews", batch))
    body = {"batch": batch, "input_revision": shown["input_revision"]}
    assert data(post(client, url + "/decisions", body))["group_minimum"] == minimum


def consent(client, allowed):
    tag = client.get(GROUP).headers["etag"]
    reply = client.put(GROUP, json={"allowed": allowed}, headers={"If-Match": tag})
    assert data(reply)["allowed"] is allowed


def rate(client, code, helpful):
    path = f"/api/v2/materials/{code}/feedback"
    before = data(client.get(path))
    assert before["available"]
    payload = {key: before[key] for key in ("version", "resource_version")}
    payload["helpful"] = helpful
    after = data(client.put(path, json=payload, headers=headers()))
    assert after["helpful"] is helpful


def test_s1_material_votes_do_not_mix_with_feelings(
    books, client, voter, admin, operator, temporary_learner, first, second, third, fourth, fifth
):
    topic, (a, b, c) = books
    donors = [first, second, third, fourth, fifth]
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": operator.id})
    login(voter, operator)
    threshold(voter, 5)
    login(client, temporary_learner)
    current, _ = confirm(client, target_topic_ids=[topic], selected_resources={"1": c})
    choice = {"goal_id": current.removeprefix(GOALS + "/"), "stage": 1}

    def order(x, y):
        stage = preview(client, target_topic_ids=[topic])["plan"]["stages"][0]
        picks = [stage["primary"], *stage["alternatives"]]
        assert [p["resource_id"] for p in picks] == [x, y, c]
        cards = data(post(client, API + "/library/recommendations", choice))["items"]
        assert [r["code"] for r in cards] == [c, x, y]

    def scores():
        with admin.connect() as db:
            return aggregate_quality(db, [a, b, c], pilot=True)

    def enroll(user, write=True):
        with admin.begin() as db:
            configure(db, user.id, write=write)

    for donor in donors:
        login(voter, donor)
        consent(voter, True)
        with admin.begin() as db:
            db.execute(
                text("""
                    INSERT INTO study_records(user_id,local_day,origin_key,occurred_at,title,
                                              feeling,source,item_code,origin_tag)
                    VALUES (:uid,current_date,'legacy',now(),'示例','很顺利','manual',:item,'legacy')
                """),
                {"uid": donor.id, "item": b + ".1"},
            )
    order(b, a)  # Existing non-members still use the old five-person signal.
    enroll(temporary_learner)
    order(a, b)  # Old ratings never enter the pilot.
    for i, donor in enumerate(donors):
        enroll(donor)
        login(voter, donor)
        if donor == fifth:
            consent(voter, False)
        rate(voter, a, i > 0)
        rate(voter, b, True)
    assert scores() == {}
    order(a, b)
    consent(voter, True)
    assert scores() == {a: 0.8, b: 1.0}
    order(b, a)
    with admin.begin() as db:
        assert aggregate_quality(db, [a, b, c]) == {}
        db.execute(
            text("UPDATE study_records SET feeling='有些困难' WHERE user_id=ANY(:uids)"),
            {"uids": [d.id for d in donors]},
        )
        assert aggregate_quality(db, [a, b, c], pilot=True) == {a: 0.8, b: 1.0}
    order(b, a)
    enroll(temporary_learner, write=False)
    order(b, a)
    rate(voter, b, None)
    assert scores() == {a: 0.8}
    order(a, b)
    rate(voter, b, True)
    consent(voter, False)
    assert scores() == {}
    order(a, b)
    consent(voter, True)
    order(b, a)
    login(voter, operator)
    threshold(voter, None)
    order(a, b)
    threshold(voter, 5)
    order(b, a)
    # Each simulated invalidation is rolled back before the next check.
    for change in ("status='disabled'", "role='admin'"):
        with admin.connect() as db:
            db.execute(text(f"UPDATE users SET {change} WHERE id=:uid"), {"uid": fifth.id})
            assert aggregate_quality(db, [a, b], pilot=True) == {}
    for change in ("owner_id=:uid", "status='withdrawn'", "checked_on=NULL"):
        with admin.connect() as db:
            db.execute(
                text(f"UPDATE resources SET {change} WHERE code=:code"),
                {"uid": fifth.id, "code": b},
            )
            assert aggregate_quality(db, [a, b], pilot=True) == {a: 0.8}
    with admin.begin() as db:
        db.execute(text("UPDATE resources SET version=version+1 WHERE code=:code"), {"code": b})
    assert scores() == {a: 0.8}
    order(a, b)
