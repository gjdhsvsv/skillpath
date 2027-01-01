"""F50 / F51 exercise the mounted routes with the runtime role on skillpath_test only."""

import csv
import io
import json
import secrets
from collections.abc import Iterator
from typing import cast, get_args
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from conftest import Learner
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.journal_records import Activity, add_activity
from app.privacy_cleanup import cleanup_subject, decisions
from app.privacy_export import Category
from app.profile import Basis, propose
from app.seed import DEMO, add_example_goals, create_learner
from app.study_options import options
from app.week import planning_context
from app.writes import fingerprint

API = "/api/v1"


def key(**extra: str) -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4()), **extra}


@pytest.fixture
def personal(client: TestClient, temporary_learner: Learner, admin: Engine) -> Iterator[Learner]:
    user = temporary_learner
    login = client.post(API + "/auth/session", json=user.login())
    assert login.status_code == 200
    identity = login.json()["data"]
    client.headers["X-CSRF-Token"] = identity["csrf_token"]
    try:
        yield user
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM account_events WHERE actor_id=:uid"), {"uid": user.id})
            db.execute(
                text("DELETE FROM privacy_events WHERE subject=:sid"),
                {"sid": UUID(identity["account"]["id"])},
            )


@pytest.fixture
def peer(admin: Engine) -> Iterator[int]:
    with admin.begin() as db:
        uid = create_learner(db, "test_" + secrets.token_hex(8), secrets.token_urlsafe())
    try:
        yield uid
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM users WHERE id=:uid"), {"uid": uid})


def impact(client: TestClient, kind: str, identifier: str) -> dict:
    response = client.get(API + "/deletion-impact", params={"kind": kind, "id": identifier})
    assert response.status_code == 200
    return response.json()["data"]


def move(client: TestClient, kind: str, identifier: str) -> dict:
    old = impact(client, kind, identifier)
    path = {"goal": "goals", "outcome": "outcomes", "record": "records"}.get(kind, "journals")
    response = client.delete(f"{API}/{path}/{identifier}", headers=key(**{"If-Match": old["etag"]}))
    assert response.status_code == 204
    item = impact(client, kind, identifier)
    assert item["version"] == old["version"] + 1 and item["recoverable"]
    return item


def erase(user: Learner, version: int) -> dict:
    return {
        "decision": "purge",
        "confirm": True,
        "current_password": user.password,
        "version": version,
    }


