"""Small, offline SkillPath recovery copies for the local Windows test cluster only."""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NoReturn
from uuid import UUID, uuid4

from alembic.script import ScriptDirectory
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, text

from app import privacy_maintenance
from app.config import ROOT, Settings
from app.manage import grant_runtime
from app.privacy_cleanup import (
    cleanup_subject,
    decisions,
    due_subjects,
    replay_events,
    require_owner,
)

DOCKER = str(Path.home() / r"AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe")
COMPOSE = [
    DOCKER,
    "compose",
    "--env-file",
    ".env.test",
    "-f",
    "compose.yaml",
    "-f",
    "compose.dev.yaml",
]
PREFIX = "skillpath_test_recovery_"
MAGIC = b"SPREC\x01"
MAX_DUMP = 32 * 1024 * 1024
MAX_META = 256 * 1024
MAX_DECISIONS = 8 * 1024 * 1024
MAX_PACKET = MAX_DUMP + MAX_META + len(MAGIC) + 12 + 4 + 16
SIZE_ERROR = "超过小库上限，请另用受控流式加密备份并单独演练。"
REVISION = ScriptDirectory(str(ROOT / "backend/migrations")).get_current_head() or ""
SEQUENCES = frozenset(
    {
        "users_id_seq",
        "login_sessions_id_seq",
        "goals_id_seq",
        "tasks_id_seq",
        "study_records_id_seq",
        "stages_id_seq",
        "difficulty_actions_id_seq",
        "privacy_events_sequence_seq",
    }
)
TABLES = frozenset(
    [
        "alembic_version",
        "users",
        "login_sessions",
        "goals",
        "tasks",
        "task_goals",
        "task_links",
        "study_records",
        "seed_imports",
        "topics",
        "topic_edges",
        "resources",
        "resource_items",
        "item_topics",
        "goal_templates",
        "edit_drafts",
        "request_keys",
        "stages",
        "ai_calls",
        "planning_state",
        "time_rules",
        "weekly_plans",
        "plan_entries",
        "study_sessions",
        "difficulties",
        "review_jobs",
        "invite_codes",
        "registration_requests",
        "account_events",
        "learner_profiles",
        "profile_suggestions",
        "learning_domains",
        "catalog_revision",
        "knowledge_status",
        "knowledge_evidence",
        "goal_resources",
        "library_positions",
        "library_versions",
        "library_changes",
        "material_reviews",
        "working_drafts",
        "record_goals",
        "record_topics",
        "journals",
        "journal_records",
        "journal_decisions",
        "outcomes",
        "outcome_editions",
        "goal_uses",
        "difficulty_actions",
        "service_settings",
        "service_purposes",
        "service_permissions",
        "service_drafts",
        "service_events",
        "privacy_origin",
        "privacy_events",
        "s1_rollout",
        "s1_topic_marks",
        "s1_material_feedback",
        "route_heads",
        "route_nodes",
        "route_edges",
        "goal_resumes",
        "node_notes",
        "practice_drafts",
        "practice_positions",
        "browsing_preferences",
        "browsing_events",
        "discovery_state",
    ]
)


class Refused(Exception):
    """Only fixed, non-sensitive diagnostics are suitable for the console."""


