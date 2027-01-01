"""REC-04 and SEC-06. Run from backend with python -B -m tests.recovery_run."""

import json
import logging
import secrets
import tempfile
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from app import backup as ops
from app.accounts import replace_password
from app.backup import Refused, admin, check
from app.config import ROOT, Settings
from app.manage import grant_runtime
from app.privacy_cleanup import cleanup_subject
from app.seed import add_example_goals, create_learner

API = "/api/v1"
MONDAY = "2026-12-21"
DAY = "2026-12-22"


@dataclass(repr=False)
class User:
    uid: int
    subject: UUID
    username: str
    password: str


@dataclass(repr=False)
class Mark:
    number: int
    key: UUID
    record: str
    confirmed: datetime


@contextmanager
def api(settings: Settings) -> Iterator[TestClient]:
    ops.name(settings.database)
    # The module-level ASGI app also has to point exclusively to the synthetic DB.
    # No HTTP port, server, scheduler or worker is started.
    with patch.object(Settings, "load", return_value=settings):
        from app.main import create_app

        app = create_app(settings)
    check(
        app.state.engine.url.database == settings.database
        and not app.state.goal_parser
        and not app.state.review_enabled,
        "客户端未隔离。",
    )
    with TestClient(app, base_url=settings.origin) as client:
        client.headers.update({"Origin": settings.origin, "X-SkillPath-Client": "web"})
        yield client


def login(client: TestClient, user: User, *, rejected: bool = False) -> None:
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    res = client.post(
        API + "/auth/session", json={"username": user.username, "password": user.password}
    )
    if rejected:
        check(res.status_code == 401, "失效凭据被接受。")
        return
    check(res.status_code == 200, "合成登录未通过。")
    info = res.json()["data"]
    check(info["account"]["id"] == str(user.subject), "登录主体不符。")
    client.headers["X-CSRF-Token"] = info["csrf_token"]


def mark(client: TestClient, number: int, previous: Mark | None = None) -> Mark:
    key = previous.key if previous else uuid4()
    res = client.post(
        API + "/records",
        headers={"Idempotency-Key": str(key)},
        json={
            "title": "合成连续提交",
            "local_day": DAY,
            "duration_sec": number,
            "origin_key": f"rec04-{number}",
        },
    )
    confirmed = datetime.now(UTC)
    check(res.status_code == 201, "合成提交没有得到确认。")
    record = res.json()["data"]["id"]
    if previous:
        check(
            res.headers.get("Idempotency-Replayed") == "true" and record == previous.record,
            "幂等键未命中原记录。",
        )
    return Mark(number, key, record, confirmed)


def seed(target: ops.Fresh, legacy: bool) -> tuple[UUID, list[User]]:
    users = []
    with admin(target.settings) as db:
        ops._empty(db, target)
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.attributes["connection"] = db
        command.upgrade(cfg, "head")
        grant_runtime(db, target.settings)
        installation = ops._installation(db)
        for _ in range(3 if legacy else 1):
            username = "rec_" + uuid4().hex
            password = secrets.token_urlsafe()
            uid = create_learner(db, username, password)
            subject = db.execute(
                text("SELECT public_id FROM users WHERE id=:uid"), {"uid": uid}
            ).scalar_one()
            users.append(User(uid, subject, username, password))
        add_example_goals(
            db,
            users[0].uid,
            {
                "week_start": MONDAY,
                "weekdays": [2],
                "start_time": "18:30",
                "end_time": "19:30",
                "goals": {"A": {"title": "合成目标", "criteria": "完成一次练习"}},
                "tasks": [
                    {
                        "code": "practice",
                        "goals": ["A"],
                        "day": 2,
                        "minutes": 20,
                        "title": "合成练习",
                    }
                ],
            },
        )
        args = {"uid": users[0].uid, "reserved": uuid4(), "sent": uuid4()}
        db.execute(
            text("""
            INSERT INTO service_drafts(id,user_id,purpose,source_tag,source_text,context_tag,
                                       target,auth_rev,status,started_at)
            VALUES (:reserved,:uid,'journal_extract','a','合成待发送','demo','synthetic',1,'running',now()),
                   (:sent,:uid,'journal_extract','b','合成在途','demo','synthetic',1,'running',now()),
                   (gen_random_uuid(),:uid,'journal_extract','c','合成排队','demo','synthetic',1,'queued',NULL)
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO ai_calls(user_id,source_id,source_version,auth_rev,reserved_tokens,model,
                               template_version,state,started_at,purpose)
            VALUES (:uid,:reserved,1,1,15,'synthetic','v1','reserved',NULL,'journal_extract'),
                   (:uid,:sent,1,1,16,'synthetic','v1','running',now(),'journal_extract')
        """),
            args,
        )
        if legacy:
            args["reset"] = users[2].uid
            db.execute(
                text("""
                UPDATE users SET ai_enabled=true,allow_goal_parse=true,allow_group_stats=true,
                                 group_rev=group_rev+1 WHERE id=:uid
            """),
                args,
            )
            db.execute(
                text("""
                INSERT INTO service_permissions(user_id,purpose,target,revision)
                VALUES(:uid,'journal_extract','synthetic',1)
            """),
                args,
            )
            db.execute(
                text("""
                INSERT INTO journals(user_id,kind,body,local_day)
                VALUES(:uid,'note','合成待清理笔记',current_date)
            """),
                args,
            )
            db.execute(
                text("""
                INSERT INTO learner_profiles(user_id,manual)
                VALUES(:uid,'{}'),(:reset,'{"free_only": true}')
            """),
                args,
            )
            db.execute(
                text("""
                INSERT INTO profile_suggestions(user_id,preference_key,source,proposed_value,basis,scope,state,version)
                VALUES(:uid,'session_min','model','25','{}','合成建议','pending',1),
                      (:reset,'session_min','model','28','{}','合成已更正建议','edited',3)
            """),
                args,
            )
    with admin(target.settings) as db:
        try:
            ops._empty(db, target)
        except Refused as exc:
            check("非空" in str(exc), "未正确检测非空目标。")
        else:
            raise Refused("非空目标未拒绝。")
    target.allow_test_client()
    return installation, users


