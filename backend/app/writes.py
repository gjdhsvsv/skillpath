"""One key per user and command. Store result identifiers, never personal request bodies."""

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request, Response
from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.http import Problem


def fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


@dataclass
class Write:
    db: Connection
    uid: int
    operation: str
    key: UUID
    tag: str
    replay: str | None

    def remember(self, result_ref: str) -> None:
        # A restore can wait for a session holding the account lock. Its
        # transaction start (now()) would backdate the change to before that session.
        self.db.execute(
            text("""
            INSERT INTO request_keys (user_id, operation, request_id, input_tag, result_ref, created_at)
            VALUES (:uid, :operation, :key, :tag, :ref, clock_timestamp())
        """),
            {
                "uid": self.uid,
                "operation": self.operation,
                "key": self.key,
                "tag": self.tag,
                "ref": result_ref,
            },
        )


def begin_write(
    request: Request, response: Response, db: Connection, uid: int, body: BaseModel | None = None
) -> Write:
    try:
        key = UUID(request.headers.get("idempotency-key", ""))
    except ValueError:
        raise Problem(400, "IDEMPOTENCY_KEY_REQUIRED", "请提供有效的请求标识。") from None
    operation = f"{request.method} {request.url.path}"
    tag = fingerprint(
        [
            body.model_dump(mode="json", exclude_unset=True) if body else None,
            request.headers.get("if-match"),
            request.headers.get("if-none-match"),
        ]
    )
    if not db.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": f"{uid} {operation} {key}"},
    ):
        raise Problem(409, "REQUEST_IN_PROGRESS", "操作正在处理，请稍后核对。", retry_after=1)
    row = db.execute(
        text("""
        SELECT input_tag, result_ref FROM request_keys
         WHERE user_id=:uid AND operation=:operation AND request_id=:key
    """),
        {"uid": uid, "operation": operation, "key": key},
    ).one_or_none()
    if row and row.input_tag != tag:
        raise Problem(409, "IDEMPOTENCY_MISMATCH", "该请求标识已用于其他内容。")
    if row:
        response.headers["Idempotency-Replayed"] = "true"
    return Write(db, uid, operation, key, tag, row.result_ref if row else None)


def check_version(request: Request, etag: str | None, *, allow_create: bool = False) -> None:
    match = request.headers.get("if-match")
    create = request.headers.get("if-none-match")
    if not (match or create):
        raise Problem(428, "PRECONDITION_REQUIRED", "请先读取当前版本。")
    if match and not create and match == etag:
        return
    if allow_create and not match and create == "*" and etag is None:
        return
    raise Problem(412, "VERSION_MISMATCH", "另一个窗口已修改此内容，请核对最新版本。")
