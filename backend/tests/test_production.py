"""Production boundary checks. The integration cases use only the existing .env.test engine."""

import os
import secrets
import stat
import sys
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from runpy import run_path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from app import config, privacy_maintenance
from app.config import PROD_ORIGIN, ROOT, Settings
from app.model_access import credential_mark, key_loader

SESSION = "/api/v1/auth/session"


def production_env(service="web"):
    values = {
        "APP_ENV": "prod",
        "COMPOSE_PROJECT_NAME": "skillpath-prod",
        "SITE_ORIGIN": "https://learn.example.org",
        "DB_HOST": "db",
        "DB_PORT": "5432",
        "DB_NAME": "skillpath_prod",
        "DB_USER": "skillpath_app",
        "DB_PASSWORD_FILE": "/run/secrets/db_password",
        "AI_MODE": "rules",
        "SP_SERVICE": service,
    }
    if service == "setup":
        values["PG_ADMIN_FILE"] = "/run/secrets/pg_admin"
    return values


@pytest.fixture
def entrypoint(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "deploy"))
    return import_module("production")


@pytest.mark.parametrize("service", ["web", "worker", "setup"])
def test_only_fixed_container_target(monkeypatch, service):
    monkeypatch.setattr(os, "environ", production_env(service))
    settings = Settings.load()
    assert settings.origin == PROD_ORIGIN and settings.cookie_name == "__Host-skillpath"
    assert settings.directory == Path("/run/secrets")
    assert settings.port == 5432 and settings.database == "skillpath_prod"
    # Never open a secret or connect. Inspect only the non-secret URL components.
    monkeypatch.setattr(Settings, "secret", lambda self, name: secrets.token_urlsafe(24))
    engine = settings.engine(admin=service == "setup")
    try:
        assert engine.url.host == "db" and engine.url.port == 5432
        assert engine.url.database == "skillpath_prod" and engine.hide_parameters
        assert engine.url.username == ("postgres" if service == "setup" else "skillpath_app")
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SP_SERVICE", "unknown"),
        ("APP_ENV", "demo"),
        ("COMPOSE_PROJECT_NAME", "skillpath-test"),
        ("SITE_ORIGIN", "http://learn.example.org"),
        ("SITE_ORIGIN", "https://learn.example.org.invalid"),
        ("SITE_ORIGIN", "https://127.0.0.1"),
        ("SITE_ORIGIN", "https://learn.example.org/path"),
        ("SITE_ORIGIN", "https://learn.example.org:8443"),
        ("SITE_ORIGIN", "https://other@learn.example.org"),
        ("SITE_ORIGIN", "https://learn.example.org?private=1"),
        ("SITE_ORIGIN", "https://learn.example.org#part"),
        ("DB_HOST", "127.0.0.1"),
        ("DB_PORT", "55434"),
        ("DB_NAME", "skillpath_demo_v01"),
        ("DB_USER", "postgres"),
        ("DB_PASSWORD_FILE", "/run/secrets/../private"),
        ("PG_ADMIN_FILE", "/run/secrets/pg_admin"),
        ("PGHOSTADDR", "127.0.0.1"),
        ("PGSERVICE", "local"),
        ("DATABASE_URL", "ignored"),
        ("SP_ENV_FILE", "local.env"),
        ("SP_PRIVACY_DIR", "/tmp"),
        ("AI_MODE", "real"),
        ("AI_MODE", "mock"),
        ("SP_GOAL_AI", "1"),
        ("SP_DIFFICULTY_AI", "1"),
        ("SP_JOURNAL_AI", "1"),
        ("SP_MAPPING_AI", "1"),
        ("SP_RECOMMENDATION_AI", "1"),
    ],
)
def test_rejects_mixed_environment_before_any_file_read(monkeypatch, key, value):
    monkeypatch.setattr(os, "environ", {**production_env(), key: value})
    monkeypatch.setattr(config, "dotenv_values", lambda *a, **kw: pytest.fail("不应读取本机配置。"))
    with pytest.raises(ValueError):
        Settings.load()


