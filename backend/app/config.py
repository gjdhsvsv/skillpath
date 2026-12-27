import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from sqlalchemy import URL, Engine, create_engine

ROOT = Path(__file__).resolve().parents[2]
MAX_MONTH_TOKENS = 20_000_000
ENVIRONMENTS = {
    "demo": ("skillpath-demo-v01", 55432),
    "dev": ("skillpath-dev", 55433),
    "test": ("skillpath-test", 55434),
}


@dataclass(frozen=True)
class GoalProvider:
    """One deployment target. A user setting can never redirect its credentials."""

    base_url: str = "https://agi.tongji.edu.cn/v1"
    model: str = "Qwen4-35B-A3B"
    monthly_tokens: int = MAX_MONTH_TOKENS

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
        ):
            raise ValueError("请核对同济平台地址、模型名和月度额度。")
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

    def goal_provider(self) -> GoalProvider:
        path = self.directory / "goal_provider.json"
        if self.environment != "demo" or not path.exists():
            return GoalProvider()
        try:
            if path.is_symlink() or path.stat().st_size > 2048:
                raise ValueError
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(config, dict) or set(config) not in (
                {"base_url", "model"},
                {"base_url", "model", "monthly_tokens"},
            ):
                raise ValueError
            return GoalProvider(**config)
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        raise ValueError("请核对受保护的目标解析配置。")

    def secret(self, name: str) -> str:
        value = (self.directory / name).read_text(encoding="utf-8-sig").strip()
        if len(value) < 16:
            raise ValueError(f"本机凭据文件 {name} 不完整。")
        return value

    def engine(self, *, admin: bool = False) -> Engine:
        url = URL.create(
            "postgresql+psycopg",
            username="postgres" if admin else "skillpath_app",
            password=self.secret("pg_admin" if admin else "db_password"),
            host="127.0.0.1",
            port=self.port,
            database=self.database,
        )
        return create_engine(
            url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 4}
        )
