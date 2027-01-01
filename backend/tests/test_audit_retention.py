"""SEC-05. Global owner operations run only in disposable, separately named databases."""

import secrets
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pytest
from recovery_run import API, User, api, login
from sqlalchemy import Connection, text

from app import backup
from app import privacy_maintenance as maintenance
from app.config import Settings
from app.manage import bootstrap
from app.privacy_cleanup import decisions
from app.seed import create_learner


@dataclass(repr=False)
class Sample:
    settings: Settings
    user: User
    root: Path

    def owner(self, action: str, *args: str) -> None:
        # Use the real CLI transactions and signing code with a disposable manifest directory.
        local = replace(self.settings, directory=self.root)
        with (
            patch.object(Settings, "load", return_value=local),
            patch.object(Settings, "engine", return_value=self.settings.engine(admin=True)),
        ):
            maintenance.main([action, "--database", local.database, *args])


@pytest.fixture
def sample(settings: Settings) -> Iterator[Sample]:
    assert (settings.environment, settings.port, settings.database) == (
        "test",
        55434,
        "skillpath_test",
    )
    # Reuse only the connection configuration. Never open an engine for the shared test DB.
    with (
        backup.fresh(replace(settings, database="postgres")) as target,
        TemporaryDirectory(prefix="skillpath-audit-") as tmp,
    ):
        with backup.admin(target.settings) as db:
            backup._empty(db, target)
        target.allow_test_client()
        bootstrap(target.settings)
        with backup.admin(target.settings) as db:
            target.verify(db)
            name, password = "audit_" + uuid4().hex, secrets.token_urlsafe()
            uid = create_learner(db, name, password)
            subject = db.execute(
                text("UPDATE users SET role='admin' WHERE id=:uid RETURNING public_id"),
                {"uid": uid},
            ).scalar_one()
        yield Sample(target.settings, User(uid, subject, name, password), Path(tmp))


def audits(db: Connection, user: User) -> None:
    db.execute(
        text("""
        WITH plan AS (
            INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                                     strategy,available_min,cap_min,scheduled_min,confirmed_at)
            VALUES(:uid,DATE '2024-01-01',1,1,'sample','history','initial',60,48,0,now()-interval '4320 hours')
            RETURNING id
        )
        INSERT INTO account_events(actor_id,plan_id,action,trace_id,created_at)
        SELECT :uid,plan.id,'plan_confirm',gen_random_uuid(),now()-age*interval '1 hour'
          FROM plan CROSS JOIN unnest(ARRAY[4322,4320,4319]) ages(age)
    """),
        {"uid": user.uid},
    )
    db.execute(
        text("""
        INSERT INTO service_events(actor_id,action,detail,created_at)
        SELECT :uid,'settings','{}',now()-age*interval '1 hour'
          FROM unnest(ARRAY[4321,4320,4319]) ages(age)
    """),
        {"uid": user.uid},
    )
    db.execute(
        text("""
        INSERT INTO privacy_events(subject,action,effective_at)
        VALUES(:subject,'revoke',now()-interval '5000 hours')
    """),
        {"subject": user.subject},
    )
    db.execute(
        text("""
        INSERT INTO request_keys(user_id,operation,request_id,input_tag,result_ref,created_at)
        VALUES(:uid,'POST /api/v1/plans/previews',gen_random_uuid(),'tag','ref',now()-interval '5000 hours')
    """),
        {"uid": user.uid},
    )


def counts(db: Connection) -> tuple[int, int]:
    row = db.execute(
        text("SELECT (SELECT count(*) FROM account_events), (SELECT count(*) FROM service_events)")
    ).one()
    return row[0], row[1]