def test_export_whitelist_range_and_formats(
    client: TestClient, admin: Engine, personal: Learner, peer: int
):
    args = {"uid": personal.id, "other": peer, "code": "lib." + uuid4().hex}
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO learner_profiles(user_id,manual) VALUES
            (:uid,'{"major":"统计","secret_field":"private-marker"}')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO profile_suggestions(user_id,preference_key,source,proposed_value,basis,scope,state)
              VALUES(:uid,'session_min','statistics','25','{}','test','accepted')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level,updated_at)
            SELECT :uid,code,'understood','2026-02-01 10:00+08' FROM topics ORDER BY code LIMIT 1
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO knowledge_evidence(user_id,topic_code,level,reason,created_at)
            SELECT :uid,code,'learning','历史判断','2026-01-01 10:00+08' FROM topics ORDER BY code LIMIT 1
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO journals(user_id,kind,title,body,local_day,deleted_at) VALUES
            (:uid,'journal','本次日志','范围内正文','2026-01-01',NULL),
            (:uid,'note','本次笔记','笔记正文','2026-01-01',NULL),
            (:uid,'summary','已有报告','总结正文','2026-01-01',NULL),
            (:uid,'journal','早一天','日期外标记','2025-12-31',NULL),
            (:uid,'journal','结束当天','日期外标记','2026-01-02',NULL),
            (:uid,'journal','回收项','回收标记','2026-01-01',now()),
            (:other,'journal','另一账号','越权标记','2026-01-01',NULL)
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO resources(code,owner_id,library_managed,kind,title,status,url,checked_on)
            VALUES (:code,:uid,true,'book','个人教材','published',
                   'https://example.org/ref?discard=private-marker#section','2026-01-01')
        """),
            args,
        )
        goal = db.execute(
            text("""
            INSERT INTO goals(user_id,title,criteria,created_at) VALUES
                (:uid,'阅读计划','独立完成','2026-01-01 10:00+08') RETURNING id,public_id
        """),
            args,
        ).one()
        args["gid"] = goal.id
        stage = db.scalar(
            text("""
            INSERT INTO stages(user_id,goal_id,ordinal,title,milestone,primary_resource_code)
              VALUES(:uid,:gid,1,'第一阶段','读完',:code) RETURNING id
        """),
            args,
        )
        task = db.scalar(
            text("""
            INSERT INTO tasks(user_id,title,estimated_min,state)
              VALUES(:uid,'=1+1',30,'pending') RETURNING id
        """),
            args,
        )
        args.update({"tid": task, "stage": stage})
        db.execute(
            text("""
            INSERT INTO task_goals(user_id,task_id,goal_id,stage_id,ordinal)
            VALUES(:uid,:tid,:gid,:stage,1)
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,started_at)
             VALUES(:uid,:tid,'进度一','课后练习','task','paused','2026-01-01 12:00+08')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO outcomes(user_id,kind,title,description,url,origin,local_day)
             VALUES(:uid,'project','参考作品','第三方原件','https://example.org/item','reference','2026-01-01')
        """),
            args,
        )
    body = {
        "current_password": personal.password,
        "categories": list(get_args(Category)),
        "start_day": "2026-01-01",
        "end_day": "2026-01-02",
        "include_conversations": True,
    }
    response = client.post(API + "/me/exports", json=body)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment")
    with ZipFile(io.BytesIO(response.content)) as package:
        assert package.testzip() is None
        manifest = json.loads(package.read("manifest.json"))
        assert manifest["format_version"] == "1.0" and set(manifest["files"]) == set(
            package.namelist()
        )
        assert manifest["counts"]["conversations"] == 0
        assert json.loads(package.read("profile.json"))["manual"] == {"major": "统计"}
        assert json.loads(package.read("profile.json"))["confirmed_preferences"][0]["value"] == 25
        history = json.loads(package.read("knowledge.json"))[0]
        assert history["level"] is None and history["evidence"][0]["reason"] == "历史判断"
        assert json.loads(package.read("routes.json"))[0]["goal_id"] == str(goal.public_id)
        assert json.loads(package.read("resources.json"))[0]["url"] == "https://example.org/ref"
        assert (
            next(csv.DictReader(io.StringIO(package.read("tasks.csv").decode("utf-8-sig"))))[
                "title"
            ]
            == "'=1+1"
        )
        assert manifest["counts"]["sessions"] == 1
        for category, expected in (
            ("journals", "范围内正文"),
            ("notes", "笔记正文"),
            ("reports", "总结正文"),
        ):
            assert manifest["counts"][category] == 1
            path = json.loads(package.read(category + "/index.json"))[0]["path"]
            assert path.endswith(".md") and expected in package.read(path).decode()
        content = b"".join(package.read(name) for name in package.namelist())
        forbidden = (
            "private-marker",
            "越权标记",
            "日期外标记",
            "回收标记",
            "第三方原件",
            "password_hash",
            "token_hash",
            "login_sessions",
            "auth_rev",
            "session_epoch",
            "ai_calls",
            "user_id",
            personal.password,
            client.headers["X-CSRF-Token"],
        )
        assert all(mark.encode() not in content for mark in forbidden)
    limited = client.post(
        API + "/me/exports", json={"categories": ["notes"], "current_password": personal.password}
    )
    assert limited.status_code == 200
    with ZipFile(io.BytesIO(limited.content)) as package:
        assert all(
            n in ("README.md", "manifest.json") or n.startswith("notes/")
            for n in package.namelist()
        )


def test_export_requires_owner_csrf_password_and_valid_filters(
    client: TestClient, personal: Learner
):
    path = API + "/me/exports"
    body = {"current_password": personal.password, "categories": ["profile"]}
    assert client.post(path, json=body, headers={"X-CSRF-Token": ""}).status_code == 403
    assert (
        client.post(path, json=body, headers={"Origin": "https://example.org"}).status_code == 403
    )
    assert client.post(path, json={**body, "current_password": "incorrect"}).status_code == 403
    for bad in (
        {"categories": []},
        {"categories": ["profile", "profile"]},
        {"categories": ["login_sessions"]},
        {"include_conversations": "false"},
        {"user_id": personal.id},
        {"start_day": 123},
        {"start_day": "2026-02-01", "end_day": "2026-02-01"},
    ):
        assert client.post(path, json={**body, **bad}).status_code == 422
    for _ in range(19):
        cast(FastAPI, client.app).state.login_limit.check("export")
    limited = client.post(path, json=body)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0


def test_admin_cannot_manage_or_export_another_learner(
    client: TestClient,
    admin: Engine,
    personal: Learner,
    peer: int,
):
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": personal.id})
        jid = db.scalar(
            text("""
            INSERT INTO journals(user_id,kind,body,local_day,deleted_at)
            VALUES(:other,'note','other-private',current_date,now()) RETURNING id
        """),
            {"other": peer},
        )
    assert client.get(API + "/recycle-bin").json()["data"] == []
    assert (
        client.get(API + "/deletion-impact", params={"kind": "note", "id": str(jid)}).status_code
        == 404
    )
    path = f"{API}/recycle-bin/note/{jid}/decisions"
    for decision in ({"version": 1, "decision": "restore"}, erase(personal, 1)):
        assert client.post(path, json=decision, headers=key()).status_code == 404
    with admin.begin() as db:
        db.execute(text("UPDATE journals SET deleted_at=NULL WHERE user_id=:uid"), {"uid": peer})
    result = client.post(
        API + "/me/exports", json={"categories": ["notes"], "current_password": personal.password}
    )
    assert result.status_code == 200
    with ZipFile(io.BytesIO(result.content)) as package:
        assert json.loads(package.read("notes/index.json")) == []


def test_journal_impact_replay_and_purge(client: TestClient, admin: Engine, personal: Learner):
    day = client.get(API + "/journal-options").json()["data"]["today"]
    creation = key()
    content = {"local_day": day, "body": "学习数据表 20 分钟", "kind": "journal"}
    note = client.post(API + "/journals", json=content, headers=creation)
    assert note.status_code == 201
    jid = note.json()["data"]["id"]
    args = {
        "uid": personal.id,
        "jid": UUID(jid),
        "job": uuid4(),
        "tag": fingerprint([personal.id, "journal_extract", content["body"], [], False]),
    }
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO service_drafts(id,user_id,purpose,source_tag,context_tag,target,auth_rev,service_epoch,
                                        status,candidate,decision)
            VALUES(:job,:uid,'journal_extract',:tag,'context','test',1,1,'succeeded','{}','accept')
        """),
            args,
        )
        db.execute(
            text("""
            UPDATE journals SET extraction_id=gen_random_uuid(),
                extraction=jsonb_build_object('service_job_id',CAST(:job AS text))
            WHERE user_id=:uid AND id=:jid
        """),
            args,
        )
    path = f"{API}/recycle-bin/journal/{jid}/decisions"
    assert client.post(path, json=erase(personal, 1), headers=key()).status_code == 404
    item = move(client, "journal", jid)
    assert client.get(API + "/recycle-bin?kind=note").json()["data"] == []
    assert client.get(API + "/recycle-bin?kind=journal&page_size=1").json()["data"][0]["id"] == jid
    assert client.get(API + "/recycle-bin?page_size=101").status_code == 422
    command = {"decision": "restore", "version": item["version"]}
    assert client.post(path, json=command).status_code == 400
    assert client.post(path, json={**command, "version": 1}, headers=key()).status_code == 409
    assert (
        client.post(path, json=command, headers=key(**{"If-Match": '"obsolete"'})).status_code
        == 412
    )
    restore_key = key(**{"If-Match": item["impact_etag"]})
    result = client.post(path, json=command, headers=restore_key)
    assert result.status_code == 200 and result.json()["data"]["version"] == 3
    assert (
        client.post(path, json=command, headers=restore_key).headers["idempotency-replayed"]
        == "true"
    )
    assert client.post(path, json=erase(personal, 2), headers=restore_key).status_code == 409
    item = move(client, "journal", jid)
    assert client.post(path, json=command, headers=restore_key).status_code == 404
    version = item["version"]
    purge = erase(personal, version)
    assert client.post(path, json={**purge, "confirm": False}, headers=key()).status_code == 422
    assert (
        client.post(
            path, json={**purge, "current_password": "incorrect"}, headers=key()
        ).status_code
        == 403
    )
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO working_drafts(user_id,kind,draft_key,content)
             VALUES(:uid,'journal',CAST(:jid AS text),'{}')
        """),
            args,
        )
        assert db.scalar(
            text("SELECT candidate IS NOT NULL FROM service_drafts WHERE user_id=:uid AND id=:job"),
            args,
        )
    # The base version did not change, but the references displayed for confirmation did.
    assert (
        client.post(path, json=purge, headers=key(**{"If-Match": item["impact_etag"]})).status_code
        == 412
    )
    updated = impact(client, "journal", jid)
    headers = key(**{"If-Match": updated["impact_etag"]})
    assert client.post(path, json=purge, headers=headers).status_code == 204
    retry = client.post(path, json=purge, headers=headers)
    assert retry.status_code == 204 and retry.headers["idempotency-replayed"] == "true"
    assert (
        client.post(
            path, json={**purge, "current_password": "incorrect"}, headers=headers
        ).status_code
        == 403
    )
    assert client.post(API + "/journals", json=content, headers=creation).status_code == 404
    with admin.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM working_drafts WHERE user_id=:uid"), args)
        assert not db.scalar(
            text("SELECT 1 FROM service_drafts WHERE user_id=:uid AND candidate IS NOT NULL"), args
        )
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM privacy_events WHERE action='purge' AND object_id=CAST(:jid AS text)
        """),
                args,
            )
            == 1
        )


