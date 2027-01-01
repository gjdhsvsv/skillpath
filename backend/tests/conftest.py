import json
import secrets
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.config import Settings
from app.manage import bootstrap
from app.seed import DEMO, add_example_goals, create_learner


@dataclass(frozen=True)
class Learner:
    id: int
    username: str
    password: str

    def login(self) -> dict[str, str]:
        return {"username": self.username, "password": self.password}


@pytest.fixture(scope="session")
def settings() -> Settings:
    value = Settings.load()
    if value.environment != "test" or value.database != "skillpath_test":
        pytest.fail("数据库测试必须显式指定 .env.test。")
    return value


@pytest.fixture(scope="session")
def admin(settings: Settings) -> Iterator[Engine]:
    bootstrap(settings)
    engine = settings.engine(admin=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def learners(admin: Engine) -> Iterator[tuple[Learner, Learner]]:
    with admin.begin() as db:

        def new() -> Learner:
            name = "test_" + secrets.token_hex(8)
            password = secrets.token_urlsafe()
            return Learner(create_learner(db, name, password), name, password)

        empty, active = new(), new()
        add_example_goals(db, active.id, json.loads(DEMO.read_text(encoding="utf-8")))
    yield empty, active
    with admin.begin() as db:
        ids = {"a": empty.id, "b": active.id}
        for table in (
            "login_sessions",
            "study_records",
            "task_links",
            "task_goals",
            "tasks",
            "goals",
        ):
            db.execute(text(f"DELETE FROM {table} WHERE user_id IN (:a, :b)"), ids)
        db.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), ids)


@pytest.fixture
def temporary_learner(admin: Engine) -> Iterator[Learner]:
    name, password = "test_" + secrets.token_hex(8), secrets.token_urlsafe()
    with admin.begin() as db:
        uid = create_learner(db, name, password)
    try:
        yield Learner(uid, name, password)
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM account_events WHERE actor_id=:uid"), {"uid": uid})
            for table in (
                "login_sessions",
                "study_records",
                "task_links",
                "task_goals",
                "tasks",
                "goals",
            ):
                db.execute(text(f"DELETE FROM {table} WHERE user_id=:uid"), {"uid": uid})
            db.execute(text("DELETE FROM users WHERE id=:uid"), {"uid": uid})


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app(settings), base_url=settings.origin) as client:
        client.headers.update({"Origin": settings.origin, "X-SkillPath-Client": "web"})
        yield client
