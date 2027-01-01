"""Local operator command, never a registration flag or an HTTP permission."""

from uuid import UUID

from sqlalchemy import Connection, text

from app.config import ENVIRONMENTS, Settings
from app.s1 import configure


def _status(db: Connection, uid: int):
    return db.execute(
        text("SELECT write_gate,features,generation FROM s1_rollout WHERE user_id=:uid"),
        {"uid": uid},
    ).one_or_none()


def local_pilot(settings: Settings, operation: str, username: str, confirm: UUID | None) -> str:
    if settings.environment not in {"demo", "test"}:
        raise ValueError("试点演示命令仅限独立 demo 或 test 合成库。")
    project, port = ENVIRONMENTS[settings.environment]
    if settings.database != project.replace("-", "_") or settings.port != port:
        raise ValueError("请核对本机合成库配置。")
    if operation not in {"status", "enroll", "pause", "resume"}:
        raise ValueError("请选择试点操作。")
    if operation != "status" and confirm is None:
        raise ValueError("请先用 status 核对合成学习者，再用 --confirm 指定其公开编号。")
    engine = settings.engine(admin=True)
    try:
        with engine.begin() as db:
            if db.scalar(text("SELECT current_database()")) != settings.database:
                raise ValueError("数据库与当前配置不符。")
            # Lock in the same order as configure and learner writes. Reusing a
            # name after erasure must never authorize the replacement account.
            user = db.execute(
                text("""
                    SELECT id,public_id FROM users
                    WHERE username=:name AND role='learner' AND status='active'
                    FOR NO KEY UPDATE
                """),
                {"name": username},
            ).one_or_none()
            if user is None or (confirm is not None and user.public_id != confirm):
                raise ValueError("请核对合成学习者的用户名、公开编号和启用状态。")
            prior = _status(db, user.id)
            if operation == "enroll":
                if prior is None:
                    configure(db, user.id, write=True)
                elif not prior.write_gate:
                    raise ValueError("已停写。请核对状态后使用 resume 恢复原范围。")
            elif operation in {"pause", "resume"}:
                if prior is None:
                    raise ValueError("尚未加入试点。如需首次开通，请使用 enroll。")
                if prior.write_gate != (operation == "resume"):
                    configure(db, user.id, write=operation == "resume", features=prior.features)
            state = _status(db, user.id)
            result = "未入组"
            if state is not None:
                mode = "可写" if state.write_gate and state.features else "只读"
                result = f"{mode} · 授权 {len(state.features)} 项 · 版本 {state.generation}"
            return f"{settings.database} · {user.public_id} · {result}"
    finally:
        engine.dispose()