class _Arguments(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse otherwise echoes the offending token, including accidental paths.
        raise Refused("参数无效，请用 --help 核对操作、来源和回执。")


def check(ok: object, message: str) -> None:
    if not ok:
        raise Refused(message)


def name(value: str) -> str:
    check(
        re.fullmatch(PREFIX + r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", value),
        "仅接受独立随机命名的合成演练库。",
    )
    return value


def _run(command: list[str], payload: bytes | None = None) -> bytes:
    # A custom dump must never pass through a console codec or a shell pipeline.
    result = subprocess.run(
        command,
        cwd=ROOT,
        input=payload if payload is not None else b"",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=120,
    )
    check(result.returncode == 0, "本地 Docker 或 PostgreSQL 工具执行失败。")
    return result.stdout


def _db_tool(*args: str, payload: bytes | None = None) -> bytes:
    return _run([*COMPOSE, "exec", "-T", "db", *args], payload)


def _dump(database: str, exported: str) -> bytes:
    command = [
        *COMPOSE,
        "exec",
        "-T",
        "db",
        "pg_dump",
        "-Fc",
        "--no-owner",
        "--no-acl",
        "-w",
        "-U",
        "postgres",
        "--snapshot",
        exported,
        "--dbname",
        name(database),
    ]
    with subprocess.Popen(
        command,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as p:
        timer = threading.Timer(120, p.kill)
        timer.start()
        try:
            if p.stdout is None:
                raise Refused("未能创建二进制管道。")
            data = p.stdout.read(MAX_DUMP + 1)
            check(len(data) <= MAX_DUMP, SIZE_ERROR)
            check(p.wait(timeout=5) == 0 and data.startswith(b"PGDMP"), "转储未完成。")
            return data
        finally:
            timer.cancel()
            if p.poll() is None:
                p.kill()


@contextmanager
def admin(settings: Settings, *, control: bool = False) -> Iterator[Connection]:
    check(
        settings.environment == "test"
        and settings.port == 55434
        and (settings.database == "postgres" if control else name(settings.database)),
        "拒绝使用其他集群或业务库。",
    )
    engine = settings.engine(admin=True)
    try:
        with engine.connect() as db:
            if control:
                db = db.execution_options(isolation_level="AUTOCOMMIT")
            with db.begin():
                check(
                    db.scalar(
                        text("""
                    SELECT current_database()=:database AND current_user=session_user
                      AND current_user='postgres' AND current_setting('server_version_num')::int/10000=17
                """),
                        {"database": settings.database},
                    ),
                    "数据库环境不符。",
                )
                yield db
    finally:
        engine.dispose()


def _role(db: Connection) -> None:
    check(
        db.scalar(
            text("""
        SELECT rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
           AND NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid)
          FROM pg_roles r WHERE rolname='skillpath_app'
    """)
        ),
        "缺少现有受限运行角色或权限不符，拒绝变更集群角色。",
    )


def cluster() -> Settings:
    env = ROOT / ".env.test"
    check(
        sys.platform == "win32"
        and not env.is_symlink()
        and Path(os.environ.get("SP_ENV_FILE", str(env))).resolve() == env
        and not any(
            k.startswith(("PG", "DOCKER_", "COMPOSE_", "DB_", "POSTGRES_"))
            or k in ("SP_SERVICE", "APP_ENV")
            for k in os.environ
        ),
        "请从干净的 Windows 终端仅使用项目 .env.test。",
    )
    os.environ["SP_ENV_FILE"] = str(env)
    settings = Settings.load()
    check(
        (settings.environment, settings.database, settings.port)
        == ("test", "skillpath_test", 55434),
        "测试环境配置不符。",
    )
    check(
        _run([DOCKER, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
        .strip()
        .startswith(b"npipe://"),
        "请使用本机 Docker Desktop。",
    )
    check(_run([*COMPOSE, "port", "db", "5432"]).strip() == b"127.0.0.1:55434", "数据库端口不符。")
    # Never create an engine for the configured test business database.
    control = replace(settings, database="postgres")
    identity = _db_tool(
        "psql",
        "-X",
        "-w",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-Atc",
        "SELECT system_identifier FROM pg_control_system()",
    ).strip()
    with admin(control, control=True) as db:
        value = db.scalar(text("SELECT system_identifier FROM pg_control_system()"))
        check(str(value).encode() == identity, "容器与本机端口指向不同集群。")
        _role(db)
    return control


def quiet(db: Connection, *, sealed: bool = False) -> None:
    check(
        not db.scalar(
            text("""
         SELECT EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                  AND pid<>pg_backend_pid() AND backend_type='client backend')
    """)
        ),
        "存在其他客户端连接，请保持隔离。",
    )
    if sealed:
        check(
            db.scalar(
                text("""
            SELECT datconnlimit=0 AND NOT has_database_privilege('skillpath_app',oid,'CONNECT')
              FROM pg_database WHERE datname=current_database()
        """)
            ),
            "恢复目标未隔离。",
        )


@dataclass
class Fresh:
    settings: Settings
    oid: int
    retain: bool = False

    def verify(self, db: Connection) -> None:
        check(
            db.scalar(
                text("""
            SELECT oid=:oid AND datname=:database AND datdba=current_user::regrole
              FROM pg_database WHERE datname=current_database()
        """),
                {"oid": self.oid, "database": name(self.settings.database)},
            ),
            "目标库身份已改变。",
        )

    def allow_test_client(self) -> None:
        database = name(self.settings.database)
        with admin(self.settings) as db:
            self.verify(db)
            quiet(db, sealed=True)
            db.exec_driver_sql(f'ALTER DATABASE "{database}" CONNECTION LIMIT -1')
            db.exec_driver_sql(f'GRANT CONNECT ON DATABASE "{database}" TO skillpath_app')


@contextmanager
def fresh(control: Settings) -> Iterator[Fresh]:
    database = name(PREFIX + uuid4().hex)
    with admin(control, control=True) as db:
        _role(db)
        db.exec_driver_sql(f'CREATE DATABASE "{database}" TEMPLATE template0 CONNECTION LIMIT 0')
        query = text(
            "SELECT oid FROM pg_database WHERE datname=:db AND datdba=current_user::regrole"
        )
        args = {"db": database}
        oid = db.execute(query, args).scalar_one()
        target = Fresh(replace(control, database=database), oid)
        try:
            db.exec_driver_sql(f'REVOKE ALL ON DATABASE "{database}" FROM PUBLIC')
            yield target
        finally:
            if not target.retain:
                # No DROP IF EXISTS, no forced disconnect, no cleanup by prefix.
                check(db.scalar(query, args) == oid, "临时库身份不符，已拒绝清理。")
                db.exec_driver_sql(f'DROP DATABASE "{database}"')
                check(db.scalar(query, args) is None, "未能核实临时库清理。")


def _directory(path: Path, *, create: bool) -> None:
    check(
        path.is_absolute()
        and not path.resolve().is_relative_to(ROOT)
        and all(not p.is_symlink() and not p.is_junction() for p in (path, *path.parents)),
        "存储必须在仓库外的独立本机目录。",
    )
    if create and not path.exists():
        path.mkdir(mode=0o700)
        if os.name == "nt":
            sid = re.search(
                rb"S-1-\d+(?:-\d+)+",
                _run([r"C:\Windows\System32\whoami.exe", "/user", "/fo", "csv", "/nh"]),
            )
            if not sid:
                raise Refused("未能核实当前 Windows 用户。")
            _run(
                [
                    r"C:\Windows\System32\icacls.exe",
                    str(path),
                    "/inheritance:r",
                    "/grant:r",
                    "*" + sid.group().decode() + ":(OI)(CI)F",
                    "*S-1-5-18:(OI)(CI)F",
                ]
            )
    check(path.is_dir(), "缺少独立保管目录。")
    privacy_maintenance._private(path)


def _read(path: Path, limit: int) -> bytes:
    privacy_maintenance._private(path)
    check(path.is_file() and path.stat().st_nlink == 1, "文件缺失或存在额外链接。")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    check(0 < len(data) <= limit, SIZE_ERROR)
    return data


def _write(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_EXCL | os.O_CREAT | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        check(hmac.compare_digest(_read(path, len(data)), data), "写入回读校验失败。")
    except BaseException:
        path.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class Store:
    archives: Path
    protected: Path

    def locations(self, source: str, *, create: bool = False) -> tuple[Path, Path]:
        name(source)
        a, b = self.archives.resolve(), self.protected.resolve()
        check(not a.is_relative_to(b) and not b.is_relative_to(a), "归档与解密材料必须独立存放。")
        for path in (self.archives, self.protected, self.protected / source):
            _directory(path, create=create)
        return self.archives, self.protected / source

    def latest(
        self, source: str, installation: UUID, expected: str
    ) -> privacy_maintenance.Manifest:
        _, base = self.locations(source)
        directory = base / "privacy"
        _directory(directory, create=False)
        data = _read(directory / "decisions.signed", MAX_DECISIONS)
        check(
            hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected),
            "清单与独立保管的最新回执不符。",
        )
        return privacy_maintenance.decode(
            data, _read(directory / "integrity.key", 32), source, installation
        )


def refresh(settings: Settings, store: Store, installation: UUID) -> str:
    _, base = store.locations(settings.database, create=True)
    with admin(settings) as db:
        quiet(db)
        check(_installation(db) == installation, "来源安装标识不符。")
        privacy_maintenance.prepare_snapshot(db, settings.database)
    with admin(settings) as db:
        quiet(db)
        privacy_maintenance.snapshot(db, replace(settings, directory=base), installation)
        packet = _read(base / "privacy" / "decisions.signed", MAX_DECISIONS)
        receipt = hashlib.sha256(packet).hexdigest()
        check(
            store.latest(settings.database, installation, receipt).events == decisions(db),
            "隐私清单回读不完整。",
        )
        return receipt


class Inventory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    revision: str
    structure: str
    counts: dict[str, int]
    sequences: dict[str, tuple[int, bool]]


class Header(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    source: str
    installation: UUID
    batch: UUID
    inventory: Inventory
    size: int
    digest: str


def _aad(source: str, installation: UUID, batch: UUID) -> bytes:
    return MAGIC + name(source).encode("ascii") + installation.bytes + batch.bytes


def seal(data: bytes, header: Header, key: bytes) -> bytes:
    check(len(data) <= MAX_DUMP, SIZE_ERROR)
    meta = header.model_dump_json().encode()
    check(len(meta) <= MAX_META, SIZE_ERROR)
    check(len(key) == 32, "归档解密材料无效。")
    nonce = secrets.token_bytes(12)
    plain = len(meta).to_bytes(4, "big") + meta + data
    return (
        MAGIC
        + nonce
        + AESGCM(key).encrypt(nonce, plain, _aad(header.source, header.installation, header.batch))
    )


def unseal(
    packet: bytes, key: bytes, source: str, installation: UUID, batch: UUID
) -> tuple[Header, bytes]:
    check(
        len(key) == 32 and packet.startswith(MAGIC) and len(MAGIC) + 32 < len(packet) <= MAX_PACKET,
        "归档格式、大小或解密材料不符。",
    )
    start = len(MAGIC)
    try:
        plain = AESGCM(key).decrypt(
            packet[start : start + 12], packet[start + 12 :], _aad(source, installation, batch)
        )
    except InvalidTag:
        raise Refused("归档认证失败。") from None
    n = int.from_bytes(plain[:4], "big")
    check(0 < n <= MAX_META and n + 4 < len(plain), "归档头不完整。")
    header = Header.model_validate_json(plain[4 : 4 + n])
    data = plain[4 + n :]
    check(
        (header.source, header.installation, header.batch) == (source, installation, batch)
        and len(data) == header.size <= MAX_DUMP
        and data.startswith(b"PGDMP")
        and hmac.compare_digest(hashlib.sha256(data).hexdigest(), header.digest),
        "来源、长度或转储摘要不符。",
    )
    check(
        header.inventory.revision == REVISION
        and header.inventory.counts.keys() == TABLES
        and header.inventory.sequences.keys() == SEQUENCES
        and all(n >= 0 for n in header.inventory.counts.values())
        and re.fullmatch("[0-9a-f]{64}", header.inventory.structure),
        "归档结构或发布版本不符。",
    )
    return header, data


def _installation(db: Connection) -> UUID:
    require_owner(db)
    return db.execute(text("SELECT installation FROM public.privacy_origin")).scalar_one()


def _inventory(db: Connection) -> Inventory:
    version = db.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()
    check(version == REVISION, "迁移版本不匹配，请使用对应版本的恢复工具。")
    check(
        not db.scalar(
            text("""
        SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
                         AND nspname !~ '^pg_')
            OR EXISTS (SELECT FROM pg_extension WHERE extname<>'plpgsql')
            OR EXISTS (SELECT FROM pg_largeobject_metadata)
            OR EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace
                         AND proowner<>current_user::regrole)
    """)
        ),
        "源库存在发布范围外的对象。",
    )
    objects = db.execute(
        text("""
        SELECT relname,relkind,relowner=current_user::regrole AS owned FROM pg_class
        WHERE relnamespace='public'::regnamespace AND relkind NOT IN ('i','I')
    """)
    ).all()
    check(
        all(
            row.owned and row.relkind in {"r", "S"} and re.fullmatch("[a-z][a-z0-9_]*", row.relname)
            for row in objects
        ),
        "库对象或所有者不符。",
    )
    tables = {row.relname for row in objects if row.relkind == "r"}
    check(tables == TABLES, "表清单不符合当前发布结构。")
    check(
        {row.relname for row in objects if row.relkind == "S"} == SEQUENCES,
        "序列清单不符合当前发布结构。",
    )
    counts = {
        t: db.exec_driver_sql(f'SELECT count(*) FROM public."{t}"').scalar_one()
        for t in sorted(tables)
    }
    sequences = {}
    for row in objects:
        if row.relkind == "S":
            last, called = db.exec_driver_sql(
                f'SELECT last_value,is_called FROM public."{row.relname}"'
            ).one()
            sequences[row.relname] = (last, called)
    # Exclude physical OIDs/column gaps and ACLs, which change on logical restore.
    catalog = []
    for query in (
        """SELECT c.relname,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,
                  a.attidentity,pg_get_expr(d.adbin,d.adrelid)
           FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
           LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
           WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
             AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum""",
        """SELECT conrelid::regclass::text,conname,pg_get_constraintdef(oid),convalidated
           FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2""",
        """SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1""",
        """SELECT pg_get_triggerdef(oid),tgenabled FROM pg_trigger
           WHERE NOT tgisinternal ORDER BY 1""",
        """SELECT pg_get_functiondef(oid),proowner=current_user::regrole FROM pg_proc
           WHERE pronamespace='public'::regnamespace ORDER BY 1""",
    ):
        catalog.extend(tuple(row) for row in db.execute(text(query)))
    digest = hashlib.sha256(json.dumps(catalog, ensure_ascii=True).encode()).hexdigest()
    return Inventory(revision=version, structure=digest, counts=counts, sequences=sequences)


def _toc(raw: bytes, header: Header) -> None:
    listing = raw.decode("utf-8")
    allowed = re.compile(
        r"^\d+; \d+ \d+ (?:TABLE(?: DATA)?|SEQUENCE(?: SET)?|INDEX|(?:FK )?CONSTRAINT|"
        r"FUNCTION|TRIGGER) public [^\r\n]+ postgres$"
    )
    check(
        all(
            line.startswith(";") or allowed.fullmatch(line)
            for line in listing.splitlines()
            if line.strip()
        ),
        "归档含未核实的对象或所有者。",
    )
    for label, expected in (
        ("dbname", re.escape(header.source)),
        ("Format", "CUSTOM"),
        ("Dumped from database version", r"17\..*"),
        ("Dumped by pg_dump version", r"17\..*"),
    ):
        values = re.findall(r"^;[ \t]*" + label + r":[ \t]*(.*)$", listing, re.MULTILINE)
        check(
            len(values) == 1 and re.fullmatch(expected, values[0].strip()),
            "归档目录来源或格式不符。",
        )
    for kind, names in (
        ("TABLE", header.inventory.counts),
        ("TABLE DATA", header.inventory.counts),
        ("SEQUENCE", header.inventory.sequences),
        ("SEQUENCE SET", header.inventory.sequences),
    ):
        found = re.findall(
            r"^\d+; \d+ \d+ " + kind + r" public ([a-z0-9_]+) postgres$", listing, re.MULTILINE
        )
        check(sorted(found) == sorted(names), "归档目录中表、数据或序列不完整。")


def backup(settings: Settings, store: Store, installation: UUID) -> tuple[Header, str]:
    source = name(settings.database)
    batch = uuid4()
    archives, base = store.locations(source, create=True)
    receipt = refresh(settings, store, installation)
    with admin(settings) as db:
        quiet(db)
        check(db.scalar(text("SELECT pg_try_advisory_xact_lock(71810414)")), "已有维护任务。")
        check(_installation(db) == installation, "备份安装标识不符。")
        # The source must be idle. Pin the pg_dump read view and compare the
        # inventory again afterwards, including non-transactional sequence state.
        exported = db.execute(text("SELECT pg_export_snapshot()")).scalar_one()
        inventory = _inventory(db)
        data = _dump(source, exported)
        quiet(db)
        check(
            inventory == _inventory(db)
            and decisions(db) == store.latest(source, installation, receipt).events,
            "备份期间源数据发生变化，未发布此批次。",
        )
    header = Header(
        source=source,
        installation=installation,
        batch=batch,
        inventory=inventory,
        size=len(data),
        digest=hashlib.sha256(data).hexdigest(),
    )
    _toc(_db_tool("pg_restore", "--list", payload=data), header)
    key = AESGCM.generate_key(bit_length=256)
    packet = seal(data, header, key)
    key_path = base / (batch.hex + ".key")
    _write(key_path, key)
    try:
        _write(archives / (batch.hex + ".spb"), packet)
    except BaseException:
        key_path.unlink(missing_ok=True)
        raise
    return header, receipt


def _empty(db: Connection, target: Fresh) -> None:
    target.verify(db)
    quiet(db, sealed=True)
    check(
        not db.scalar(
            text("""
        SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
                         AND nspname !~ '^pg_')
            OR EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)
            OR EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace)
            OR EXISTS (SELECT FROM pg_type WHERE typnamespace='public'::regnamespace)
            OR EXISTS (SELECT FROM pg_extension WHERE extname<>'plpgsql')
    """)
        ),
        "目标库非空，禁止覆盖。",
    )


def _replay(db: Connection, manifest: privacy_maintenance.Manifest) -> int:
    before = decisions(db)
    check(before == manifest.events[: len(before)], "隐私历史非连续或清单过旧。")
    db.execute(text("DELETE FROM login_sessions"))
    db.execute(text("UPDATE users SET session_epoch=session_epoch+1"))
    applied = replay_events(db, manifest.events)
    check(decisions(db) == manifest.events, "隐私决定重放不完整。")
    while batch := due_subjects(db, 50):
        for subject in batch:
            check(any(cleanup_subject(db, subject)), "到期决定未能完成。")
    privacy_maintenance.cleanup_audits(db)
    # No external task is dispatched by a restored instance. An interrupted send
    # remains chargeable until reconciled, never automatically retried.
    db.execute(
        text("""
        UPDATE service_settings SET enabled=false,version=version+1;
        UPDATE ai_calls SET state=CASE WHEN state='reserved' AND started_at IS NULL
                 THEN 'cancelled' ELSE 'uncertain' END,
            finished_at=CASE WHEN state='reserved' AND started_at IS NULL THEN clock_timestamp() END,
            error_code='WORKER_INTERRUPTED' WHERE state IN ('reserved','running');
        UPDATE review_jobs SET status='cancelled',version=version+1,
            error_code='WORKER_INTERRUPTED',finished_at=clock_timestamp() WHERE status IN ('queued','running');
        UPDATE service_drafts SET status='cancelled',version=version+1,source_text=NULL,candidate=NULL,
            error_code='WORKER_INTERRUPTED',finished_at=clock_timestamp() WHERE status IN ('queued','running');
    """)
    )
    return applied


@contextmanager
def restore(
    control: Settings, store: Store, source: str, installation: UUID, batch: UUID, receipt: str
) -> Iterator[tuple[Fresh, int]]:
    archives, base = store.locations(name(source))
    manifest = store.latest(source, installation, receipt)
    header, data = unseal(
        _read(archives / (batch.hex + ".spb"), MAX_PACKET),
        _read(base / (batch.hex + ".key"), 32),
        source,
        installation,
        batch,
    )
    _toc(_db_tool("pg_restore", "--list", payload=data), header)
    with fresh(control) as target:
        check(target.settings.database != source, "拒绝原库恢复。")
        with admin(target.settings) as db:
            _empty(db, target)
        _db_tool(
            "pg_restore",
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            "--single-transaction",
            "-w",
            "-U",
            "postgres",
            "--dbname",
            name(target.settings.database),
            payload=data,
        )
        with admin(target.settings) as db:
            target.verify(db)
            quiet(db, sealed=True)
            check(_installation(db) == installation, "还原后的安装标识不符。")
            check(_inventory(db) == header.inventory, "还原不完整，表结构、行数或序列不符。")
            applied = _replay(db, manifest)
            _role(db)
            grant_runtime(db, target.settings)
            check(
                db.scalar(
                    text("""
                SELECT NOT EXISTS (SELECT FROM login_sessions)
                 AND NOT EXISTS (SELECT FROM ai_calls WHERE state IN ('reserved','running'))
                 AND NOT EXISTS (SELECT FROM service_drafts WHERE status IN ('queued','running'))
                 AND NOT EXISTS (SELECT FROM review_jobs WHERE status IN ('queued','running'))
                 AND NOT EXISTS (SELECT FROM service_settings WHERE enabled)
                 AND NOT has_table_privilege('skillpath_app','privacy_events','SELECT,INSERT,UPDATE,DELETE')
                 AND NOT has_table_privilege('skillpath_app','users','DELETE')
                 AND has_table_privilege('skillpath_app','users','SELECT')
            """)
                ),
                "会话、在途状态或运行权限核验失败。",
            )
            check(
                store.latest(source, installation, receipt) == manifest, "清单已更新，须重新核对。"
            )
            quiet(db, sealed=True)
        yield target, applied


def main(argv: Sequence[str] | None = None) -> None:
    parser = _Arguments(description="仅限 Windows 本机隔离演练库。", allow_abbrev=False)
    parser.add_argument("action", choices=("backup", "decisions", "restore"))
    parser.add_argument("--source", required=True)
    parser.add_argument("--installation", required=True, type=UUID)
    parser.add_argument("--batch", type=UUID)
    parser.add_argument("--receipt")
    parser.add_argument("--isolated", action="store_true")
    args = parser.parse_args(argv)
    source = name(args.source)
    check(args.isolated, "必须确认当前使用隔离的合成库。")
    if args.action == "restore":
        check(
            args.batch and re.fullmatch("[0-9a-f]{64}", args.receipt or ""),
            "恢复需要批次与最新隐私清单回执。",
        )
    else:
        check(not args.batch and not args.receipt, "来源操作不接受恢复参数。")
    control = cluster()
    settings = replace(control, database=source)
    store = Store(
        Path.home() / ".skillpath-recovery-archives", Path.home() / ".skillpath-recovery-control"
    )
    if args.action == "restore":
        with restore(control, store, source, args.installation, args.batch, args.receipt) as (
            target,
            applied,
        ):
            print(
                f"新库 {target.settings.database} 已完成核对并重放 {applied} 项决定，仍仅限维护访问。"
            )
            target.retain = True
    elif args.action == "decisions":
        print("最新清单回执", refresh(settings, store, args.installation))
    else:
        header, receipt = backup(settings, store, args.installation)
        print(f"加密备份批次 {header.batch}，清单回执 {receipt}。")


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("操作未完成。请保持隔离，核对配置、权限、版本、归档与独立清单。") from None
