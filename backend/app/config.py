import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, Engine, create_engine

ROOT = Path(__file__).resolve().parents[2]
ENVIRONMENTS = {
    "demo": ("skillpath-demo-v01", 55432),
    "dev": ("skillpath-dev", 55433),
    "test": ("skillpath-test", 55434),
}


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

    def secret(self, name: str) -> str:
        value = (self.directory / name).read_text(encoding="utf-8").strip()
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
