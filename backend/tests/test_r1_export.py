"""R1: actual ZIP contents, civil-day labels, deletion and source-aware restoration."""

import io
import json
from zipfile import ZipFile

import test_position_scope as scope
import test_privacy as privacy
from sqlalchemy import text
from test_journals import DIFFICULTIES
from test_study import API, data, finish, post, start

personal = privacy.personal
peer = privacy.peer
lesson = scope.lesson
LAST = {"start_day": "2026-12-31", "end_day": "2027-01-01"}
NEXT = {"start_day": "2027-01-01", "end_day": "2027-01-02"}


def files(client, user, **days):
    response = client.post(
        f"{API}/me/exports",
        json={
            "current_password": user.password,
            "categories": ["journals", "notes", "records", "difficulties"],
            **days,
        },
    )
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as bundle:
        assert bundle.testzip() is None
        return {name: bundle.read(name).decode() for name in bundle.namelist()}


def restore(client, item):
    path = f"{API}/recycle-bin/{item['kind']}/{item['id']}/decisions"
    body = {"version": item["version"], "decision": "restore"}
    response = client.post(
        path, json=body, headers=privacy.key(**{"If-Match": item["impact_etag"]})
    )
    assert response.status_code == 200


def test_export_preserves_v1_dates_and_names_inclusive_last_day(client, personal):
    for days, label in [
        (LAST, "2026-12-31"),
        ({"end_day": "2028-03-01"}, "2028-02-29"),
        ({"start_day": "2026-01-01"}, None),
        ({}, None),
        ({"end_day": "0001-01-01"}, None),
    ]:
        payload = files(client, personal, **days)
        index = json.loads(payload["manifest.json"])
        assert index["start_day"] == days.get("start_day")
        assert index["end_day"] == days.get("end_day") and index["end_exclusive"] is True
        assert index["end_day_inclusive"] == label
        assert "回收站" in payload["README.md"] and "草稿" in payload["README.md"]


def test_owner_journal_note_link_and_hidden_source_across_new_year(client, personal, peer, admin):
    p = {"u": personal.id, "v": peer}
    with admin.begin() as db:
        journal, note, *_ = db.scalars(
            text("""
            INSERT INTO journals(user_id,kind,title,body,local_day) VALUES
            (:u,'journal','日志','日志专属','2026-12-31'),
            (:u,'note','笔记','笔记专属','2026-12-31'),
            (:u,'note','次日','次日文字','2027-01-01'),
            (:v,'journal','同伴','同伴文字','2026-12-31') RETURNING id
        """),
            p,
        )
        record, _ = db.execute(
            text("""
            INSERT INTO study_records(user_id,title,source,local_day,occurred_at,origin_key,origin_tag)
            VALUES (:u,'本日活动','manual','2026-12-31','2026-12-31 23:59:59+08','r1','test'),
                   (:u,'次日活动','manual','2027-01-01','2027-01-01 00:00:00+08','r2','test')
            RETURNING id,public_id
        """),
            p,
        )
        db.execute(
            text("INSERT INTO journal_records VALUES (:u,:j,:r),(:u,:n,:r)"),
            {**p, "j": journal, "n": note, "r": record.id},
        )
        db.execute(
            text("""
            INSERT INTO difficulties(user_id,record_id,category,description,created_at)
            VALUES (:u,:r,'practice','关联的困难','2027-01-01 00:00:05+08')
        """),
            {**p, "r": record.id},
        )

    def check(writing, activity):
        pack = files(client, personal, **LAST)
        body = "".join(pack.values())
        assert (
            "次日" not in pack["records.json"] and "次日文字" not in body and "同伴文字" not in body
        )
        assert ("日志专属" in body) == ("笔记专属" in body) == writing
        assert ("本日活动" in body) == ("关联的困难" in body) == activity
        for category in ("journals", "notes"):
            rows = json.loads(pack[f"{category}/index.json"])
            assert len(rows) == int(writing)
            if writing:
                assert rows[0]["record_ids"] == ([str(record.public_id)] if activity else [])

    check(True, True)
    moved = [privacy.move(client, "journal", str(journal)), privacy.move(client, "note", str(note))]
    check(False, True)
    for row in moved:
        restore(client, row)
    check(True, True)
    moved_record = privacy.move(client, "record", str(record.public_id))
    check(True, False)
    restore(client, moved_record)
    check(True, True)
    tomorrow = "".join(files(client, personal, **NEXT).values())
    assert "次日活动" in tomorrow and "次日文字" in tomorrow
    assert "本日活动" not in tomorrow and "关联的困难" not in tomorrow


def test_pending_feedback_then_session_settlement_uses_same_day_as_history(
    client, personal, lesson, admin
):
    task, _ = lesson
    running = start(client, task)
    body = {
        "session_id": running["id"],
        "category": "practice",
        "description": "跨年反馈",
        "review_auth_rev": 0,
    }
    issue = data(post(client, DIFFICULTIES, body), 201)
    with admin.begin() as db:
        db.execute(
            text("UPDATE difficulties SET created_at='2026-12-31 23:59:59+08' WHERE id=:id"),
            {"id": issue["id"]},
        )

    def feedback(days):
        return json.loads(files(client, personal, **days)["difficulties.json"])

    assert feedback(LAST)[0]["local_day"] == "2026-12-31" and not feedback(NEXT)
    record = finish(client, running, "partial", duration_sec=90)
    with admin.begin() as db:
        db.execute(
            text("UPDATE study_records SET local_day='2027-01-01' WHERE public_id=:id"),
            {"id": record["id"]},
        )
    assert not feedback(LAST)
    (row,) = feedback(NEXT)
    assert row["local_day"] == "2027-01-01" and row["record_id"] is None
    moved = privacy.move(client, "record", record["id"])
    assert not feedback(LAST) and not feedback(NEXT)
    restore(client, moved)
    assert feedback(NEXT) == [row]
