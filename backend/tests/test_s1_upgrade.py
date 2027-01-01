"""H05. Compare two consecutive upgrades on isolated empty and 0020 database copies.

Only tests/s1_isolated.py owns the disposable cluster. Database templates exercise
physical copying on that cluster, not production archive encryption or recovery.
"""

import io
import json
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from alembic import command
from alembic.config import Config
from conftest import Learner
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError
from test_study import RECORDS, SESSIONS, data, error, login, post

from app import backup
from app.catalog import Catalog
from app.config import ROOT, Settings
from app.main import create_app
from app.manage import bootstrap
from app.privacy_cleanup import decisions, replay_events
from app.s1 import configure
from app.seed import create_learner, insert_catalog, release_reviewed_sample
from app.writes import fingerprint


@contextmanager
def connection(settings: Settings) -> Iterator[Connection]:
    engine = settings.engine(admin=True)
    try:
        with engine.begin() as db:
            assert db.scalar(text("SELECT current_database()")) == settings.database
            yield db
    finally:
        engine.dispose()


def migration(db: Connection) -> Config:
    config = Config(str(ROOT / "backend/alembic.ini"))
    config.attributes["connection"] = db
    return config


@pytest.fixture
def isolated_db(settings: Settings):
    # Never create siblings of a developer's or CI's persistent skills database.
    root = settings.directory.parent.parent.resolve()
    if (
        settings.port == 55434
        or settings.environment != "test"
        or settings.database != "skillpath_test"
        or not root.name.startswith("skillpath-s1-")
        or root != Path.home().resolve()
    ):
        pytest.skip("Requires the disposable cluster from tests/s1_isolated.py.")
    control = settings.engine(admin=True)
    try:
        with control.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            assert (
                Path(db.exec_driver_sql("SHOW data_directory").scalar_one()).resolve()
                == root / "data"
            )
            assert db.exec_driver_sql("SELECT current_database()").scalar_one() == "skillpath_test"
            made: list[str] = []

            def empty_or_copy(source: Settings | None = None) -> Settings:
                name = "s1_copy_" + uuid4().hex
                template = "template0"
                if source is not None:
                    assert source.database in made
                    template = source.database
                db.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
                made.append(name)
                return replace(settings, database=name)

            try:
                yield empty_or_copy
            finally:
                for name in reversed(made):
                    db.exec_driver_sql(f'DROP DATABASE "{name}"')
    finally:
        control.dispose()