@pytest.mark.parametrize("service", ["web", "worker"])
def test_runtime_role_cannot_read_admin_or_provider(monkeypatch, service, tmp_path):
    monkeypatch.setattr(os, "environ", production_env(service))
    settings = Settings.load()
    with pytest.raises(ValueError, match="无权"):
        settings.engine(admin=True)
    for name in ("../pg_admin", "/run/secrets/pg_admin", "tongji_api_key", "learner"):
        with pytest.raises(ValueError, match="无权"):
            settings.secret(name)
    monkeypatch.setattr(privacy_maintenance, "PROD_PRIVACY", tmp_path / "unmounted")
    for initialize in (False, True):
        with pytest.raises(PermissionError, match="维护服务"):
            privacy_maintenance._files(settings, initialize=initialize)
    # A late change cannot turn a rules process into a demo adapter.
    monkeypatch.setenv("SP_GOAL_AI", "1")
    assert key_loader(settings, settings.goal_provider(), "SP_GOAL_AI") is None
    assert credential_mark(settings) is None


def test_setup_needs_its_own_mount(monkeypatch):
    values = production_env("setup")
    del values["PG_ADMIN_FILE"]
    monkeypatch.setattr(os, "environ", values)
    with pytest.raises(ValueError):
        Settings.load()


def test_missing_privacy_bind_fails_before_credentials_or_database(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "environ", production_env("setup"))
    root = tmp_path / "missing"
    monkeypatch.setattr(privacy_maintenance, "PROD_PRIVACY", root)
    monkeypatch.setattr(
        Settings, "engine", lambda *a, **kw: pytest.fail("维护目录未就绪，不应连接数据库。")
    )
    with pytest.raises(FileNotFoundError):
        privacy_maintenance.main(["snapshot", "--database", "skillpath_prod"])
    with pytest.raises(FileNotFoundError):
        privacy_maintenance._files(Settings.load(), initialize=True)
    with pytest.raises(PermissionError, match="维护服务"):
        privacy_maintenance._files(replace(Settings.load(), directory=tmp_path), initialize=True)
    assert not root.exists() and not (tmp_path / "privacy").exists()


def test_privacy_bind_and_file_metadata():
    def info(mode, *, uid=10001, gid=10001, links=1):
        return os.stat_result((mode, 0, 0, links, uid, gid, 0, 0, 0, 0))

    directory = stat.S_IFDIR | 0o700
    regular = stat.S_IFREG | 0o600
    privacy_maintenance._production_entry(info(directory, links=2), directory=True)
    privacy_maintenance._production_entry(info(regular))
    for invalid in (
        info(directory, uid=0),
        info(directory, gid=0),
        info(directory | 0o010),
        info(regular),
    ):
        with pytest.raises(PermissionError):
            privacy_maintenance._production_entry(invalid, directory=True)
    for invalid in (info(regular, links=2), info(regular | 0o040), info(stat.S_IFLNK | 0o600)):
        with pytest.raises(PermissionError):
            privacy_maintenance._production_entry(invalid)


@pytest.mark.skipif(os.name != "posix", reason="Linux 维护挂载使用 POSIX 属主和权限")
def test_setup_persists_signed_decisions_outside_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", production_env("setup"))
    monkeypatch.setattr(config, "PROD_SECRETS", tmp_path / "secrets")
    root = tmp_path / "privacy"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(privacy_maintenance, "PROD_PRIVACY", root)
    owner = root.lstat()
    monkeypatch.setattr(privacy_maintenance, "PROD_OWNER", (owner.st_uid, owner.st_gid))
    settings = Settings.load()
    installation = uuid4()
    source = privacy_maintenance.Manifest(
        database=settings.database, installation=installation, events=[]
    )
    path, key = privacy_maintenance._files(settings, initialize=True)
    privacy_maintenance._save(path, privacy_maintenance.encode(source, key))
    path, saved_key = privacy_maintenance._files(Settings.load(), initialize=False)
    assert path == root / "decisions.signed" and not settings.directory.exists()
    restored = privacy_maintenance.decode(
        path.read_bytes(), saved_key, settings.database, installation
    )
    assert restored == source
    root.chmod(0o750)
    with pytest.raises(PermissionError):
        privacy_maintenance._files(settings, initialize=True)
    root.chmod(0o700)
    path.unlink()
    with pytest.raises(ValueError, match="不完整"):
        privacy_maintenance._files(settings, initialize=True)
    assert not path.exists()


