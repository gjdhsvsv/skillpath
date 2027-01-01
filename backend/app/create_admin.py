"""Interactive, local bootstrap for the first administrator only."""

import sys
import warnings
from getpass import GetPassWarning, getpass

from pydantic import ValidationError
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from app.accounts import CreateAccount, new_password_hash
from app.config import Settings
from app.http import Problem


def insert_first_admin(db: Connection, username: str, digest: str) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(71810401)"))
    if db.scalar(text("SELECT EXISTS(SELECT FROM users WHERE role='admin')")):
        raise ValueError("系统已有管理员。")
    uid = db.scalar(
        text("""
        INSERT INTO users(username,password_hash,role) VALUES(:username,:digest,'admin')
        ON CONFLICT DO NOTHING RETURNING id
    """),
        {"username": username, "digest": digest},
    )
    if not uid:
        raise ValueError("账号名不可用。")
    db.execute(text("INSERT INTO planning_state(user_id) VALUES(:uid)"), {"uid": uid})


def main() -> None:
    if len(sys.argv) != 1 or not sys.stdin.isatty():
        raise SystemExit("请在本机交互终端运行 python -m app.create_admin，不要传入凭据。")
    try:
        settings = Settings.load()
        print(f"当前环境为 {settings.environment}，仅可创建首个管理员。")
        name = input("管理员用户名 › ")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            form = CreateAccount.model_validate(
                {"username": name, "initial_password": getpass("密码（8～256 位）› ")}
            )
            if form.initial_password.get_secret_value() != getpass("再次输入密码 › "):
                raise SystemExit("两次输入不一致。")
        digest = new_password_hash(form.initial_password)
        engine = settings.engine(admin=True)
        try:
            with engine.begin() as db:
                if db.scalar(text("SELECT current_database()")) != settings.database:
                    raise SystemExit("数据库与当前配置不符。")
                insert_first_admin(db, form.username, digest)
        finally:
            engine.dispose()
    except (ValidationError, Problem):
        raise SystemExit("请检查用户名和密码格式。") from None
    except (EOFError, KeyboardInterrupt, GetPassWarning):
        raise SystemExit("已取消，请使用支持隐藏输入的本机终端。") from None
    except (OSError, SQLAlchemyError, ValueError):
        raise SystemExit("未创建账号。请核对环境、迁移、重名或已有管理员。") from None
    print("管理员已创建，请从登录页登录。")


if __name__ == "__main__":
    main()