def legacy(db: Connection) -> tuple[Learner, str]:
    command.upgrade(migration(db), "0020_retry_receipts")
    catalog = Catalog.load()
    insert_catalog(db, catalog)
    release_reviewed_sample(db, catalog)
    insert_catalog(db, catalog.additions(), package="python-v1")
    password = secrets.token_urlsafe()
    learner = Learner(create_learner(db, "s1_migrate", password), "s1_migrate", password)
    params = {"uid": learner.id}
    # The old staged relationship gives one unambiguous book position and a shared task.
    db.execute(
        text("""
        INSERT INTO goals (user_id,title,criteria)
        VALUES (:uid,'月报','核对总量'),(:uid,'分析','核对单价')
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO stages (user_id,goal_id,ordinal,title,milestone)
        SELECT user_id,id,1,'导入','核对工作表' FROM goals WHERE user_id=:uid
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO tasks (user_id,title,estimated_min,state,topic_code,item_code,completion_rule)
        VALUES (:uid,'读取工作表',15,'pending','py.read','read-excel','列出表头'),
               (:uid,'统一表头',12,'pending','py.rename','rename','统一列名')
    """),
        params,
    )
    db.execute(
        text("""
        UPDATE tasks SET state='completed',completed_at='2020-12-31T20:00+08'
        WHERE user_id=:uid AND topic_code='py.rename'
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO task_goals (user_id,task_id,goal_id,stage_id,ordinal)
        SELECT t.user_id,t.id,g.id,s.id,CASE WHEN t.topic_code='py.read' THEN 1 ELSE 2 END
        FROM tasks t JOIN goals g ON g.user_id=t.user_id
        JOIN stages s ON s.user_id=g.user_id AND s.goal_id=g.id
        WHERE t.user_id=:uid AND (t.topic_code='py.read' OR g.title='月报')
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO task_links (user_id,before_id,after_id)
        SELECT :uid,min(id),max(id) FROM tasks WHERE user_id=:uid
    """),
        params,
    )
    for result, topic, seconds in [
        ("completed", "py.rename", 600),
        ("partial", "py.read", 300),
        ("unfinished", "py.read", 0),
    ]:
        db.execute(
            text("""
            INSERT INTO study_records (user_id,task_id,occurred_at,local_day,duration_sec,
                origin_key,title,item_code,result,position,remaining_min,note)
            SELECT user_id,id,'2020-12-31T19:30+08','2020-12-31',:seconds,
                   :result,title,item_code,:result,'原页',CASE WHEN :result='partial' THEN 8 END,'原备注'
            FROM tasks WHERE user_id=:uid AND topic_code=:topic
        """),
            {**params, "result": result, "topic": topic, "seconds": seconds},
        )
    sid = db.execute(
        text("""
        INSERT INTO study_sessions (user_id,task_id,item_code,title,completion_rule,scope_kind,
            position,state,started_at,elapsed_sec,pauses)
        SELECT user_id,id,item_code,title,completion_rule,'task','第 2 行','paused',
            '2020-12-31T23:40+08',900,
            '[{"start":"2020-12-31T23:55:00+08:00","end": null}]'::jsonb
        FROM tasks WHERE user_id=:uid AND topic_code='py.read' RETURNING id
    """),
        params,
    ).scalar_one()
    db.execute(
        text("""
        INSERT INTO library_positions(user_id,item_code,position) VALUES
          (:uid,'read-excel','旧版读表书签'),(:uid,'dict','旧字典书签')
    """),
        params,
    )
    # After switching the reading material, only the explicit rename bookmark
    # names a current route node. No inferred position for the analysis goal.
    db.execute(
        text("""
        UPDATE tasks SET item_code='io' WHERE user_id=:uid AND topic_code='py.read'
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO library_positions(user_id,item_code,position)
        VALUES (:uid,'rename','第 8 行')
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO knowledge_status(user_id,topic_code,level,needs_review)
        VALUES (:uid,'py.rename','applied',true)
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO knowledge_evidence(user_id,topic_code,level,reason,evidence_refs)
        SELECT :uid,'py.rename','applied','个人旧判断',ARRAY[public_id]
        FROM study_records WHERE user_id=:uid AND result='completed'
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO working_drafts(user_id,kind,draft_key,content)
        VALUES (:uid,'note','old-note',jsonb_build_object('body','核对金额单位'::text))
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO edit_drafts(user_id,kind,draft_key,content)
        VALUES (:uid,'goal','old-goal',jsonb_build_object('title','下期计划'::text))
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO journals(user_id,kind,body,local_day)
        VALUES (:uid,'note','旧笔记','2020-12-31')
    """),
        params,
    )
    db.execute(
        text("""
        INSERT INTO outcomes(user_id,kind,title,description,origin,topic_ids,goal_id,local_day)
        SELECT user_id,'project','月报成果','旧版本','self',ARRAY['py.rename'],id,'2020-12-31'
        FROM goals WHERE user_id=:uid AND title='月报'
    """),
        params,
    )
    return learner, str(sid)


OLD_TABLES = (
    "goals",
    "stages",
    "tasks",
    "task_goals",
    "task_links",
    "study_records",
    "record_goals",
    "record_topics",
    "study_sessions",
    "knowledge_status",
    "knowledge_evidence",
    "working_drafts",
    "edit_drafts",
    "library_positions",
    "journals",
    "outcomes",
)


