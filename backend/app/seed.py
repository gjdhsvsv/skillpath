"""One-shot inserts protected by the transaction and lock in manage.bootstrap."""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from argon2 import PasswordHasher
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from app.catalog import Catalog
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


def insert_catalog(db: Connection, catalog: Catalog) -> bool:
    if not first_import(db, "python", catalog.version, catalog.model_dump(mode="json")):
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
    for table, entries in (
        ("resources", catalog.resources),
        ("resource_items", catalog.items),
        ("item_topics", catalog.mappings),
    ):
        fields = list(entries[0].model_dump())
        expected = {tuple(entry.model_dump().values()) for entry in entries}
        actual = set(
            db.execute(text(f"SELECT {', '.join(fields)} FROM {table} FOR UPDATE")).tuples()
        )
        if actual != expected:
            raise ValueError("已导入的本机材料与复核清单不符，未发布。")
    db.execute(
        text("UPDATE resources SET status='published' WHERE status='preview' AND code=ANY(:codes)"),
        {"codes": [r.code for r in catalog.resources]},
    )


def create_learner(db: Connection, username: str, password: str) -> int:
    return db.execute(
        text("""
        INSERT INTO users (username, password_hash) VALUES (:name, :password) RETURNING id
    """),
        {"name": username, "password": PasswordHasher().hash(password)},
    ).scalar_one()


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
                    (user_id, task_id, occurred_at, local_day, duration_sec, origin_key)
                VALUES (:uid, :task, :start, :day, :duration, :origin)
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


def insert_demo(db: Connection, settings: Settings, path: Path = DEMO) -> bool:
    if settings.environment != "demo" or settings.database != "skillpath_demo_v01":
        raise ValueError("演示账号只能导入 V0.1 独立 demo 库。")
    sample = json.loads(path.read_text(encoding="utf-8"))
    if not first_import(db, "demo", sample["version"], sample):
        return False
    create_learner(db, "learner", settings.secret("learner"))
    uid = create_learner(db, "planner", settings.secret("planner"))
    add_example_goals(db, uid, sample)
    return True