def test_local_offline_snapshot_keeps_its_own_protected_directory(tmp_path, monkeypatch):
    base = tmp_path / "protected"
    base.mkdir(mode=0o700)
    monkeypatch.setattr(privacy_maintenance, "PROD_PRIVACY", tmp_path / "unmounted")
    local = Settings("test", "skillpath_test", 55434, base, "http://127.0.0.1:5173")
    path, _ = privacy_maintenance._files(local, initialize=True)
    assert path == base / "privacy" / "decisions.signed"
    assert not (tmp_path / "unmounted").exists()


@pytest.mark.skipif(os.name == "nt", reason="Linux 容器按 POSIX 位校验只读文件")
def test_rejects_invalid_permissions_links_and_multiline_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", production_env("setup"))
    monkeypatch.setattr(config, "PROD_SECRETS", tmp_path)
    settings = Settings.load()
    path = tmp_path / "db_password"
    sample = secrets.token_urlsafe(24)
    path.write_text(sample + "\n", encoding="utf-8")
    path.chmod(0o440)
    if not secrets.compare_digest(settings.secret("db_password"), sample):
        pytest.fail("未能正确加载测试用凭据。", pytrace=False)
    (tmp_path / "pg_admin").symlink_to(path)
    with pytest.raises(ValueError):
        settings.secret("pg_admin")
    path.chmod(0o644)
    with pytest.raises(ValueError):
        settings.secret("db_password")
    path.chmod(0o600)
    for data in (sample + "\n" + sample, sample + "\r\n", sample * 128):
        path.write_bytes(data.encode("ascii"))
        with pytest.raises(ValueError):
            settings.secret("db_password")


def test_setup_refuses_shared_secret_without_logging_or_connecting(
    entrypoint, monkeypatch, capsys, caplog
):
    monkeypatch.setattr(os, "environ", production_env("setup"))
    marker = secrets.token_urlsafe(32)
    monkeypatch.setattr(Settings, "secret", lambda self, name: marker)
    monkeypatch.setattr(
        Settings, "engine", lambda *a, **kw: pytest.fail("不应连接数据库。", pytrace=False)
    )
    with pytest.raises(ValueError) as caught:
        entrypoint.setup(Settings.load())
    output = capsys.readouterr()
    messages = str(caught.value) + output.out + output.err + caplog.text
    caplog.clear()
    if marker in messages:
        pytest.fail("错误输出包含测试凭据。", pytrace=False)


def test_admin_bootstrap_failure_does_not_echo_driver_error(monkeypatch, capsys, caplog):
    monkeypatch.setattr(os, "environ", production_env("setup"))
    monkeypatch.setattr(sys, "argv", ["production", "setup"])
    marker, runtime = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    monkeypatch.setattr(
        Settings, "secret", lambda self, name: marker if name == "pg_admin" else runtime
    )
    attempted = False

    def fail_before_connection(self, *, admin=False):
        nonlocal attempted
        if not admin:
            pytest.fail("应先核对维护连接。", pytrace=False)
        attempted = True
        raise RuntimeError(marker)

    monkeypatch.setattr(Settings, "engine", fail_before_connection)
    # Catch the raw exception as well so even a regression cannot print its contents.
    with pytest.raises((SystemExit, RuntimeError)) as stopped:
        run_path(str(ROOT / "deploy/production.py"), run_name="__main__")
    output = capsys.readouterr()
    messages = str(stopped.value) + output.out + output.err + caplog.text
    caplog.clear()
    if marker in messages or runtime in messages:
        pytest.fail("维护命令输出包含测试凭据。", pytrace=False)
    if not attempted or not isinstance(stopped.value, SystemExit) or not stopped.value.code:
        pytest.fail("维护命令未安全处理数据库错误。", pytrace=False)