def old_snapshot(db: Connection) -> dict[str, str]:
    # Compare every original column including primary keys, dates and versions.
    # Assertion output carries only per-table digests.
    snapshot = {}
    for table in OLD_TABLES:
        rows = (
            db.exec_driver_sql(
                f"""SELECT (to_jsonb(x)-'route_node_id'-'route_goal_id'
                           -'history_material'-'checklist'-'script_location'-'draft_alias'-'draft_alias_version')::text
                     FROM {table} x ORDER BY 1"""
            )
            .scalars()
            .all()
        )
        snapshot[table] = fingerprint(list(rows))
    return snapshot


def after_upgrade(db: Connection, history: bool):
    # New columns are absent on 0020. They must stay NULL, never projected
    # from a newer course, on every upgraded historical record and outcome.
    assert not db.scalar(
        text("SELECT count(*) FROM study_records WHERE history_material IS NOT NULL")
    )
    assert not db.scalar(
        text("SELECT count(*) FROM study_sessions WHERE history_material IS NOT NULL")
    )
    assert not db.scalar(
        text(
            "SELECT count(*) FROM outcomes WHERE checklist IS NOT NULL OR script_location IS NOT NULL"
        )
    )
    assert not db.scalar(
        text(
            "SELECT count(*) FROM edit_drafts WHERE draft_alias IS NOT NULL OR draft_alias_version<>0"
        )
    )
    inventory = backup._inventory(db)
    assert inventory.counts["practice_positions"] == 0
    assert inventory.counts["s1_rollout"] == 0
    assert inventory.counts["browsing_events"] == 0
    assert inventory.counts["route_nodes"] == (3 if history else 0)
    assert inventory.counts["route_edges"] == (1 if history else 0)
    assert inventory.counts["goal_resumes"] == (1 if history else 0)
    if history:
        assert db.scalar(text("SELECT position FROM goal_resumes")) == "第 8 行"
    mappings = db.execute(
        text("""
        SELECT n.id,n.goal_id,n.task_id,r.id FROM route_nodes n
        LEFT JOIN goal_resumes r ON (r.user_id,r.goal_id,r.node_id)=(n.user_id,n.goal_id,n.id)
        ORDER BY n.id
    """)
    ).all()
    return inventory, mappings


@pytest.mark.parametrize("history", [False, True], ids=["empty", "0020-with-history"])
def test_twice_and_rollback(isolated_db, history):
    original: dict[str, str] = {}
    learner = None
    sid = None
    source = isolated_db()
    if history:
        with connection(source) as db:
            learner, sid = legacy(db)
            original = old_snapshot(db)
            assert (
                db.scalar(text("SELECT version_num FROM alembic_version")) == "0020_retry_receipts"
            )
    target = isolated_db(source)
    with connection(target) as db:
        if history:
            assert old_snapshot(db) == original
        else:
            assert db.scalar(text("SELECT to_regclass('public.users')")) is None
    first = bootstrap(target)
    with connection(target) as db:
        baseline = after_upgrade(db, history)
        if history:
            assert old_snapshot(db) == original
    assert bootstrap(target) == first
    with connection(target) as db:
        db.execute(text("SELECT map_legacy_routes(),map_saved_positions()"))
        assert after_upgrade(db, history) == baseline
        if not history:
            return
        assert learner and sid
        assert old_snapshot(db) == original
        configure(db, learner.id, write=False)

    path = f"/api/v2/study-sessions/{sid}/finish"
    body = {"version": 1, "intent": "record_only", "duration_mode": "measured"}
    key = str(uuid4())
    with TestClient(create_app(target), base_url=target.origin) as client:
        client.headers.update({"Origin": target.origin, "X-SkillPath-Client": "web"})
        login(client, learner)
        current = data(client.get(f"{SESSIONS}/{sid}"))
        assert (
            current["state"] == "paused"
            and current["elapsed_sec"] == 900
            and current["position"] == "第 2 行"
        )
        before = {r["id"]: r for r in data(client.get(RECORDS))["items"]}
        assert {r["result"] for r in before.values()} == {"completed", "partial", "unfinished"}
        error(post(client, path, body, key), 409, "FEATURE_DISABLED")
        with connection(target) as db:
            assert old_snapshot(db) == original
            configure(db, learner.id, write=True)
        item = data(post(client, path, body, key), 201)
        assert item["result"] is None and item["duration_sec"] == 900 and len(item["goal_ids"]) == 2
        assert item["session_id"] == sid
        with connection(target) as db:
            configure(db, learner.id, write=False)
        reply = post(client, path, body, key)
        assert data(reply, 201) == item and reply.headers["Idempotency-Replayed"] == "true"
        error(client.get(RECORDS), 409, "CLIENT_UPGRADE_REQUIRED")
        client.headers["X-SkillPath-Compatibility"] = "2"
        again = {r["id"]: r for r in data(client.get(RECORDS))["items"]}
        assert again == {**before, item["id"]: item}
        assert data(client.get(f"{SESSIONS}/{sid}"))["state"] == "settled"
    with connection(target) as db:
        before_refusal = backup._inventory(db)
        with (
            pytest.raises(
                DBAPIError, match="Learning data present|compatible reader|compatibility reads"
            ),
            db.begin_nested(),
        ):
            command.downgrade(migration(db), "0020_retry_receipts")
        assert backup._inventory(db) == before_refusal
        assert db.scalar(text("SELECT count(*) FROM study_records WHERE result IS NULL")) == 1
    # The reference snapshot remains an untouched independent 0020 database.
    with connection(source) as db:
        assert old_snapshot(db) == original
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0020_retry_receipts"


