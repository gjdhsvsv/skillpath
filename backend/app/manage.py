"""Local database preparation. The API never connects as postgres."""

import argparse
from collections.abc import Sequence
from uuid import UUID

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from app.catalog import Catalog
from app.config import ROOT, Settings
from app.exercises import build_exercises
from app.seed import insert_catalog, insert_demo, release_reviewed_sample


def grant_runtime(db: Connection, settings: Settings) -> None:
    # The bind parameter stays out of the DDL text. Never rotate an existing role at startup.
    db.execute(
        text("SELECT set_config('skillpath.runtime_password', :password, true)"),
        {"password": settings.secret("db_password")},
    )
    db.execute(
        text("""
        DO $grant$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skillpath_app') THEN
                EXECUTE format('CREATE ROLE skillpath_app LOGIN PASSWORD %L',
                               current_setting('skillpath.runtime_password'));
            END IF;
        END $grant$;
        GRANT USAGE ON SCHEMA public TO skillpath_app;
        -- New column grants alone cannot narrow an older table-wide INSERT grant.
        -- Restore the current allowlists in library.grant and journals.grant below.
        REVOKE INSERT ON difficulty_actions,journals,outcomes,working_drafts,
            library_changes,library_positions,library_versions,material_reviews,
            resources,resource_items FROM skillpath_app;
        GRANT SELECT ON users, goals, tasks, task_goals, task_links, study_records,
                        topics, topic_edges, resources, resource_items, item_topics,
                        goal_templates TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (revoked_at) ON login_sessions TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON edit_drafts TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (version,draft_id,saved_at,kind,body,linked,record_id)
            ON practice_drafts TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (stamp,chosen_at,explicit_code,work_id,draft_id)
            ON practice_positions TO skillpath_app;
        GRANT SELECT, INSERT ON request_keys, stages TO skillpath_app;
        GRANT INSERT ON goals, tasks, task_goals, task_links TO skillpath_app;
        GRANT UPDATE (state, version, route_options, input_revision) ON goals TO skillpath_app;
        GRANT SELECT, UPDATE (revision) ON planning_state TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (slots) ON time_rules TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (status, confirmed_at) ON weekly_plans TO skillpath_app;
        GRANT SELECT, INSERT ON plan_entries TO skillpath_app;
        GRANT UPDATE (state, completed_at) ON tasks TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (position, position_edited, segment_login_id, state, version, segment_started_at,
                                     elapsed_sec, pauses, ended_at) ON study_sessions TO skillpath_app;
        GRANT INSERT, UPDATE (duration_sec,duration_mode,remaining_min,position,version)
            ON study_records TO skillpath_app;
        GRANT SELECT, INSERT, UPDATE (record_id,state,resolution,version,source_version,updated_at,
                                     suggestion,chosen_action)
            ON difficulties TO skillpath_app;
        GRANT SELECT,INSERT,UPDATE (status,version,decision,error_code,started_at,finished_at)
            ON review_jobs TO skillpath_app;
        GRANT UPDATE (allow_difficulty_review,review_target,goal_rev,review_rev) ON users TO skillpath_app;
        GRANT UPDATE (ai_enabled,allow_goal_parse,auth_rev,goal_target) ON users TO skillpath_app;
        GRANT SELECT,INSERT,UPDATE (state,started_at,finished_at,error_code,input_tokens,output_tokens,
                                    auth_rev,reserved_tokens,created_at,base_url,model,template_version,
                                    response_model,reasoning_tokens,reasoning_present)
            ON ai_calls TO skillpath_app;
    """)
    )

    from app import (
        accounts,
        activity_v2,
        browsing,
        config,
        discovery,
        goal_management,
        journals,
        knowledge,
        knowledge_admin,
        learning_history,
        library,
        material_feedback,
        plans,
        privacy,
        reuse,
        route_v2,
        s1,
        services,
    )

    for module in (
        accounts,
        activity_v2,
        browsing,
        config,
        discovery,
        goal_management,
        knowledge_admin,
        learning_history,
        plans,
        library,
        material_feedback,
        journals,
        services,
        privacy,
        reuse,
        route_v2,
        s1,
    ):
        module.grant(db)
    knowledge.s1_grant(db)


def bootstrap(settings: Settings, sample: str | None = None) -> dict[str, int]:
    if sample is not None and (settings.environment != "demo" or sample != "prototype"):
        raise ValueError("--sample prototype 只用于独立 demo 环境。")
    catalog = Catalog.load()
    additions = catalog.additions()
    admin = settings.engine(admin=True)
    try:
        with admin.begin() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(71810401)"))
            if db.scalar(text("SELECT current_database()")) != settings.database:
                raise ValueError("数据库与当前配置不符。")
            config = Config(str(ROOT / "backend/alembic.ini"))
            config.attributes["connection"] = db
            command.upgrade(config, "head")
            grant_runtime(db, settings)
            insert_catalog(db, catalog)
            if settings.environment == "test" or sample == "prototype":
                release_reviewed_sample(db, catalog)
            # A separate receipt preserves the reviewed monthly catalog and local edits.
            insert_catalog(db, additions, package="python-v1")
            if sample:
                insert_demo(db, settings)
            counts = {
                name: db.execute(text(f"SELECT count(*) FROM {name}")).scalar_one()
                for name in (
                    "users",
                    "goals",
                    "tasks",
                    "study_records",
                    "topics",
                    "resources",
                    "resource_items",
                    "goal_templates",
                )
            }
    finally:
        admin.dispose()

    runtime = settings.engine()
    try:
        with runtime.connect() as db:
            db.execute(text("SELECT id FROM users LIMIT 1"))
    finally:
        runtime.dispose()
    return counts


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("bootstrap")
    init.add_argument("--sample", choices=["prototype"])
    commands.add_parser("check-seed")
    commands.add_parser("exercises")
    pilot = commands.add_parser("pilot", help="在独立演示或测试库核对或切换一名合成学习者")
    pilot.add_argument("operation", choices=("status", "enroll", "pause", "resume"))
    pilot.add_argument("username", help="准确匹配一个现有学习者用户名")
    pilot.add_argument("--confirm", type=UUID, help="变更时需核对 status 给出的账号公开编号")
    args = parser.parse_args(argv)
    if args.action == "check-seed":
        pack = Catalog.load()
        print(pack.version, "· 资源包清单，发布状态以所在环境数据库为准")
        for item in [*pack.items, *pack.additions().items]:
            print(f"{item.title} ({item.minutes} min) {item.url}")
        return
    if args.action == "exercises":
        build_exercises()
        print("已生成四组练习输入。")
        return
    settings = Settings.load()
    if args.action == "pilot":
        from app.pilot import local_pilot

        print(local_pilot(settings, args.operation, args.username, args.confirm))
        return
    counts = bootstrap(settings, args.sample)
    if args.sample:
        build_exercises()
    print(settings.database, " ".join(f"{key}={value}" for key, value in counts.items()))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
    except SQLAlchemyError as error:
        raise SystemExit(
            f"数据库操作失败 ({type(error).__name__})，请检查容器、凭据与迁移。"
        ) from None
