"""One-shot inserts protected by the transaction and lock in manage.bootstrap."""

import hashlib
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from argon2 import PasswordHasher
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from app.catalog import Catalog, ContentPack
from app.config import ROOT, Settings

DEMO = ROOT / "data/demo/prototype.json"
# Only the local, human-reviewed python-monthly-1 pack (2026-12-27).
REVIEWED_PACK = "06481c44fa936d0fb38a96348051d11568c51b91226de7c555fe7d15b5081ab7"


def _digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(canonical).hexdigest()


def reviewed_payload(catalog: Catalog) -> dict[str, Any] | None:
    payload = catalog.model_dump(mode="json")
    return payload if _digest(payload) == REVIEWED_PACK else None


def first_import(db: Connection, name: str, version: str, payload: dict[str, Any]) -> bool:
    digest = _digest(payload)
    previous = db.execute(
        text("SELECT version, digest FROM seed_imports WHERE package = :name"), {"name": name}
    ).one_or_none()
    if previous:
        if previous.version != version or previous.digest != digest:
            raise ValueError(f"{name} 已导入且版本或内容不同，请先审核差异，无法自动覆盖。")
        return False
    db.execute(
        text(
            "INSERT INTO seed_imports (package, version, digest) VALUES (:name, :version, :digest)"
        ),
        {"name": name, "version": version, "digest": digest},
    )
    return True


def insert_catalog(
    db: Connection, catalog: ContentPack, *, package: Literal["python", "python-v1"] = "python"
) -> bool:
    if not first_import(db, package, catalog.version, catalog.model_dump(mode="json")):
        return False
    # Only fixed table names and validated, flat Pydantic field names enter the SQL.
    for table, entries in (
        ("topics", catalog.topics),
        ("topic_edges", catalog.dependencies),
        ("resources", catalog.resources),
        ("resource_items", catalog.items),
        ("item_topics", catalog.mappings),
    ):
        if not entries:
            continue
        rows = [entry.model_dump() for entry in entries]
        names = ", ".join(rows[0])
        values = ", ".join(f":{key}" for key in rows[0])
        db.execute(text(f"INSERT INTO {table} ({names}) VALUES ({values})"), rows)
    for goal in catalog.goals:
        row = goal.model_dump()
        row["stages"] = Jsonb(row["stages"])
        db.execute(
            text("""
            INSERT INTO goal_templates (code, title, criteria, stages)
            VALUES (:code, :title, :criteria, :stages)
        """),
            row,
        )
    return True


def release_reviewed_sample(db: Connection, catalog: Catalog) -> None:
    """Release once in demo (or its isolated test copy), never revive withdrawn entries."""
    payload = reviewed_payload(catalog)
    if payload is None or not first_import(db, "local-review", catalog.version, payload):
        return
    # A matching import receipt alone cannot prove that the database rows are unchanged.
    scope = {"codes": [r.code for r in catalog.resources]}
    for table, entries, condition in (
        ("resources", catalog.resources, "code=ANY(:codes)"),
        ("resource_items", catalog.items, "resource_code=ANY(:codes)"),
        (
            "item_topics",
            catalog.mappings,
            "item_code IN (SELECT code FROM resource_items WHERE resource_code=ANY(:codes))",
        ),
    ):
        fields = list(entries[0].model_dump())
        expected = {tuple(entry.model_dump().values()) for entry in entries}
        actual = set(
            db.execute(
                text(f"SELECT {', '.join(fields)} FROM {table} WHERE {condition} FOR UPDATE"),
                scope,
            ).tuples()
        )
        if actual != expected:
            raise ValueError("已导入的本机材料与复核清单不符，未发布。")
    db.execute(
        text("UPDATE resources SET status='published' WHERE status='preview' AND code=ANY(:codes)"),
        {"codes": [r.code for r in catalog.resources]},
    )


def create_learner(db: Connection, username: str, password: str) -> int:
    uid = db.execute(
        text("""
        INSERT INTO users (username, password_hash) VALUES (:name, :password) RETURNING id
    """),
        {"name": username, "password": PasswordHasher().hash(password)},
    ).scalar_one()
    db.execute(text("INSERT INTO planning_state(user_id) VALUES(:uid)"), {"uid": uid})
    return uid


