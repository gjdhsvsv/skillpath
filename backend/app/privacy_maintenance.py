"""Owner command. Keep the signed decision file and key apart from database snapshots.

After deployment and after privacy changes run snapshot. Run cleanup in bounded batches.
Use replay only against a stopped, isolated restore with the latest verified local files.
Never treat an older signed file as proof that later decisions do not exist.
"""

import argparse
import hashlib
import hmac
import os
import secrets
import stat
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.privacy_cleanup import (
    Event,
    cleanup_subject,
    decisions,
    due_subjects,
    replay_events,
    require_owner,
)

PROD_PRIVACY = Path("/var/lib/skillpath-ops/privacy")
PROD_OWNER = (10001, 10001)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: Literal[1] = 1
    database: str
    installation: UUID
    events: list[Event]


def encode(manifest: Manifest, key: bytes) -> bytes:
    payload = manifest.model_dump_json().encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest().encode() + b"\n" + payload


def decode(content: bytes, key: bytes, database: str, installation: UUID) -> Manifest:
    supplied, _, payload = content.partition(b"\n")
    expected = hmac.new(key, payload, hashlib.sha256).hexdigest().encode()
    if len(key) != 32 or not hmac.compare_digest(supplied, expected):
        raise ValueError("清单校验失败。")
    manifest = Manifest.model_validate_json(payload)
    if manifest.database != database or manifest.installation != installation:
        raise ValueError("清单来源不匹配。")
    if len({e.event_id for e in manifest.events}) != len(manifest.events):
        raise ValueError("清单存在重复事件。")
    return manifest


def _private(path: Path) -> None:
    if path.is_symlink() or path.is_junction():
        raise ValueError("维护路径不能是链接。")
    if (
        os.name != "nt"
        and path.exists()
        and (path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077)
    ):
        raise PermissionError("维护路径需要仅本人可访问。")


def _production_entry(info: os.stat_result, *, directory: bool = False) -> None:
    mode = (stat.S_IFDIR | 0o700) if directory else (stat.S_IFREG | 0o600)
    if (
        (info.st_uid, info.st_gid) != PROD_OWNER
        or info.st_mode != mode
        or (not directory and info.st_nlink != 1)
    ):
        raise PermissionError("生产维护目录或文件的类型、属主或权限不符。")


def _production_directory(settings: Settings) -> Path:
    if os.environ.get("SP_SERVICE") != "setup" or settings != Settings.load():
        raise PermissionError("仅限生产维护服务。")
    # The operator provisions this bind mount. Missing storage must never fall back to secrets.
    root = PROD_PRIVACY
    _production_entry(root.lstat(), directory=True)
    if (
        os.name != "posix"
        or (os.getuid(), os.getgid()) != PROD_OWNER
        or not os.access(root, os.R_OK | os.W_OK | os.X_OK)
    ):
        raise PermissionError("生产维护目录不可用。")
    return root


def _files(settings: Settings, *, initialize: bool) -> tuple[Path, bytes]:
    production = settings.environment == "prod"
    if production:
        root = _production_directory(settings)
    else:
        _private(settings.directory)
        root = settings.directory / "privacy"
        _private(root)
        if initialize:
            root.mkdir(mode=0o700, exist_ok=True)
    manifest = root / "decisions.signed"
    signing = root / "integrity.key"
    for path in (manifest, signing):
        _private(path)
        if production and path.exists():
            _production_entry(path.lstat())
    if signing.exists() != manifest.exists():
        raise ValueError("清单与校验材料不完整，禁止覆盖。")
    if initialize and not signing.exists() and not manifest.exists():
        fd = os.open(
            signing, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
        )
        with os.fdopen(fd, "wb") as output:
            output.write(secrets.token_bytes(32))
            output.flush()
            os.fsync(output.fileno())
    key = signing.read_bytes()
    if len(key) != 32:
        raise ValueError("缺少清单校验材料。")
    return manifest, key


