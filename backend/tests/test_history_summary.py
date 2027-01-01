"""S5 calendar scopes on a PostgreSQL test learner. No permanent test accounts."""

from uuid import uuid4

import conftest
import pytest
import test_study as study
from sqlalchemy import text
from test_journals import decisions, extract, journal
from test_s1_activity import ACTIVITIES, COMPAT, INTENT, TIMER, switch
from test_study import RECORDS, data, error, headers, login, post

SUMMARY = "/api/v2/history/summary"
DEC = "2020-12-31"
JAN = "2021-01-01"
NEXT_WEEK = "2021-01-04"
other_learner = conftest.temporary_learner
monthly = study.monthly
at = study.at


def read(client, **kwargs):
    value = data(client.get(SUMMARY, params=kwargs))
    days = value["days"]
    assert days[0]["day"] == value["start"] and days[-1]["day"] == value["end"]
    assert all(sum(day[k] for day in days) == v for k, v in value["selected"].items())
    return value


def manual(client, day, seconds, **fields):
    body = dict(INTENT, local_day=day, origin_key=str(uuid4()), duration_sec=seconds, **fields)
    return data(post(client, ACTIVITIES, body), 201)


def counts(selected):
    return tuple(
        selected[k] for k in ("record_count", "duration_sec", "unknown_count", "zero_count")
    )


def test_calendar_and_ownership(client, admin, temporary_learner, other_learner):
    login(client, temporary_learner)
    error(client.get(SUMMARY), 404, "NOT_FOUND")
    switch(admin, temporary_learner)
    empty = read(client)
    assert empty["period"] == "week" and len(empty["days"]) == 7
    assert empty["start"] <= empty["today"] <= empty["end"]
    assert not any(empty["cumulative"].values())
    for params in (
        {"start": JAN},
        {"start": JAN, "end": DEC},
        {"start": "2020-01-01", "end": JAN},
        {"period": "week", "start": DEC, "end": JAN},
        {"day": "9999-12-31"},
    ):
        error(client.get(SUMMARY, params=params), 422, "INVALID_PERIOD")
    assert len(read(client, start="2020-01-01", end=DEC)["days"]) == 366
    assert len(read(client, period="month", day="2020-02-28")["days"]) == 29
    gid = data(
        post(
            client,
            "/api/v1/goals",
            {
                "title": "个人回顾",
                "kind": "project",
                "criteria": "核对金额",
                "domain_id": "python",
                "template_id": "excel-monthly",
            },
        ),
        201,
    )["id"]
    manual(client, DEC, 0, title="本人补录")
    assert read(client, goal_id=gid)["goals"][0]["id"] == gid
    switch(admin, temporary_learner, False)
    assert read(client)["cumulative"]["zero_count"] == 1
    login(client, other_learner)
    switch(admin, other_learner)
    error(client.get(SUMMARY, params={"goal_id": gid}), 404, "NOT_FOUND")
    assert read(client)["goals"] == []
    assert not any(read(client)["cumulative"].values())


def test_log_link_keeps_four_events_and_forty_minutes(client, admin, temporary_learner):
    login(client, temporary_learner)
    switch(admin, temporary_learner)
    saved = manual(client, DEC, 1200, title="练习")
    entry = journal(client, DEC, "练习 20 分钟。")
    preview = data(extract(client, entry))
    assert len(preview["items"]) == 1 and not preview["ability_hints"]
    assert counts(read(client, start=DEC, end=DEC)["selected"]) == (1, 1200, 0, 0)
    decision = {
        "item_id": preview["items"][0]["item_id"],
        "decision": "link",
        "record_id": saved["id"],
    }
    path = f"/api/v2/journals/{entry['id']}/extraction-decisions"
    body = decisions(preview, decision)
    assert data(post(client, path, body))["linked"] == [saved["id"]]
    assert data(post(client, path, body))["created"] == []
    for seconds in (600, 600, None):
        manual(client, DEC, seconds, title="独立练习")
    value = read(client, period="month", day=DEC)
    assert counts(value["selected"]) == counts(value["cumulative"]) == (4, 2400, 1, 0)
    assert value["selected"]["journal_count"] == value["selected"]["active_days"] == 1
    assert not any(read(client, period="month", day=JAN)["selected"].values())
    ids: set[str] = set()
    for offset in (0, 2):
        page = data(client.get(RECORDS, params={"limit": 2, "offset": offset}, headers=COMPAT))
        if not offset:
            ids = {item["id"] for item in page["items"]}
        else:
            assert len(ids.union(item["id"] for item in page["items"])) == 4