def test_same_text_never_links_a_note_summary_or_local_extraction_to_a_service_job(
    client: TestClient, admin: Engine, personal: Learner
):
    content = "同名同内容"
    args = {
        "uid": personal.id,
        "job": uuid4(),
        "body": content,
        "tag": fingerprint([personal.id, "journal_extract", content, [], False]),
    }
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO service_drafts(id,user_id,purpose,source_tag,context_tag,target,auth_rev,
                                       status,candidate,decision)
            VALUES(:job,:uid,'journal_extract',:tag,'context','test',1,'succeeded','{}','accept')
        """),
            args,
        )
        rows = db.execute(
            text("""
            INSERT INTO journals(user_id,kind,source,title,body,local_day,extraction_id,extraction)
            VALUES (:uid,'note','manual',:body,:body,current_date,NULL,NULL),
                   (:uid,'summary','generated',:body,:body,current_date,NULL,NULL),
                   (:uid,'journal','manual',:body,:body,current_date,:job,'{"items":[]}'),
                   (:uid,'journal','manual',:body,:body,current_date,gen_random_uuid(),
                      jsonb_build_object('service_job_id',CAST(:job AS text))),
                   (:uid,'journal','manual',:body,:body,current_date,gen_random_uuid(),
                      jsonb_build_object('service_job_id',CAST(:job AS text)))
            RETURNING id,kind
        """),
            args,
        ).all()
    for index, row in enumerate(rows):
        if index == 4:
            original = impact(client, "journal", str(row.id))
            edit = client.patch(
                f"{API}/journals/{row.id}",
                json={"body": "已编辑的正文"},
                headers=key(**{"If-Match": original["etag"]}),
            )
            assert edit.status_code == 200 and edit.json()["data"]["extraction_id"] is None
        moved = move(client, row.kind, str(row.id))
        result = client.post(
            f"{API}/recycle-bin/{row.kind}/{row.id}/decisions",
            json=erase(personal, moved["version"]),
            headers=key(),
        )
        assert result.status_code == 204
        with admin.connect() as db:
            assert db.scalar(
                text("""
                SELECT candidate IS NOT NULL FROM service_drafts WHERE user_id=:uid AND id=:job
            """),
                args,
            ) == (index < 4)


def test_goal_recovery_never_reinstates_an_old_plan_and_preserves_shared_history(
    client: TestClient,
    admin: Engine,
    personal: Learner,
):
    args = {"uid": personal.id}
    with admin.begin() as db:
        goals = db.execute(
            text("""
            INSERT INTO goals(user_id,title,criteria) VALUES
                (:uid,'原目标','完成练习'),(:uid,'共享目标','读完') RETURNING id,public_id
        """),
            args,
        ).all()
        gid = str(goals[0].public_id)
        task = db.scalar(
            text("""
            INSERT INTO tasks(user_id,title,estimated_min,state)
              VALUES(:uid,'读表',20,'pending') RETURNING id
        """),
            args,
        )
        args.update({"g1": goals[0].id, "g2": goals[1].id, "tid": task})
        db.execute(
            text("""
            INSERT INTO task_goals(user_id,task_id,goal_id,ordinal)
              VALUES(:uid,:tid,:g1,1),(:uid,:tid,:g2,1)
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key)
             VALUES(:uid,:tid,now(),current_date,45,'history')
        """),
            args,
        )
        oid = db.scalar(
            text("""
            INSERT INTO outcomes(user_id,kind,goal_id,title,description,origin,local_day)
            VALUES(:uid,'project',:g1,'保留成果','内容','self',current_date) RETURNING id
        """),
            args,
        )
        pid = db.scalar(
            text("""
            INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                                      strategy,available_min,cap_min,scheduled_min)
            VALUES(:uid,'2026-01-05',1,1,'sample','history','initial',60,48,20) RETURNING id
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                                     minutes,completed,locked,change,reason)
            VALUES(:uid,:pid,:tid,'读表',ARRAY['改名前的标题','共享目标'],'2026-01-05',720,
                   20,false,false,'added','练习')
        """),
            {**args, "pid": pid},
        )
    item = move(client, "goal", gid)
    assert item["counts"]["shared_tasks"] == 1 and item["counts"]["records"] == 1
    path = f"{API}/recycle-bin/goal/{gid}/decisions"
    result = client.post(
        path, json={"version": item["version"], "decision": "restore"}, headers=key()
    )
    assert result.status_code == 200 and result.json()["data"]["not_restored"]
    assert client.get(API + "/goals/" + gid).json()["data"]["state"] == "paused"
    item = move(client, "goal", gid)
    assert (
        client.post(path, json=erase(personal, item["version"]), headers=key()).status_code == 204
    )
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT status FROM weekly_plans WHERE user_id=:uid"), args) == "history"
        )
        assert db.scalar(text("SELECT goal_titles FROM plan_entries WHERE user_id=:uid"), args) == [
            "共享目标"
        ]
        assert (
            db.scalar(text("SELECT goal_id FROM task_goals WHERE user_id=:uid"), args) == args["g2"]
        )
        assert (
            db.scalar(text("SELECT goal_id FROM record_goals WHERE user_id=:uid"), args)
            == args["g2"]
        )
    artifact = client.get(f"{API}/outcomes/{oid}").json()["data"]
    assert artifact["goal_id"] is None and artifact["title"] == "保留成果"
    moved = move(client, "outcome", str(oid))
    assert (
        client.post(
            f"{API}/recycle-bin/outcome/{oid}/decisions",
            json={"decision": "restore", "version": moved["version"]},
            headers=key(),
        ).status_code
        == 200
    )


@pytest.mark.parametrize("edited", [False, True])
def test_rejecting_a_model_preference_records_one_private_decision(
    client: TestClient, admin: Engine, personal: Learner, edited: bool
):
    with admin.begin() as db:
        uid = personal.id
        subject = db.execute(
            text("SELECT public_id FROM users WHERE id=:uid"), {"uid": uid}
        ).scalar_one()
        sid = propose(
            db,
            uid,
            "session_min",
            32,
            source="model",
            basis=Basis(description="私有说明"),
            scope="合成时长",
        )
    path = f"{API}/me/profile-suggestions/{sid}/decisions"
    assert (
        client.post(path, headers=key(), json={"decision": "accept", "version": 1}).status_code
        == 200
    )
    if edited:
        assert (
            client.post(
                path, headers=key(), json={"decision": "edit", "value": 18, "version": 2}
            ).status_code
            == 200
        )
    with admin.connect() as db:
        assert not decisions(db, subject=subject)
    headers = key()
    reject = {"decision": "reject", "version": 3 if edited else 2}
    assert client.post(path, headers=headers, json=reject).status_code == 200
    assert client.post(path, headers=headers, json=reject).headers["idempotency-replayed"] == "true"
    assert "session_min" not in client.get(API + "/me/profile").json()["data"]["effective"]
    with admin.connect() as db:
        (event,) = decisions(db, subject=subject)
        assert (event.action, event.kind, event.object_id) == (
            "purge",
            "suggestion_rejection",
            str(sid),
        )
        assert all(
            word not in event.model_dump_json() for word in ("私有说明", "合成时长", "session_min")
        )


@pytest.mark.parametrize("source,with_session", [("manual", True), ("journal", False)])
def test_only_main_session_completion_can_release_a_dependent_task(
    client: TestClient, admin: Engine, personal: Learner, source: str, with_session: bool
):
    uid = personal.id
    extra = None
    with admin.begin() as db:
        add_example_goals(db, uid, json.loads(DEMO.read_text(encoding="utf-8")))
        first = db.execute(
            text("""
            SELECT t.id,t.public_id AS task,r.public_id AS record,r.local_day,r.session_id
              FROM tasks t JOIN study_records r ON (r.user_id,r.task_id)=(t.user_id,t.id)
             WHERE t.user_id=:uid AND r.origin_key='D04-T1'
        """),
            {"uid": uid},
        ).one()
        assert first.session_id is None
        if with_session:
            db.execute(
                text("""
                WITH timed AS (
                    INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,started_at,ended_at)
                    VALUES(:uid,:task,'原练习','练习','task','settled',now(),now()) RETURNING id
                )
                UPDATE study_records SET session_id=timed.id FROM timed
                 WHERE user_id=:uid AND public_id=:id
            """),
                {"uid": uid, "task": first.id, "id": first.record},
            )
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,result)
            VALUES(:uid,:task,now(),:day,12,'earlier-partial','partial')
        """),
            {"uid": uid, "task": first.id, "day": first.local_day},
        )
        if source == "journal":
            extra = str(
                add_activity(
                    db,
                    planning_context(db, uid, write=True),
                    Activity(local_day=first.local_day, task_id=first.task, feeling=None),
                    "journal",
                    "journal:extra",
                )
            )
    if source == "manual":
        added = client.post(
            API + "/records",
            headers=key(),
            json={
                "task_id": str(first.task),
                "local_day": first.local_day.isoformat(),
                "origin_key": "manual-extra",
                "result": "completed",
            },
        )
        assert added.status_code == 201
        extra = added.json()["data"]["id"]
    assert extra is not None

    def assert_ready(expected: bool) -> None:
        pending = client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"]
        assert [t["id"] for t in pending] == ([] if expected else [str(first.task)])
        with admin.connect() as db:
            assert any(item.title == "筛选数据" for item in options(db, uid)) is expected

    def restore(record: str, version: int) -> None:
        res = client.post(
            f"{API}/recycle-bin/record/{record}/decisions",
            headers=key(),
            json={"decision": "restore", "version": version},
        )
        assert res.status_code == 200

    original = str(first.record)
    assert_ready(True)
    assert impact(client, "record", original)["counts"]["review_tasks"] == 1
    removed = move(client, "record", original)
    assert_ready(False)
    assert impact(client, "record", extra)["counts"]["review_tasks"] == 0
    secondary = move(client, "record", extra)
    restore(extra, secondary["version"])
    assert_ready(False)
    restore(original, removed["version"])
    assert_ready(True)

    # A later manual deletion must not undo the learner's explicit confirmation.
    removed = move(client, "record", original)
    (task,) = client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"]
    confirmed = client.post(
        f"{API}/me/task-reviews/{first.task}/decisions",
        headers=key(),
        json={"decision": "keep_completed", "version": task["version"]},
    )
    assert confirmed.status_code == 204
    secondary = move(client, "record", extra)
    assert_ready(True)
    restore(extra, secondary["version"])
    restore(original, removed["version"])
    assert_ready(True)