def _save(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temporary, path)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def _verify(db: Connection, database: str) -> UUID:
    require_owner(db)
    if db.scalar(text("SELECT current_database()")) != database:
        raise ValueError("库名不符。")
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(71810414)")):
        raise ValueError("已有维护操作。")
    return db.execute(text("SELECT installation FROM privacy_origin")).scalar_one()


def _capture_prior_profile_decisions(db: Connection, *, subject: UUID | None = None) -> None:
    # Backfill only on the source, never while upgrading a restored copy. A
    # successful suggestion decision whose row is gone identifies a past delete.
    # Neither its input hash nor any profile values are copied to the manifest.
    require_owner(db)
    db.execute(
        text("""
        WITH previous AS (
            SELECT u.public_id AS subject,'inference' AS kind,k AS object_id,NULL::timestamptz AS decided_at
              FROM learner_profiles p JOIN users u ON u.id=p.user_id
              CROSS JOIN unnest(p.disabled_inferences) AS keys(k)
            UNION
            SELECT u.public_id,'suggestion',r.result_ref,NULL
              FROM request_keys r JOIN users u ON u.id=r.user_id
             WHERE r.result_ref ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
               AND lower(r.operation)='post /api/v1/me/profile-suggestions/'||r.result_ref||'/decisions'
               AND NOT EXISTS (SELECT FROM profile_suggestions s
                                WHERE s.user_id=r.user_id AND s.id::text=r.result_ref)
            UNION
            SELECT u.public_id,'suggestion_rejection',s.id::text,s.decided_at
              FROM profile_suggestions s JOIN users u ON u.id=s.user_id
             WHERE s.source='model' AND s.state='rejected'
        )
        INSERT INTO privacy_events(subject,action,kind,object_id,effective_at)
            SELECT p.subject,'purge',p.kind,p.object_id,coalesce(p.decided_at,clock_timestamp()) FROM previous p
             WHERE (CAST(:subject AS uuid) IS NULL OR p.subject=:subject) AND NOT EXISTS (
                SELECT FROM privacy_events e WHERE e.subject=p.subject AND e.action='purge'
                  AND e.kind=p.kind AND e.object_id=p.object_id)
    """),
        {"subject": subject},
    )


def prepare_snapshot(db: Connection, database: str) -> UUID:
    """Commit this transaction before publishing any newly allocated event IDs."""
    installation = _verify(db, database)
    _capture_prior_profile_decisions(db)
    return installation


def snapshot(db: Connection, settings: Settings, installation: UUID) -> None:
    """Publish from a separate transaction after the source changes have committed."""
    if _verify(db, settings.database) != installation:
        raise ValueError("来源安装标识不符。")
    path, key = _files(settings, initialize=True)
    latest = Manifest(database=settings.database, installation=installation, events=decisions(db))
    if path.exists():
        old = decode(path.read_bytes(), key, settings.database, installation)
        if not set(old.events).issubset(latest.events):
            raise ValueError("当前库缺少已保存的清理决定，禁止覆盖清单。")
    _save(path, encode(latest, key))
    if settings.environment == "prod" and os.name == "posix":
        # Commit the directory entries for the key and the atomic manifest replacement.
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def cleanup_audits(db: Connection, limit: int = 100) -> tuple[int, int]:
    """One owner-only batch across both audit tables. Never prune the recovery log or ledger."""
    require_owner(db)
    if not 1 <= limit <= 100:
        raise ValueError("每批审计数须在 1 到 100 之间。")
    row = db.execute(
        text("""
        WITH old_accounts AS (
            SELECT created_at,id FROM account_events
             WHERE created_at<=statement_timestamp()-interval '4320 hours'
             ORDER BY created_at,id LIMIT :limit FOR UPDATE SKIP LOCKED
        ), old_services AS (
            SELECT created_at,id FROM service_events
             WHERE created_at<=statement_timestamp()-interval '4320 hours'
             ORDER BY created_at,id LIMIT :limit FOR UPDATE SKIP LOCKED
        ), due AS (
            SELECT created_at,id,'account' AS kind FROM old_accounts
            UNION ALL
            SELECT created_at,id,'service' AS kind FROM old_services
            ORDER BY created_at,id,kind LIMIT :limit
        ), accounts AS (
            DELETE FROM account_events e USING due d WHERE d.kind='account' AND e.id=d.id RETURNING 1
        ), services AS (
            DELETE FROM service_events e USING due d WHERE d.kind='service' AND e.id=d.id RETURNING 1
        )
        SELECT (SELECT count(*) FROM accounts), (SELECT count(*) FROM services)
    """),
        {"limit": limit},
    ).one()
    return row[0], row[1]