def later_decisions(settings: Settings, users: list[User]) -> None:
    learner, removed, reset = users
    with admin(settings) as db:
        args = {"uid": learner.uid}
        db.execute(
            text("""
            UPDATE users SET ai_enabled=false,allow_goal_parse=false,allow_group_stats=false,
                     auth_rev=auth_rev+1,group_rev=group_rev+1 WHERE id=:uid
        """),
            args,
        )
        db.execute(text("DELETE FROM service_permissions WHERE user_id=:uid"), args)
        db.execute(text("DELETE FROM profile_suggestions WHERE user_id=:uid"), args)
        db.execute(
            text("""
            UPDATE learner_profiles SET disabled_inferences=ARRAY['session_min'] WHERE user_id=:uid
        """),
            args,
        )
        db.execute(
            text("""
            UPDATE journals SET deleted_at=now()-interval '31 days',version=version+1 WHERE user_id=:uid
        """),
            args,
        )
        check(cleanup_subject(db, learner.subject) == (0, 1), "合成笔记清理未生效。")
        db.execute(
            text("""
            UPDATE users SET status='closing',closing_at=now()-interval '8 days' WHERE id=:uid
        """),
            {"uid": removed.uid},
        )
        check(cleanup_subject(db, removed.subject) == (1, 0), "合成注销未生效。")
        db.execute(
            text("""
            UPDATE profile_suggestions SET state='rejected',version=version+1,decided_at=clock_timestamp()
             WHERE user_id=:uid AND source='model' AND state='edited'
        """),
            {"uid": reset.uid},
        )
        replace_password(db, reset.uid, SecretStr(secrets.token_urlsafe()))