@pytest.mark.parametrize("choice,state", [("keep_completed", "completed"), ("reopen", "pending")])
def test_deleted_evidence_and_cascading_review_are_isolated(
    client: TestClient,
    admin: Engine,
    personal: Learner,
    choice: str,
    state: str,
):
    args = {"uid": personal.id}
    with admin.begin() as db:
        topic = db.scalar(text("SELECT code FROM topics ORDER BY code LIMIT 1"))
        args["topic"] = topic
        args["task"] = db.scalar(
            text("""
            INSERT INTO tasks(user_id,title,state,completed_at,estimated_min,topic_code)
            VALUES(:uid,'原练习','completed',now(),30,:topic) RETURNING id
        """),
            args,
        )
        session_sql = text("""
            INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,
                                       recommendation_id,started_at,ended_at)
            VALUES(:uid,:task,'学习','练习','task','settled',:review,now(),now()) RETURNING id
        """)
        record_sql = text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,
                                      session_id,recommendation_id)
            VALUES(:uid,:task,now(),current_date,45,:origin,:sid,:review) RETURNING id,public_id
        """)
        first = {**args, "review": None, "origin": "first"}
        first["sid"] = db.scalar(session_sql, first)
        record = db.execute(record_sql, first).one()
        did = db.scalar(
            text("""
            INSERT INTO difficulties(user_id,task_id,session_id,record_id,category,description)
            VALUES(:uid,:task,:sid,:rid,'knowledge','局部依据') RETURNING id
        """),
            {**first, "rid": record.id},
        )
        second = {**args, "review": did, "origin": "second"}
        second["sid"] = db.scalar(session_sql, second)
        followup = db.execute(record_sql, second).one()
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level) VALUES(:uid,:topic,'applied')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO knowledge_evidence(user_id,topic_code,level,reason,evidence_refs) VALUES
              (:uid,:topic,'applied','唯一依据',ARRAY[CAST(:first AS uuid)]),
              (:uid,:topic,'learning','私有摘录',ARRAY[CAST(:first AS uuid),CAST(:second AS uuid)])
        """),
            {**args, "first": record.public_id, "second": followup.public_id},
        )
    item = move(client, "record", str(record.public_id))
    assert item["counts"]["review_topics"] == 1 and item["counts"]["review_tasks"] == 1
    assert client.get(API + "/recycle-bin").json()["meta"]["review_topics"] == 1
    path = f"{API}/recycle-bin/record/{record.public_id}/decisions"
    result = client.post(path, json=erase(personal, item["version"]), headers=key())
    assert result.status_code == 204
    assert client.get(f"{API}/records/{record.public_id}").status_code == 404
    retained = client.get(f"{API}/records/{followup.public_id}")
    assert retained.status_code == 200
    assert retained.json()["data"]["recommendation_id"] == str(did)
    assert retained.json()["data"]["version"] == 1
    assert impact(client, "record", str(followup.public_id))["counts"]["review_tasks"] == 0
    task = client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"][0]
    review_path = f"{API}/me/task-reviews/{task['id']}/decisions"
    command = {"decision": choice, "version": task["version"]}
    assert (
        client.post(
            review_path, json={**command, "version": task["version"] + 1}, headers=key()
        ).status_code
        == 409
    )
    review_key = key()
    assert client.post(review_path, json=command, headers=review_key).status_code == 204
    assert (
        client.post(review_path, json=command, headers=review_key).headers["idempotency-replayed"]
        == "true"
    )
    assert client.post(review_path, json=command, headers=key()).status_code == 409
    assert client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"] == []
    with admin.connect() as db:
        assert db.scalar(text("SELECT state FROM tasks WHERE user_id=:uid"), args) == state
        assert (
            db.scalar(text("SELECT sum(duration_sec) FROM study_records WHERE user_id=:uid"), args)
            == 45
        )
        evidence = db.execute(
            text("""
            SELECT reason,evidence_refs FROM knowledge_evidence WHERE user_id=:uid
        """),
            args,
        ).one()
        assert evidence.evidence_refs == [followup.public_id] and evidence.reason != "私有摘录"
        assert db.scalar(text("SELECT needs_review FROM knowledge_status WHERE user_id=:uid"), args)
        assert (
            db.scalar(
                text(
                    "SELECT id FROM study_sessions WHERE user_id=:uid AND recommendation_id IS NULL"
                ),
                args,
            )
            == second["sid"]
        )
        assert not db.scalar(text("SELECT 1 FROM difficulties WHERE user_id=:uid"), args)


