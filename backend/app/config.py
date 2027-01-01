import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from sqlalchemy import URL, Connection, Engine, create_engine, text

ROOT = Path(__file__).resolve().parents[2]
MAX_CALL_TOKENS = 1_000_000
MAX_MONTH_TOKENS = 20_000_000
ENVIRONMENTS = {
    "demo": ("skillpath-demo-v01", 55432),
    "dev": ("skillpath-dev", 55433),
    "test": ("skillpath-test", 55434),
}
PROD_ORIGIN = "https://learn.example.org"
PROD_SECRETS = Path("/run/secrets")


def grant(db: Connection) -> None:
    """Read only the installed revision for the production readiness probes."""
    db.execute(text("GRANT SELECT (version_num) ON public.alembic_version TO skillpath_app"))


@dataclass(frozen=True)
class GoalProvider:
    """One deployment target. A user setting can never redirect its credentials."""

    base_url: str = "https://agi.tongji.edu.cn/v1"
    model: str = "Qwen4-35B-A3B"
    monthly_tokens: int = MAX_MONTH_TOKENS
    max_output_tokens: int = 800

    def __post_init__(self) -> None:
        if not (
            isinstance(self.base_url, str)
            and len(self.base_url) <= 256
            and re.fullmatch(
                r"https://agi\.tongji\.edu\.cn(?::443)?(?:/[A-Za-z0-9_-]+)*/v[1-9][0-9]*/?",
                self.base_url,
            )
            and isinstance(self.model, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", self.model)
            and type(self.monthly_tokens) is int
            and 0 <= self.monthly_tokens <= MAX_MONTH_TOKENS
            and type(self.max_output_tokens) is int
            and 1 <= self.max_output_tokens <= MAX_CALL_TOKENS
        ):
            raise ValueError("请核对同济平台地址、模型名、输出上限和月度额度。")
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @property
    def path(self) -> str:
        return urlsplit(self.base_url).path + "/chat/completions"

    @property
    def scope(self) -> str:
        return f"{self.base_url}|{self.model}"


@dataclass(frozen=True)
class Settings:
    environment: str
    database: str
    port: int
    directory: Path
    origin: str

    @classmethod
    def load(cls) -> "Settings":
        if os.environ.get("APP_ENV") == "prod" or "SP_SERVICE" in os.environ:
            return cls._production()
        filename = os.environ.get("SP_ENV_FILE")
        if not filename:
            raise ValueError("请用 SP_ENV_FILE 指定 ops/prepare.ps1 创建的本机配置。")
        config = dotenv_values(filename, interpolate=False)
        env = config.get("APP_ENV")
        if not env or env not in ENVIRONMENTS:
            raise ValueError("仅支持 dev、test 或 demo 环境。")
        project, port = ENVIRONMENTS[env]
        database = project.replace("-", "_")
        directory = Path.home() / ".skillpath" / project
        origin = "http://127.0.0.1:5173"
        expected = {
            "DB_HOST": "127.0.0.1",
            "DB_PORT": str(port),
            "DB_NAME": database,
            "DB_USER": "skillpath_app",
            "COMPOSE_PROJECT_NAME": project,
            "SITE_ORIGIN": origin,
            "DB_PASSWORD_FILE": (directory / "db_password").as_posix(),
            "PG_ADMIN_FILE": (directory / "pg_admin").as_posix(),
        }
        for key, value in expected.items():
            if config.get(key) != value:
                raise ValueError(f"本机配置 {key} 与 {env} 环境不符。")
        return cls(env, database, port, directory, origin)

    @classmethod
    def _production(cls) -> "Settings":
        # Compose supplies a closed set of non-secret values. Never mix in local dotenv files,
        # libpq connection overrides, credentials in the environment or demo provider switches.
        service = os.environ.get("SP_SERVICE")
        if service not in {"setup", "web", "worker"}:
            raise ValueError("生产服务身份不符。")
        expected = {
            "APP_ENV": "prod",
            "COMPOSE_PROJECT_NAME": "skillpath-prod",
            "SITE_ORIGIN": PROD_ORIGIN,
            "DB_HOST": "db",
            "DB_PORT": "5432",
            "DB_NAME": "skillpath_prod",
            "DB_USER": "skillpath_app",
            "DB_PASSWORD_FILE": "/run/secrets/db_password",
            "SP_SERVICE": service,
            "AI_MODE": "rules",
        }
        if service == "setup":
            expected["PG_ADMIN_FILE"] = "/run/secrets/pg_admin"
        if any(os.environ.get(k) != v for k, v in expected.items()) or any(
            k not in expected
            and k.startswith(("SP_", "PG", "POSTGRES_", "DB_", "DATABASE_", "AI_"))
            for k in os.environ
        ):
            raise ValueError("生产配置不符，请检查项目、站点、数据库和凭据挂载。")
        return cls("prod", "skillpath_prod", 5432, PROD_SECRETS, PROD_ORIGIN)

    @property
    def cookie_name(self) -> str:
        return "__Host-skillpath" if self.environment == "prod" else f"skillpath_{self.environment}"

    def goal_provider(self) -> GoalProvider:
        path = self.directory / "goal_provider.json"
        if self.environment != "demo" or not path.exists():
            return GoalProvider()
        try:
            if path.is_symlink() or path.stat().st_size > 2048:
                raise ValueError
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            required = {"base_url", "model"}
            if not isinstance(config, dict) or not (
                required <= set(config) <= required | {"monthly_tokens", "max_output_tokens"}
            ):
                raise ValueError
            return GoalProvider(**config)
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        raise ValueError("请核对受保护的目标解析配置。")

    def secret(self, name: str) -> str:
        if self.environment == "prod":
            if self != self._production() or not (
                name == "db_password"
                or (name == "pg_admin" and os.environ["SP_SERVICE"] == "setup")
            ):
                raise ValueError("该服务无权读取此凭据。")
            path = self.directory / name
            try:
                info = path.stat(follow_symlinks=False)
                if (
                    self.directory.is_symlink()
                    or not stat.S_ISREG(info.st_mode)
                    or info.st_mode & 0o037
                    or not 16 <= info.st_size <= 4096
                ):
                    raise ValueError
                value = path.read_bytes().removesuffix(b"\n")
                if not re.fullmatch(rb"[!-~]{16,4095}", value):
                    raise ValueError
                return value.decode("ascii")
            except (OSError, ValueError):
                raise ValueError("生产凭据缺失、权限或格式不符。") from None
        value = (self.directory / name).read_text(encoding="utf-8-sig").strip()
        if len(value) < 16:
            raise ValueError(f"本机凭据文件 {name} 不完整。")
        return value

    def engine(self, *, admin: bool = False, web: bool = False) -> Engine:
        url = URL.create(
            "postgresql+psycopg",
            username="postgres" if admin else "skillpath_app",
            password=self.secret("pg_admin" if admin else "db_password"),
            host="db" if self.environment == "prod" else "127.0.0.1",
            port=self.port,
            database=self.database,
        )
        # Reuse burst connections between requests without raising the Web limit of 15.
        pool = {"pool_size": 15, "max_overflow": 0} if web else {}
        return create_engine(
            url,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={"connect_timeout": 4},
            **pool,
        )