def verify_target(
    target: ops.Fresh, users: list[User], markers: list[Mark], old_cookie: str
) -> tuple[int, datetime]:
    user = users[0]
    with admin(target.settings) as db:
        target.verify(db)
        ops.quiet(db, sealed=True)
        args = {"uid": user.uid}
        rows = (
            db.execute(
                text("""
            SELECT r.origin_key,r.public_id::text,r.duration_sec,k.request_id
            FROM study_records r LEFT JOIN request_keys k ON k.user_id=r.user_id
                AND k.operation='POST /api/v1/records' AND k.result_ref=r.public_id::text
            WHERE r.user_id=:uid AND r.deleted_at IS NULL ORDER BY r.id
        """),
                args,
            )
            .tuples()
            .all()
        )
        expected = [
            (f"manual:rec04-{i}", m.record, i, m.key) for i, m in enumerate(markers[:-1], 1)
        ]
        check(len(expected) > 0 and rows == expected, "连续提交编号、记录内容或去重键不匹配。")
        t1 = markers[len(rows) - 1].confirmed
        check(
            db.scalar(
                text("""
            SELECT session_epoch>1 AND NOT EXISTS(SELECT FROM login_sessions) AND
               (SELECT count(*) FROM service_drafts WHERE user_id=:uid AND status='cancelled'
                  AND source_text IS NULL AND candidate IS NULL)=3 AND
               NOT EXISTS(SELECT FROM service_settings WHERE enabled)
            FROM users WHERE id=:uid
        """),
                args,
            ),
            "旧会话或外部处理未被隔离。",
        )
        check(
            db.execute(
                text("""
            SELECT reserved_tokens,state FROM ai_calls WHERE user_id=:uid ORDER BY reserved_tokens
        """),
                args,
            )
            .tuples()
            .all()
            == [(15, "cancelled"), (16, "uncertain")],
            "在途费用核对失败。",
        )
        if len(users) > 1:
            check(
                db.scalar(
                    text("""
                SELECT NOT ai_enabled AND NOT allow_goal_parse AND NOT allow_group_stats
                    AND NOT EXISTS(SELECT FROM service_permissions WHERE user_id=:uid AND target IS NOT NULL)
                    AND NOT EXISTS(SELECT FROM journals WHERE user_id=:uid)
                    AND NOT EXISTS(SELECT FROM profile_suggestions WHERE user_id=:uid)
                    AND EXISTS(SELECT FROM learner_profiles WHERE user_id=:uid
                                 AND 'session_min'=ANY(disabled_inferences))
                    AND NOT EXISTS(SELECT FROM users WHERE public_id=:removed)
                    AND EXISTS(SELECT FROM users r JOIN learner_profiles p ON p.user_id=r.id
                                 JOIN profile_suggestions s ON s.user_id=r.id
                                WHERE r.public_id=:reset AND r.status='disabled'
                                  AND p.manual='{"free_only": true}' AND p.version=2
                                  AND s.source='model' AND s.state='rejected' AND s.version=4)
                 FROM users WHERE id=:uid
            """),
                    {**args, "removed": users[1].subject, "reset": users[2].subject},
                ),
                "旧副本复活了隐私数据或授权。",
            )
    target.allow_test_client()
    with api(target.settings) as client:
        client.cookies.set(target.settings.cookie_name, old_cookie)
        old = client.get(API + "/auth/session")
        check(
            old.status_code == 401 and old.json()["error"]["code"] == "SESSION_EXPIRED",
            "旧浏览器会话未被判定为失效。",
        )
        for rejected in users[1:]:
            login(client, rejected, rejected=True)
        login(client, user)
        workspace = client.get(API + "/workspace")
        check(
            workspace.status_code == 200
            and workspace.json()["data"]["study"]["record_count"] == len(rows)
            and workspace.json()["data"]["goals"],
            "工作台无法读取恢复数据。",
        )
        response = client.get(API + "/plans", params={"week_start": MONDAY, "view": "current"})
        check(response.status_code == 200, "恢复后计划不可用。")
        plans = response.json()["data"]["plans"]
        check(
            len(plans) == 1 and len(plans[0]["items"]) == 1 and plans[0]["status"] == "current",
            "正式计划与任务关联不完整。",
        )
        check(
            client.get(API + "/records/" + markers[-2].record).status_code == 200
            and client.get(API + "/records/" + markers[-1].record).status_code == 404,
            "恢复边界与记录可见性不符。",
        )
        mark(client, markers[-2].number, markers[-2])
        new = mark(client, len(markers) + 1)
        mark(client, new.number, new)
        check(
            client.get(API + "/workspace").json()["data"]["study"]["record_count"] == len(rows) + 1,
            "恢复后的重试重复计入记录。",
        )
    return len(rows), t1