def test_readiness_role_has_only_revision_read_access(settings, admin, entrypoint):
    # The session fixture has already run manage.grant_runtime in skillpath_test.
    engine = settings.engine()
    try:
        with engine.connect() as db:
            assert db.scalar(text("SELECT current_database()")) == "skillpath_test"
            assert (
                db.scalar(text("SELECT version_num FROM public.alembic_version"))
                == entrypoint.revisions().get_current_head()
            )
            assert not db.scalar(
                text("""
                SELECT has_table_privilege(current_user,'public.alembic_version','UPDATE')
                    OR has_table_privilege(current_user,'public.alembic_version','DELETE')
                    OR has_table_privilege(current_user,'public.alembic_version','INSERT')
            """)
            )
            # The production probe must reject even an up-to-date test database.
            assert not entrypoint.ready(db, entrypoint.revisions().get_current_head())
    finally:
        engine.dispose()


def cookie_flags(response, *, deleted=False):
    # Keep the credential itself out of assertion output.
    parts = response.headers.get("set-cookie", "").split(";")
    flags = {piece.strip().lower() for piece in parts[1:]}
    if not parts[0].startswith("__Host-skillpath="):
        pytest.fail("生产 Cookie 名称不符。", pytrace=False)
    assert {"secure", "httponly", "samesite=lax", "path=/"}.issubset(flags)
    assert not any(flag.startswith("domain=") for flag in flags)
    assert ("max-age=0" in flags) == deleted


def test_https_login_origin_cookie_and_internal_probes(
    settings, temporary_learner, entrypoint, monkeypatch, tmp_path
):
    from app.main import create_app

    assert settings.environment == "test" and settings.database == "skillpath_test"
    production = replace(settings, environment="prod", origin=PROD_ORIGIN, directory=tmp_path)
    engine = settings.engine(web=True)
    assert isinstance(engine.pool, QueuePool) and engine.pool.size() == 15

    def test_engine(self, *, web):
        assert web is True
        return engine

    # Keep the real test engine; the synthetic production settings control HTTP behavior only.
    with monkeypatch.context() as isolated:
        isolated.setattr(Settings, "engine", test_engine)
        api = entrypoint.configure_web(create_app(production))
    with TestClient(api, base_url=PROD_ORIGIN) as browser:
        browser.headers.update({"Origin": PROD_ORIGIN, "X-SkillPath-Client": "web"})
        for path in ("/api/v1/docs", "/api/v1/openapi.json", "/redoc", "/docs/oauth2-redirect"):
            response = browser.get(path)
            assert response.status_code == 404
            assert response.headers["content-type"].startswith("application/json")
        assert browser.get("/livez").status_code == 204
        assert browser.get("/readyz").status_code == 503
        assert browser.get(SESSION, headers={"Host": "other.invalid"}).status_code == 400
        rejected = browser.post(
            SESSION, json=temporary_learner.login(), headers={"Origin": settings.origin}
        )
        assert rejected.status_code == 403
        signed = browser.post(SESSION, json=temporary_learner.login())
        assert signed.status_code == 200 and signed.headers["cache-control"] == "no-store"
        cookie_flags(signed)
        assert browser.get(SESSION).status_code == 200
        assert (
            browser.post(
                "/api/v1/me/closure-requests",
                json={"current_password": temporary_learner.password, "confirm": True},
            ).status_code
            == 403
        )
        csrf = {"X-CSRF-Token": signed.json()["data"]["csrf_token"]}
        assert (
            browser.delete(SESSION, headers={**csrf, "Origin": "https://other.invalid"}).status_code
            == 403
        )
        closed = browser.delete(SESSION, headers=csrf)
        assert closed.status_code == 204
        cookie_flags(closed, deleted=True)
        assert browser.get(SESSION).status_code == 401