def test_purge_retires_only_affected_review_calls_before_jobs_cascade(
    client: TestClient, admin: Engine, personal: Learner, peer: int
):
    args = {"uid": personal.id, "other": peer, "did": uuid4()}
    with admin.begin() as db:
        original = db.execute(
            text("""
            INSERT INTO study_records(user_id,title,source,local_day,occurred_at,origin_key,origin_tag)
            VALUES(:uid,'练习','manual',current_date,now(),'one','test') RETURNING id,public_id
        """),
            args,
        ).one()
        db.execute(
            text("""
            INSERT INTO difficulties(id,user_id,record_id,category,description)
            VALUES(:did,:uid,:rid,'knowledge','合成困难')
        """),
            {**args, "rid": original.id},
        )
        db.execute(
            text("""
            INSERT INTO review_jobs(user_id,source_id,source_version,auth_rev,target,status,started_at)
            SELECT :uid,:did,n,1,'test',CASE WHEN n=3 THEN 'succeeded' ELSE 'running' END,now()
            FROM generate_series(1,3) n
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO ai_calls(user_id,source_id,source_version,purpose,auth_rev,model,template_version,
                                 reserved_tokens,state,started_at,input_tokens,output_tokens)
            VALUES (:uid,:did,1,'difficulty_review',1,'test','1',31,'reserved',NULL,NULL,NULL),
                   (:uid,:did,2,'difficulty_review',1,'test','1',32,'running',now(),NULL,NULL),
                   (:uid,:did,3,'difficulty_review',1,'test','1',33,'succeeded',now(),10,8),
                   (:uid,:did,1,'goal_parse',1,'test','1',34,'running',now(),NULL,NULL),
                   (:other,:did,1,'difficulty_review',1,'test','1',35,'reserved',NULL,NULL,NULL)
        """),
            args,
        )
    moved = move(client, "record", str(original.public_id))
    path = f"{API}/recycle-bin/record/{original.public_id}/decisions"
    headers = key()
    command = erase(personal, moved["version"])
    # A worker may hold the job while waiting for the user lock. The failed
    # attempt must not consume the idempotency key or settle part of the ledger.
    with admin.connect() as busy:
        busy.execute(
            text("""
            SELECT id FROM review_jobs WHERE user_id=:uid AND source_id=:did
            AND source_version=2 FOR UPDATE
        """),
            args,
        )
        assert client.post(path, json=command, headers=headers).status_code == 409
        assert (
            busy.scalar(
                text("""
            SELECT count(*) FROM ai_calls WHERE user_id=:uid AND purpose='difficulty_review'
              AND state IN ('reserved','running')
        """),
                args,
            )
            == 2
        )
    assert client.post(path, json=command, headers=headers).status_code == 204
    assert (
        client.post(path, json=command, headers=headers).headers["idempotency-replayed"] == "true"
    )
    with admin.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM review_jobs WHERE user_id=:uid"), args)
        calls = (
            db.execute(
                text("""
            SELECT reserved_tokens,state,finished_at IS NOT NULL,input_tokens,output_tokens,
                   reconciled_at IS NOT NULL FROM ai_calls WHERE source_id=:did ORDER BY reserved_tokens
        """),
                args,
            )
            .tuples()
            .all()
        )
        assert calls == [
            (31, "cancelled", True, None, None, False),
            (32, "uncertain", False, None, None, False),
            (33, "succeeded", False, 10, 8, False),
            (34, "running", False, None, None, False),
            (35, "reserved", False, None, None, False),
        ]
    history = client.get(API + "/me/ai-activity").json()["data"]["items"]
    assert any(item["status"] == "uncertain" and item["job_id"] is None for item in history)