def test_owner_cleanup_bounded_and_expired_audits_hidden_before_deletion(sample: Sample, capsys):
    with backup.admin(sample.settings) as db:
        audits(db, sample.user)
        expected = decisions(db)
    with api(sample.settings) as client:
        login(client, sample.user)
        visible = client.get(API + "/admin/ai-audit").json()["data"]
        assert len(visible) == 1
    sample.owner("snapshot")
    with backup.admin(sample.settings) as db:
        assert counts(db) == (3, 3)
    capsys.readouterr()
    sample.owner("cleanup", "--confirm", "--limit", "2")
    assert (
        capsys.readouterr().out.strip()
        == "清单已保存。本批清理账号 0 个，回收项 0 个，账号审计 1 条，服务审计 1 条。"
    )
    with backup.admin(sample.settings) as db:
        assert counts(db) == (2, 2)
    sample.owner("replay", "--confirm", "--isolated", "--limit", "1")
    with backup.admin(sample.settings) as db:
        assert sum(counts(db)) == 3
        assert decisions(db) == expected
        assert db.scalar(text("SELECT count(*) FROM request_keys")) == 1
        assert db.scalar(text("SELECT count(*) FROM login_sessions")) == 0
        assert sum(maintenance.cleanup_audits(db)) == 1
        assert maintenance.cleanup_audits(db) == (0, 0)
        assert counts(db) == (1, 1)
        assert str(db.scalar(text("SELECT id FROM service_events"))) == visible[0]["id"]
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM weekly_plans p JOIN account_events e ON e.plan_id=p.id
            WHERE p.status='history' AND p.version_no=1 AND e.actor_id=p.user_id
        """)
            )
            == 1
        )


def test_audit_owner_guard_and_locked_batch(sample: Sample):
    runtime = sample.settings.engine()
    try:
        with runtime.begin() as db, pytest.raises(PermissionError):
            maintenance.cleanup_audits(db)
    finally:
        runtime.dispose()
    with backup.admin(sample.settings) as db:
        audits(db, sample.user)
        for limit in (0, 101):
            with pytest.raises(ValueError):
                maintenance.cleanup_audits(db, limit)
    with backup.admin(sample.settings) as locker:
        locker.execute(text("SELECT id FROM account_events ORDER BY created_at LIMIT 1 FOR UPDATE"))
        with backup.admin(sample.settings) as db:
            db.execute(text("SET LOCAL lock_timeout='1s'"))
            assert maintenance.cleanup_audits(db, 1) == (0, 1)
    with backup.admin(sample.settings) as db:
        assert maintenance.cleanup_audits(db) == (2, 1)


def test_isolated_restore_prunes_only_expired_audits(sample: Sample):
    with backup.admin(sample.settings) as db:
        audits(db, sample.user)
        manifest = maintenance.Manifest(
            database=sample.settings.database,
            installation=backup._installation(db),
            events=decisions(db),
        )
        assert backup._replay(db, manifest) == 0
        assert counts(db) == (1, 1)
        assert decisions(db) == manifest.events
        assert db.scalar(text("SELECT count(*) FROM request_keys")) == 1


def test_private_activity_cutoff_keeps_billing_and_reconciliation(sample: Sample):
    uid = sample.user.uid
    recent_job, old_job, recent_call, pending, incomplete = (uuid4() for _ in range(5))
    with backup.admin(sample.settings) as db:
        peer = create_learner(db, "peer_" + uuid4().hex, secrets.token_urlsafe())
        args = {
            "uid": uid,
            "peer": peer,
            "recent": recent_job,
            "old": old_job,
            "call": recent_call,
            "pending": pending,
            "incomplete": incomplete,
        }
        db.execute(
            text("""
            INSERT INTO service_drafts(id,user_id,purpose,source_tag,context_tag,target,auth_rev,status,created_at)
            VALUES (:recent,:uid,'journal_extract','a','x','synthetic',1,'failed',now()-interval '2159 hours'),
                   (gen_random_uuid(),:uid,'journal_extract','b','x','synthetic',1,'failed',now()-interval '2160 hours'),
                   (:old,:uid,'journal_extract','c','x','synthetic',1,'needs_review',now()-interval '5000 hours')
        """),
            args,
        )
        db.execute(
            text("""
            WITH task AS (
                INSERT INTO tasks(user_id,title,state,estimated_min)
                VALUES(:uid,'合成练习','pending',10) RETURNING id
            ), session AS (
                INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,started_at,ended_at)
                SELECT :uid,id,'练习','完成','task','settled',now(),now() FROM task RETURNING id,task_id
            ), problem AS (
                INSERT INTO difficulties(user_id,task_id,session_id,category,description)
                SELECT :uid,task_id,id,'knowledge','合成' FROM session RETURNING id
            )
            INSERT INTO review_jobs(user_id,source_id,source_version,auth_rev,target,status,created_at)
            SELECT :uid,id,1,1,'synthetic','failed',now()-interval '2160 hours' FROM problem
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO ai_calls(id,user_id,purpose,source_id,source_version,auth_rev,reserved_tokens,
                                 model,template_version,state,created_at)
            VALUES (:call,:uid,'goal_parse',gen_random_uuid(),1,1,10,'local','v1','cancelled',now()),
                   (gen_random_uuid(),:peer,'goal_parse',gen_random_uuid(),1,1,10,'local','v1','cancelled',now()),
                   (:incomplete,:uid,'goal_parse',gen_random_uuid(),1,1,11,'local','v1','invalid',now()-interval '2160 hours'),
                   (:pending,:uid,'journal_extract',:old,1,1,25,'local','v1','uncertain',now()-interval '5000 hours')
        """),
            args,
        )
        month = db.scalar(
            text(
                "SELECT to_char((now()-interval '5000 hours') AT TIME ZONE 'Asia/Shanghai','YYYY-MM')"
            )
        )
    sample.owner("cleanup", "--confirm")
    with api(sample.settings) as client:
        login(client, sample.user)
        activity = API + "/me/ai-activity"
        first = client.get(activity, params={"limit": 1}).json()["data"]
        assert first["next_cursor"] == str(recent_call)
        last = client.get(activity, params={"cursor": first["next_cursor"]}).json()["data"]
        assert [i["id"] for i in last["items"]] == [str(recent_job)] and last["next_cursor"] is None
        assert client.get(activity, params={"cursor": str(old_job)}).json()["data"]["items"] == []
        filters = {"account_id": str(sample.user.subject), "month": month}
        report = client.get(API + "/admin/usage", params=filters).json()["data"]
        assert {i["id"] for i in report["pending"]} == {str(pending), str(incomplete)}
        assert report["usage"]["reserved_tokens"] == 25 and report["global_active"] == 1
        headers = {"Idempotency-Key": str(uuid4())}
        path = f"{API}/admin/ai-calls/{pending}/settlements"
        body = {
            "confirmed_ended": True,
            "current_password": sample.user.password,
            "input_tokens": 9,
            "output_tokens": 3,
        }
        assert client.post(path, headers=headers, json=body).status_code == 200
        assert (
            client.post(path, headers=headers, json=body).headers["idempotency-replayed"] == "true"
        )
        settled = client.get(API + "/admin/usage", params=filters).json()["data"]
        assert settled["usage"]["accounted_tokens"] == 12 and settled["global_active"] == 0
        assert {i["id"] for i in client.get(activity).json()["data"]["items"]} == {
            str(recent_call),
            str(recent_job),
        }
    with backup.admin(sample.settings) as db:
        assert db.scalar(text("SELECT count(*) FROM ai_calls")) == 4
        assert db.scalar(text("SELECT count(*) FROM service_drafts")) == 3
        assert db.scalar(text("SELECT count(*) FROM review_jobs")) == 1
        assert db.scalar(text("SELECT count(*) FROM tasks")) == 1


@pytest.mark.parametrize("via_backup", [False, True])
def test_committed_backfill_survives_interruption_after_publish(sample: Sample, via_backup: bool):
    with backup.admin(sample.settings) as db:
        installation = backup._installation(db)
        sid = db.scalar(
            text("""
            INSERT INTO profile_suggestions(user_id,preference_key,source,proposed_value,basis,scope,state,version)
            VALUES(:uid,'session_min','model','20','{}','合成','rejected',3) RETURNING id
        """),
            {"uid": sample.user.uid},
        )
        assert not decisions(db)

    store = backup.Store(sample.root / "copies", sample.root / "protected")

    def publish() -> None:
        if via_backup:
            backup.refresh(sample.settings, store, installation)
        else:
            sample.owner("snapshot")

    save = maintenance._save
    published: list[Path] = []

    def interrupt(path: Path, data: bytes) -> None:
        save(path, data)
        published.append(path)
        raise OSError("interrupted after replace")

    with (
        patch.object(maintenance, "_save", side_effect=interrupt),
        pytest.raises(OSError, match="interrupted"),
    ):
        publish()
    (path,) = published
    first = path.read_bytes()
    with backup.admin(sample.settings) as db:
        (event,) = decisions(db)
        assert (event.subject, event.kind, event.object_id) == (
            sample.user.subject,
            "suggestion_rejection",
            str(sid),
        )
    publish()
    assert path.read_bytes() == first
    with backup.admin(sample.settings) as db:
        assert decisions(db) == [event]
    # A mismatched source UUID still cannot overwrite a signed decision.
    different = event.model_copy(update={"event_id": uuid4()})
    with (
        patch.object(maintenance, "decisions", return_value=[different]),
        pytest.raises(ValueError, match="禁止覆盖"),
    ):
        publish()
    assert path.read_bytes() == first