@contextmanager
def logged_in(settings: Settings, learner: Learner):
    with TestClient(create_app(settings), base_url=settings.origin) as client:
        client.headers.update(
            {
                "Origin": settings.origin,
                "X-SkillPath-Client": "web",
                "X-SkillPath-Compatibility": "2",
                "X-Browsing-Client": "2",
                "X-Browsing-Notice": "shown",
                "X-Browsing-Window": str(uuid4()),
            }
        )
        login(client, learner)
        yield client


@pytest.mark.parametrize("stop", [False, True], ids=["clear-visible", "clear-while-paused"])
def test_private_history_replay_on_older_copy(isolated_db, stop):
    source = isolated_db()
    with connection(source) as db:
        learner, _ = legacy(db)
    bootstrap(source)
    with connection(source) as db:
        configure(db, learner.id, write=True)
        goal, node = db.execute(
            text("""
            SELECT g.public_id,r.node_id FROM goal_resumes r
            JOIN goals g ON (g.user_id,g.id)=(r.user_id,r.goal_id)
            WHERE r.user_id=:uid
        """),
            {"uid": learner.id},
        ).one()
    resume = f"/api/v2/goals/{goal}/resume"
    step = f"/api/v2/goals/{goal}/route/nodes/{node}"
    listing = "/api/v2/me/learning-items"
    browsing = "/api/v2/browsing-events"
    preferences = "/api/v2/me/browsing-preferences"
    note_key = str(uuid4())
    note = {"text": "临时笔记"}
    revisit = "/api/v2/knowledge/topics/py.files/revisit"
    feedback = "/api/v2/materials/python/feedback"

    def vote(client, value):
        view = data(client.get(feedback))
        assert view["available"]
        body = {
            "version": view["version"],
            "resource_version": view["resource_version"],
            "helpful": value,
        }
        return data(client.put(feedback, json=body, headers={"Idempotency-Key": str(uuid4())}))

    with logged_in(source, learner) as client:
        assert vote(client, True)["helpful"] is True
        data(client.put(revisit, json={"marked": True}, headers={"Idempotency-Key": str(uuid4())}))
        removed = data(post(client, step + "/notes", note, note_key), 201)
        data(post(client, step + "/bookmarks", {"text": "清理这个收藏"}), 201)
        keep = data(post(client, step + "/notes", {"text": "保留的原笔记"}), 201)
        opening = data(client.get("/api/v2/materials/dict"))["opening"]
        event = data(
            post(client, browsing, dict(opening, opened_at=datetime.now(UTC).isoformat())), 201
        )
        assert data(client.get(resume))["node_id"] == str(node)
        assert data(client.get(browsing))["items"][0]["id"] == event["id"]

    # No later decisions are present in this independently restored copy.
    restored = isolated_db(source)
    with logged_in(source, learner) as client:
        assert vote(client, None)["helpful"] is None
        data(client.put(revisit, json={"marked": False}, headers={"Idempotency-Key": str(uuid4())}))
        entries = data(client.get(listing))["items"]
        assert len(entries) == 4
        for item in entries:
            if item["id"] == keep["id"]:
                continue
            path = f"{listing}/{item['id']}/decisions"
            data(
                post(
                    client,
                    path,
                    {"kind": item["kind"], "version": item["version"], "action": "trash"},
                )
            )
            data(
                post(
                    client,
                    path,
                    {
                        "kind": item["kind"],
                        "version": item["version"] + 1,
                        "action": "purge",
                        "confirm": True,
                        "current_password": learner.password,
                    },
                )
            )
        p = data(client.get(preferences))
        if stop:
            p = data(
                post(
                    client,
                    preferences,
                    {"preference_version": p["preference_version"], "enabled": False},
                )
            )
            assert p["retained_count"] == 1 and not data(client.get(browsing))["items"]
        cleared = data(
            post(
                client,
                browsing + "/clear",
                {
                    "scope": "all",
                    "preference_version": p["preference_version"],
                    "history_epoch": p["history_epoch"],
                },
            )
        )
        assert cleared["deleted_count"] == 1
    with connection(source) as db:
        events = decisions(db)
        kinds = [e.kind for e in events]
        assert kinds.count("revisit_mark") == 1
        assert kinds.count("material_vote") == 1
        assert kinds.count("node_item") == 2 and kinds.count("goal_resume") == 1
        assert kinds.count("browsing_event") == 1 and kinds.count("browsing_preference") == int(
            stop
        )
        assert all(e.object_id != "临时笔记" for e in events)
    with connection(restored) as db:
        counts = backup._inventory(db).counts
        assert (counts["node_notes"], counts["goal_resumes"], counts["browsing_events"]) == (
            3,
            1,
            1,
        )
        n = len(decisions(db))
        assert replay_events(db, events) == len(events) - n
        assert replay_events(db, events) == 0 and decisions(db) == events
        assert not db.scalar(text("SELECT count(*) FROM s1_topic_marks"))
        assert not db.scalar(text("SELECT count(*) FROM s1_material_feedback"))
        db.execute(text("SELECT map_saved_positions()"))
        counts = backup._inventory(db).counts
        assert (counts["node_notes"], counts["goal_resumes"], counts["browsing_events"]) == (
            1,
            0,
            0,
        )
        configure(db, learner.id, write=False)
    with logged_in(restored, learner) as client:
        assert data(client.get(resume))["node_id"] is None
        assert [item["id"] for item in data(client.get(listing))["items"]] == [keep["id"]]
        assert not data(client.get(listing, params={"trash": True}))["items"]
        assert not data(client.get(listing, params={"q": "临时笔记"}))["items"]
        error(client.get(f"{step}/notes/{removed['id']}"), 404, "NOT_FOUND")
        error(post(client, step + "/notes", note, note_key), 404, "NOT_FOUND")
        p = data(client.get(preferences))
        assert p["enabled"] is not stop and not p["can_capture"] and p["retained_count"] == 0
        assert (
            p["history_epoch"] > opening["history_epoch"]
            and not data(client.get(browsing))["items"]
        )
        exported = client.post(
            "/api/v1/me/exports",
            json={
                "categories": ["learning_items", "browsing"],
                "current_password": learner.password,
            },
        )
        assert exported.status_code == 200
        with ZipFile(io.BytesIO(exported.content)) as archive:
            assert json.loads(archive.read("browsing.json")) == []
            assert [row["id"] for row in json.loads(archive.read("learning_items.json"))] == [
                keep["id"]
            ]