def test_expiry_is_enforced_before_cleanup_and_only_for_selected_owner(
    client: TestClient,
    admin: Engine,
    personal: Learner,
    peer: int,
):
    args = {"uid": personal.id, "other": peer}
    with admin.begin() as db:
        subject = db.scalar(text("SELECT public_id FROM users WHERE id=:uid"), args)
        rows = db.execute(
            text("""
            INSERT INTO journals(user_id,kind,local_day,body,deleted_at) VALUES
              (:uid,'note',current_date,'expired',clock_timestamp()-interval '720 hours'),
              (:uid,'note',current_date,'retained',clock_timestamp()-interval '719 hours'),
              (:other,'journal',current_date,'other',clock_timestamp()-interval '721 hours')
            RETURNING id
        """),
            args,
        ).all()
    values = client.get(API + "/recycle-bin?kind=note").json()["data"]
    assert [r["id"] for r in values] == [str(rows[1].id)]
    cmd = {"decision": "restore", "version": 1}
    assert (
        client.post(
            f"{API}/recycle-bin/note/{rows[0].id}/decisions", json=cmd, headers=key()
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{API}/recycle-bin/note/{rows[1].id}/decisions", json=cmd, headers=key()
        ).status_code
        == 200
    )
    with admin.begin() as db:
        assert cleanup_subject(db, subject) == (0, 1)
        assert cleanup_subject(db, subject) == (0, 0)
        assert db.scalar(text("SELECT count(*) FROM journals WHERE user_id=:other"), args) == 1
