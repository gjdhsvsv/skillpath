"""Container-only entry points. Keep local startup and sample handling independent."""

import sys
import time
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Response
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

# isort: split
from app.config import PROD_ORIGIN, ROOT, Settings

HOST = urlsplit(PROD_ORIGIN).hostname
POLL = Path("/tmp/worker-poll")


def revisions() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "backend/alembic.ini")))


def ready(db: Connection, head: str | None) -> bool:
    # No private rows or queue payloads are returned, even with a non-empty database.
    db.execute(
        text("""
        SELECT u.id,s.id,r.id,d.id FROM users u, login_sessions s, review_jobs r, service_drafts d
        WHERE false
    """)
    )
    return bool(
        head
        and db.scalar(
            text("""
        SELECT current_database()='skillpath_prod' AND current_user='skillpath_app'
          AND (SELECT version_num FROM public.alembic_version)=:expected
          AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
          AND NOT has_schema_privilege(current_user,'public','CREATE')
          AND NOT has_column_privilege(current_user,'users','role','UPDATE')
          AND NOT has_column_privilege(current_user,'users','role','INSERT')
        FROM pg_roles WHERE rolname=current_user
    """),
            {"expected": head},
        )
    )


def check_database(engine: Engine, head: str | None) -> bool:
    try:
        with engine.connect() as db:
            return ready(db, head)
    except SQLAlchemyError:
        return False


def setup(settings: Settings) -> None:
    from app.manage import bootstrap

    if settings.secret("pg_admin") == settings.secret("db_password"):
        raise ValueError("维护与运行凭据必须独立。")
    scripts = revisions()
    owner = settings.engine(admin=True)
    try:
        with owner.begin() as db:
            if db.scalar(text("SELECT current_database()")) != settings.database:
                raise ValueError
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(71810403)")):
                raise ValueError
            if db.scalar(text("SELECT to_regclass('public.alembic_version')")):
                installed = db.execute(
                    text("SELECT version_num FROM public.alembic_version")
                ).scalar_one()
                if installed not in {r.revision for r in scripts.walk_revisions()}:
                    raise ValueError
            elif db.scalar(
                text("SELECT EXISTS (SELECT FROM pg_tables WHERE schemaname='public')")
            ):
                raise ValueError
            # bootstrap owns the migration transaction, application grants and catalog receipt.
            bootstrap(settings)
    finally:
        owner.dispose()
    engine = settings.engine()
    try:
        if not check_database(engine, scripts.get_current_head()):
            raise ValueError
    finally:
        engine.dispose()
    print("生产候选的迁移版本及运行权限已核对。")


def web() -> FastAPI:
    from app.main import app

    return configure_web(app)


def configure_web(app: FastAPI) -> FastAPI:
    settings: Settings = app.state.settings
    if settings.environment != "prod" or not HOST:
        raise ValueError("需要生产站点配置。")
    app.router.redirect_slashes = False
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST], www_redirect=False)
    head = revisions().get_current_head()

    @app.get("/livez", include_in_schema=False)
    def live() -> Response:
        return Response(status_code=204)

    @app.get("/readyz", include_in_schema=False)
    def health() -> Response:
        return Response(
            status_code=204 if check_database(app.state.engine, head) else 503
        )

    return app


def main() -> None:
    settings = Settings.load()
    if settings.environment != "prod":
        raise ValueError
    match sys.argv[1:]:
        case ["setup"]:
            setup(settings)
        case ["check-web"]:
            connection = HTTPConnection("127.0.0.1", 8000, timeout=4)
            try:
                connection.request("GET", "/readyz", headers={"Host": HOST or ""})
                if connection.getresponse().status != 204:
                    raise ValueError
            finally:
                connection.close()
        case ["check-worker"]:
            if not 0 <= time.time() - POLL.stat().st_mtime <= 75:
                raise ValueError
            engine = settings.engine()
            try:
                if not check_database(engine, revisions().get_current_head()):
                    raise ValueError
            finally:
                engine.dispose()
        case _:
            raise ValueError


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - CLI failures may expose credentials in driver messages.
        raise SystemExit(
            "生产候选检查失败，请核对配置、依赖、版本和运行权限。"
        ) from None
