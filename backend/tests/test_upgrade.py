"""Upgrade, guarded rollback and re-upgrade against one disposable database, never the demo."""

import json
from contextlib import ExitStack

import pytest
from alembic import command
from alembic.config import Config
from d07_fixture import isolated_database
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.catalog import Catalog
from app.config import ROOT
from app.manage import bootstrap
from app.seed import DEMO, add_example_goals, insert_catalog, release_reviewed_sample

M5 = "0007_reviews"


def migration(db):
    cfg = Config(str(ROOT / "backend/alembic.ini"))
    cfg.attributes["connection"] = db
    return cfg


def facts(db):
    return db.execute(
        text("""
        SELECT g.public_id,g.title,g.criteria,t.title,t.state,t.estimated_min,
               r.origin_key,r.local_day,r.duration_sec
        FROM goals g JOIN task_goals l ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        JOIN tasks t ON (l.user_id,l.task_id)=(t.user_id,t.id)
        LEFT JOIN study_records r ON (t.user_id,t.id)=(r.user_id,r.task_id)
        ORDER BY g.id,l.ordinal
    """)
    ).all()


def test_rebootstrap_replaces_legacy_table_insert_with_current_column_grants():
    """A previous deployment granted INSERT on whole tables, including audit columns."""
    grants = text("""
        SELECT table_name, column_name FROM information_schema.column_privileges
        WHERE grantee='skillpath_app' AND table_schema='public' AND privilege_type='INSERT'
    """)
    with isolated_database() as isolated, ExitStack() as stack:
        admin = isolated.engine(admin=True)
        stack.callback(admin.dispose)
        with admin.begin() as db:
            fresh = set(db.execute(grants))
            assert ("journals", "title") in fresh and ("journals", "source") not in fresh
            assert ("material_reviews", "state") not in fresh
            db.execute(
                text("""
                GRANT INSERT ON difficulty_actions,journals,outcomes,working_drafts,
                    library_changes,library_positions,library_versions,material_reviews,
                    resources,resource_items TO skillpath_app
            """)
            )
            assert fresh < set(db.execute(grants))
        bootstrap(isolated)
        with admin.connect() as db:
            assert set(db.execute(grants)) == fresh


def test_retry_trigger_definitions_survive_logical_restore():
    """The recovery inventory compares trigger definitions before and after pg_restore."""
    query = text("""
        SELECT pg_get_triggerdef(oid) FROM pg_trigger
        WHERE tgname IN ('renew_goal_receipt', 'renew_draft_receipt') ORDER BY tgname
    """)
    with isolated_database() as isolated, ExitStack() as stack:
        admin = isolated.engine(admin=True)
        stack.callback(admin.dispose)
        with admin.begin() as db:
            originals = db.scalars(query).all()
            assert len(originals) == 2
            for definition in originals:
                db.exec_driver_sql(
                    definition.replace("CREATE TRIGGER", "CREATE OR REPLACE TRIGGER", 1)
                )
            assert db.scalars(query).all() == originals


def test_m5_upgrade_preserves_shared_facts_and_rejects_lossy_downgrade():
    sample = json.loads(DEMO.read_text(encoding="utf8"))
    with isolated_database(install=False) as isolated, ExitStack() as stack:
        admin = isolated.engine(admin=True)
        stack.callback(admin.dispose)
        db = stack.enter_context(admin.connect())
        with db.begin():
            command.upgrade(migration(db), M5)
            insert_catalog(db, Catalog.load())
            release_reviewed_sample(db, Catalog.load())
            uid = db.scalar(
                text("""
                INSERT INTO users(username,password_hash)
                VALUES('migration-demo','disabled') RETURNING id
            """)
            )
            # A populated M5 sample clock prevents the current week seeder from creating a new plan.
            db.execute(
                text("INSERT INTO planning_state(user_id,sample_day) VALUES(:uid,'2026-12-22')"),
                {"uid": uid},
            )
            add_example_goals(db, uid, sample)
            db.execute(
                text("UPDATE goals SET importance=2 WHERE title=:title"),
                {"title": sample["goals"]["B"]["title"]},
            )
            db.execute(text("UPDATE resources SET status='withdrawn'"))
            snapshot = facts(db)
            assert snapshot
        bootstrap(isolated)
        with db.begin():
            head = db.scalar(text("SELECT version_num FROM alembic_version"))
            assert head != M5
            assert facts(db) == snapshot
            assert db.execute(text("SELECT priority FROM goals ORDER BY id")).scalars().all() == [
                3,
                5,
            ]
            assert dict(
                db.execute(text("SELECT status, count(*) FROM resources GROUP BY status"))
                .tuples()
                .all()
            ) == {"withdrawn": 4, "preview": 5}
            assert db.scalar(text("SELECT count(*) FROM record_goals")) == sum(
                row.origin_key is not None for row in snapshot
            )
        # Test the guard in a rollback-only transaction. No irreversible data is removed.
        with pytest.raises(DBAPIError, match="M6 data would be lost"), db.begin():
            db.execute(text("UPDATE goals SET priority=4"))
            command.downgrade(migration(db), M5)
        with db.begin():
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == head
            assert facts(db) == snapshot
            command.downgrade(migration(db), M5)
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == M5
            assert db.execute(text("SELECT importance FROM goals ORDER BY id")).scalars().all() == [
                1,
                2,
            ]
            assert facts(db) == snapshot
        bootstrap(isolated)
        engine = isolated.engine()
        try:
            with engine.connect() as runtime:
                assert facts(runtime) == snapshot
                assert runtime.scalar(text("SELECT current_user")) == "skillpath_app"
                assert dict(
                    runtime.execute(text("SELECT status, count(*) FROM resources GROUP BY status"))
                    .tuples()
                    .all()
                ) == {"withdrawn": 4, "preview": 5}
        finally:
            engine.dispose()