def replay(db: Connection, settings: Settings, *, limit: int = 100) -> int:
    installation = _verify(db, settings.database)
    if db.scalar(
        text("""
        SELECT EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND pid<>pg_backend_pid() AND backend_type='client backend')
    """)
    ):
        raise ValueError("重放前请隔离入口并停止所有其他连接。")
    path, key = _files(settings, initialize=False)
    source = decode(path.read_bytes(), key, settings.database, installation)
    if not set(decisions(db)).issubset(source.events):
        raise ValueError("存在未核对的本地决定，拒绝重放。")
    # A restored browser cookie can never become a usable session again.
    db.execute(text("DELETE FROM login_sessions"))
    applied = replay_events(db, source.events)
    cleanup_audits(db, limit)
    return applied


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="本地数据权利维护。仅供受保护的维护终端使用。")
    parser.add_argument("action", choices=("snapshot", "cleanup", "replay"))
    parser.add_argument("--database", required=True, help="必须与本机环境匹配的完整库名")
    parser.add_argument("--confirm", action="store_true", help="确认到期清理或隔离重放")
    parser.add_argument(
        "--isolated", action="store_true", help="确认恢复环境已隔离且使用最新完整清单"
    )
    parser.add_argument(
        "--limit", type=int, default=20, help="每批账号数上限及两类审计合计上限，最多 100"
    )
    args = parser.parse_args(argv)
    if args.action != "snapshot" and not args.confirm:
        parser.error("清理或重放必须显式确认。")
    if args.action == "replay" and not args.isolated:
        parser.error("只能在隔离的备份恢复环境中重放。")
    if not 1 <= args.limit <= 100:
        parser.error("每批上限须在 1 到 100 之间。")
    settings = Settings.load()
    if args.database != settings.database:
        parser.error("库名与环境不符。")
    if settings.environment == "prod":
        _production_directory(settings)
    engine = settings.engine(admin=True)
    try:
        if args.action == "replay":
            with engine.begin() as db:
                total = replay(db, settings, limit=args.limit)
            print(f"已重放 {total} 项决定，开放访问前仍须核对清单覆盖范围。")
            return
        with engine.begin() as db:
            installation = prepare_snapshot(db, settings.database)
        with engine.begin() as db:
            snapshot(db, settings, installation)
            subjects = due_subjects(db, args.limit) if args.action == "cleanup" else []
        accounts = objects = 0
        for subject in subjects:
            with engine.begin() as db:
                _verify(db, settings.database)
                erased, removed = cleanup_subject(db, subject)
                accounts += erased
                objects += removed
            # A failed write leaves the committed source in PostgreSQL for the next snapshot.
            with engine.begin() as db:
                snapshot(db, settings, installation)
        if args.action == "cleanup":
            with engine.begin() as db:
                _verify(db, settings.database)
                account_events, service_events = cleanup_audits(db, args.limit)
            print(
                f"清单已保存。本批清理账号 {accounts} 个，回收项 {objects} 个，"
                f"账号审计 {account_events} 条，服务审计 {service_events} 条。"
            )
        else:
            print("清单已保存。")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, SQLAlchemyError):
        raise SystemExit("维护未完成。请保持隔离，核对环境、权限、清单与已完成批次。") from None