def test_record_activity_dates_and_outcome_dates(client, admin, temporary_learner):
    login(client, temporary_learner)
    switch(admin, temporary_learner)
    first = manual(client, DEC, 0, note="待确认表头")
    manual(client, JAN, None)
    journal(client, NEXT_WEEK, "继续核对", record_ids=[first["id"]], kind="note")
    data(
        post(
            client,
            "/api/v1/outcomes",
            {"title": "合并结果", "description": "核对完毕", "local_day": NEXT_WEEK},
        ),
        201,
    )
    week = read(client, period="week", day=JAN)
    assert (week["start"], week["end"]) == ("2020-12-28", "2021-01-03")
    assert counts(week["selected"]) == (2, 0, 1, 1)
    assert week["selected"]["active_days"] == 2
    assert week["selected"]["note_count"] == 1 and week["selected"]["outcome_count"] == 0
    assert week["cumulative"]["note_count"] == 2 and week["cumulative"]["outcome_count"] == 1
    assert counts(read(client, period="month", day=DEC)["selected"]) == (1, 0, 0, 1)
    january = read(client, period="month", day=JAN)
    assert counts(january["selected"]) == (1, 0, 1, 0)
    assert january["selected"]["outcome_count"] == 1
    span = read(client, start=JAN, end=NEXT_WEEK)
    assert len(span["days"]) == 4 and span["selected"] == january["selected"]
    recent = read(client, period="week", day=NEXT_WEEK)
    assert counts(recent["selected"]) == (0, 0, 0, 0)
    assert recent["selected"]["note_count"] == recent["selected"]["outcome_count"] == 1
    assert recent["cumulative"] == week["cumulative"]
    assert recent["earlier"] == []  # This week's outcome is not a past example.
    later = read(client, period="week", day="2021-01-11")
    assert not any(later["selected"].values())
    assert [(item["kind"], item["day"]) for item in later["earlier"]] == [("outcome", NEXT_WEEK)]