def negative_copies(control: Settings, store: ops.Store, header: ops.Header, receipt: str) -> None:
    prefix, base = store.locations(header.source)
    data = ops._read(prefix / (header.batch.hex + ".spb"), ops.MAX_PACKET)
    key = ops._read(base / (header.batch.hex + ".key"), 32)
    try:
        ops.unseal(
            data[:-1] + bytes([data[-1] ^ 1]), key, header.source, header.installation, header.batch
        )
    except Refused as exc:
        check("认证失败" in str(exc), "损坏副本未在认证阶段被拒绝。")
    else:
        raise Refused("接受了损坏副本。")
    # Model a validly sealed but incomplete backup. The fresh target must
    # still be rejected after pg_restore returns success and before any grants.
    _, payload = ops.unseal(data, key, header.source, header.installation, header.batch)
    counts = dict(header.inventory.counts)
    counts["study_records"] += 1
    other = header.model_copy(
        update={
            "batch": uuid4(),
            "inventory": header.inventory.model_copy(update={"counts": counts}),
        }
    )
    other_key = AESGCM.generate_key(bit_length=256)
    ops._write(base / (other.batch.hex + ".key"), other_key)
    ops._write(prefix / (other.batch.hex + ".spb"), ops.seal(payload, other, other_key))
    try:
        with ops.restore(control, store, other.source, other.installation, other.batch, receipt):
            raise Refused("未拒绝不完整恢复。")
    except Refused as exc:
        check(str(exc).startswith("还原不完整"), "恢复完整性负例未在预期阶段拒绝。")


def run(control: Settings, store: ops.Store, legacy: bool) -> dict:
    label = "旧副本与隐私决定" if legacy else "最近连续提交"
    print(f"{label} · 新建随机合成库", flush=True)
    with ops.fresh(control) as source:
        installation, users = seed(source, legacy)
        settings = source.settings
        with api(settings) as client:
            login(client, users[0])
            cookie = client.cookies.get(settings.cookie_name)
            if not cookie:
                raise Refused("合成登录缺少会话。")
            markers = [mark(client, n) for n in range(1, 4)]
        print(f"{label} · 制作加密副本", flush=True)
        header, prior = ops.backup(settings, store, installation)
        if legacy:
            later_decisions(settings, users)
        with api(settings) as client:
            login(client, users[0])
            markers.append(mark(client, 4))
        latest = ops.refresh(settings, store, installation)
        if legacy:
            try:
                store.latest(settings.database, installation, prior)
            except Refused:
                pass
            else:
                raise Refused("旧回执未被拒绝。")
        print(f"{label} · 模拟源库丢失并开始计时", flush=True)
        t0 = datetime.now(UTC)
    # The source has actually gone. No live DB is consulted for decisions.
    with ops.restore(control, store, settings.database, installation, header.batch, latest) as (
        target,
        n,
    ):
        check(n == (8 if legacy else 0), "隐私决定重放范围不符。")
        continuous, t1 = verify_target(target, users, markers, cookie)
        t2 = datetime.now(UTC)
    if not legacy:
        negative_copies(control, store, header, latest)
    rpo = (t0 - t1).total_seconds()
    rto = (t2 - t0).total_seconds()
    check(rpo >= 0 and rto >= 0, "时间基准异常。")
    return {
        "case": label,
        "revision": header.inventory.revision,
        "tables": len(header.inventory.counts),
        "sequences": len(header.inventory.sequences),
        "dump_bytes": header.size,
        "committed": len(markers),
        "continuous": continuous,
        "missing": [m.number for m in markers[continuous:]],
        "replayed": n,
        "T0": t0.isoformat(),
        "T1": t1.isoformat(),
        "T2": t2.isoformat(),
        "RPO_seconds": rpo,
        "RTO_seconds": rto,
        "within_local_targets": rpo <= 3600 and rto <= 7200,
    }


def main() -> None:
    logging.disable(logging.CRITICAL)
    control = ops.cluster()
    with tempfile.TemporaryDirectory(prefix="skillpath-rec04-") as tmp:
        root = Path(tmp).resolve()
        check(not root.is_relative_to(ROOT), "临时目录必须位于仓库外。")
        store = ops.Store(root / "copies", root / "private")
        results = [run(control, store, legacy) for legacy in (False, True)]
    check(not root.exists(), "演练临时文件未清理。")
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    print("非空目标、损坏归档、还原行数不完整、旧清单回执均已拒绝。临时库与临时文件已清理。")
    check(
        all(result["within_local_targets"] for result in results),
        "本次本机恢复耗时或数据缺口超出目标。",
    )


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        # Neither exception text nor SQL, paths, records or credential values go to stdout.
        frame = [
            f.lineno
            for f in traceback.extract_tb(exc.__traceback__)
            if Path(f.filename).name in ("recovery_run.py", "backup.py")
        ]
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        raise SystemExit(
            f"演练停止。异常类型 {type(exc).__name__}，脚本行 {frame}，SQLSTATE {sqlstate or '-'}。"
        ) from None