def add_example_goals(db: Connection, uid: int, sample: dict[str, Any]) -> None:
    goal_ids = {
        code: db.execute(
            text("""
            INSERT INTO goals (user_id, title, criteria)
            VALUES (:uid, :title, :criteria) RETURNING id
        """),
            {"uid": uid, **goal},
        ).scalar_one()
        for code, goal in sample["goals"].items()
    }
    task_ids: dict[str, int] = {}
    monday = datetime.fromisoformat(f"{sample['week_start']}T{sample['start_time']}").replace(
        tzinfo=ZoneInfo("Asia/Shanghai")
    )
    for ordinal, task in enumerate(sample["tasks"], 1):
        completed = task.get("completed", False)
        start = monday + timedelta(days=task["day"] - 1)
        duration = timedelta(minutes=task["minutes"])
        task_id = db.execute(
            text("""
            INSERT INTO tasks (user_id, title, estimated_min, state, completed_at)
            VALUES (:uid, :title, :minutes, :state, :ended) RETURNING id
        """),
            {
                "uid": uid,
                "title": task["title"],
                "minutes": task["minutes"],
                "state": "completed" if completed else "pending",
                "ended": start + duration if completed else None,
            },
        ).scalar_one()
        task_ids[task["code"]] = task_id
        for code in task["goals"]:
            db.execute(
                text("""
                INSERT INTO task_goals (user_id, task_id, goal_id, ordinal)
                VALUES (:uid, :task, :goal, :ordinal)
            """),
                {"uid": uid, "task": task_id, "goal": goal_ids[code], "ordinal": ordinal},
            )
        if "after" in task:
            db.execute(
                text("""
                INSERT INTO task_links (user_id, before_id, after_id) VALUES (:uid, :before, :after)
            """),
                {"uid": uid, "before": task_ids[task["after"]], "after": task_id},
            )
        if completed:
            db.execute(
                text("""
                INSERT INTO study_records
                    (user_id, task_id, occurred_at, local_day, duration_sec, origin_key, result)
                VALUES (:uid, :task, :start, :day, :duration, :origin, 'completed')
            """),
                {
                    "uid": uid,
                    "task": task_id,
                    "start": start,
                    "day": start.date(),
                    "duration": int(duration.total_seconds()),
                    "origin": "D04-" + task["code"],
                },
            )
    add_example_week(db, uid, sample)


def add_example_week(db: Connection, uid: int, sample: dict[str, Any]) -> None:
    """Install the fixed D04 clock and first plan once, including on M1/M2 upgrades."""
    monday = date.fromisoformat(sample["week_start"])
    start = time.fromisoformat(sample["start_time"])
    end = time.fromisoformat(sample["end_time"])
    minute = start.hour * 60 + start.minute
    slots = [
        {"weekday": day, "start_min": minute, "end_min": end.hour * 60 + end.minute}
        for day in sample["weekdays"]
    ]
    params = {"uid": uid, "monday": monday, "today": monday + timedelta(days=1)}
    if not db.scalar(
        text("""UPDATE planning_state SET sample_day=:today
                WHERE user_id=:uid AND sample_day IS NULL RETURNING user_id"""),
        params,
    ):
        return
    db.execute(
        text("""INSERT INTO time_rules(user_id,week_start,scope,slots)
                VALUES(:uid,:monday,'future',:slots)"""),
        {**params, "slots": Jsonb(slots)},
    )
    db.execute(
        text(
            "UPDATE goals SET priority=5 WHERE user_id=:uid AND title=:title AND template_code IS NULL"
        ),
        {**params, "title": sample["goals"]["A"]["title"]},
    )
    available = sum(s["end_min"] - s["start_min"] for s in slots)
    plan_id = db.scalar(
        text("""
        INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,strategy,
                                 available_min,cap_min,scheduled_min,confirmed_at)
        VALUES(:uid,:monday,1,1,'D04','current','initial',:total,:cap,:scheduled,now()) RETURNING id
        """),
        {
            **params,
            "total": available,
            "cap": available * 4 // 5,
            "scheduled": sum(t["minutes"] for t in sample["tasks"]),
        },
    )
    for task in sample["tasks"]:
        db.execute(
            text("""
            INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                                    minutes,completed,locked,change,reason)
            SELECT t.user_id,:plan,t.id,t.title,:goals,:day,:start,t.estimated_min,t.state='completed',
                   :locked,'added','演示周原计划'
              FROM tasks t WHERE t.user_id=:uid AND t.title=:title AND t.topic_code IS NULL
            RETURNING task_id
            """),
            {
                **params,
                "plan": plan_id,
                "title": task["title"],
                "start": minute,
                "day": monday + timedelta(days=task["day"] - 1),
                "locked": task.get("locked", False),
                "goals": [sample["goals"][code]["title"] for code in task["goals"]],
            },
        ).scalar_one()


def insert_demo(db: Connection, settings: Settings, path: Path = DEMO) -> bool:
    if settings.environment != "demo" or settings.database != "skillpath_demo_v01":
        raise ValueError("演示账号只能导入 V0.1 独立 demo 库。")
    sample = json.loads(path.read_text(encoding="utf-8"))
    if not first_import(db, "demo", sample["version"], sample):
        uid = db.scalar(text("SELECT id FROM users WHERE username='planner'"))
        if uid:
            add_example_week(db, uid, sample)
        return False
    create_learner(db, "learner", settings.secret("learner"))
    uid = create_learner(db, "planner", settings.secret("planner"))
    add_example_goals(db, uid, sample)
    return True