def test_old_bookmark_and_correction_dates(client, admin, temporary_learner, monthly):
    switch(admin, temporary_learner)
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,created_at,exercise_code,edition)
            SELECT user_id,goal_id,id,x.kind,x.body,'2020-12-31 23:00:00+08',x.code,x.edition
              FROM route_nodes CROSS JOIN (VALUES
                 ('bookmark','',NULL,NULL), ('correction','按门店核对','01',1),
                 ('solution','检查合计','01',2)) x(kind,body,code,edition)
             WHERE user_id=:uid AND topic_code='py.read' AND NOT removed
        """),
            {"uid": temporary_learner.id},
        )
    old = read(client, start=DEC, end=DEC)
    assert old["selected"]["bookmark_count"] == old["selected"]["correction_count"] == 1
    assert old["selected"]["note_count"] == 2
    assert old["earlier"] == []
    next_day = read(client, start=JAN, end=JAN)
    assert not any(next_day["selected"].values())
    assert [(item["kind"], item["day"]) for item in next_day["earlier"]] == [("bookmark", DEC)]
    with admin.begin() as db:
        db.execute(
            text("UPDATE node_notes SET deleted_at=now() WHERE user_id=:uid AND kind='bookmark'"),
            {"uid": temporary_learner.id},
        )
    assert read(client, start=JAN, end=JAN)["earlier"] == []


def test_more_than_one_hundred_events(client, admin, temporary_learner):
    login(client, temporary_learner)
    switch(admin, temporary_learner)
    earlier = manual(client, DEC, 1200)
    for _ in range(100):
        manual(client, JAN, 1)
    value = read(client, start=DEC, end=JAN)
    assert counts(value["selected"]) == (101, 1300, 0, 0)
    page = data(client.get(RECORDS, params={"limit": 100, "offset": 100}, headers=COMPAT))
    assert [r["id"] for r in page["items"]] == [earlier["id"]]
    entry = journal(client, JAN, "已计时 20 分钟", record_ids=[earlier["id"]])
    assert entry["record_ids"] == [earlier["id"]]
    assert counts(read(client, start=DEC, end=JAN)["selected"]) == (101, 1300, 0, 0)


def test_shared_log_and_deleted_record(client, admin, temporary_learner):
    study.seed_d04(client, admin, temporary_learner, shared_done=False)
    switch(admin, temporary_learner)
    with admin.connect() as db:
        task = db.scalar(
            text("""
            SELECT t.public_id FROM tasks t JOIN task_goals l ON (l.user_id,l.task_id)=(t.user_id,t.id)
            WHERE t.user_id=:uid GROUP BY t.public_id HAVING count(*)=2 LIMIT 1
        """),
            {"uid": temporary_learner.id},
        )
    items = [manual(client, DEC, sec, task_id=str(task)) for sec in (900, None, 0)]
    goals = items[0]["goal_ids"]
    assert len(goals) == 2
    for _ in range(2):
        journal(client, DEC, "重复引用", record_ids=[item["id"] for item in items])
    for goal in [None, *goals]:
        value = read(client, start=DEC, end=DEC, **({"goal_id": goal} if goal else {}))
        assert counts(value["selected"]) == (3, 900, 1, 1)
        assert value["selected"]["journal_count"] == 2
        if goal:
            entries = data(
                client.get(
                    "/api/v1/journals", params={"goal_id": goal, "start_day": DEC, "end_day": JAN}
                )
            )
            assert len(entries["items"]) == 2
    result = client.delete(
        f"{RECORDS}/{items[0]['id']}", headers={**COMPAT, **headers(etag=items[0]["etag"])}
    )
    assert result.status_code == 204
    assert counts(read(client, start=DEC, end=DEC)["selected"]) == (2, 0, 1, 1)


@pytest.mark.parametrize(
    "action, total", [("resume", 900), ("settle", 600), ("abandon", 0), ("pause", 0)]
)
def test_cross_month_clock_in_summary(client, admin, temporary_learner, monthly, at, action, total):
    switch(admin, temporary_learner)
    at("2020-12-31 23:45")
    started = study.start(client, monthly["py.files"])
    at("2020-12-31 23:55")
    held = study.transition(client, started, "hold")
    at("2021-01-01 00:10")
    if action in ("abandon", "pause"):
        study.transition(
            client, held, action, **({"segment_sec": 600} if action == "pause" else {})
        )
    else:
        if action == "resume":
            held = study.transition(client, held, "resume", segment_sec=600)
            at("2021-01-01 00:15")
        path = f"{TIMER}/{started['id']}/finish"
        command: dict[str, object] = {**INTENT, "version": held["version"]}
        if action == "resume":
            command["duration_mode"] = "measured"
        else:
            command["duration_sec"] = 600
        key = str(uuid4())
        saved = data(post(client, path, command, key), 201)
        assert saved["local_day"] == JAN and saved["duration_sec"] == total
        with admin.begin() as db:
            db.execute(
                text("UPDATE users SET timezone='America/Los_Angeles' WHERE id=:uid"),
                {"uid": temporary_learner.id},
            )
        assert data(post(client, path, command, key), 201) == saved
    assert not any(read(client, period="month", day=DEC)["selected"].values())
    january = read(client, period="month", day=JAN)
    assert counts(january["selected"]) == (int(bool(total)), total, 0, 0)
    assert january["selected"] == january["cumulative"]
