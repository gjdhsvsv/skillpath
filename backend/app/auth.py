import hashlib
import hmac
import secrets
from collections import deque
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import Connection, text

from app.http import Database, Problem, Result

router = APIRouter(prefix="/auth")
hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(secrets.token_urlsafe())
SESSION_SECONDS = 7 * 24 * 3600


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=256)


class Account(BaseModel):
    id: UUID
    username: str
    role: Literal["learner", "admin"]


class SessionInfo(BaseModel):
    account: Account
    csrf_token: str


@dataclass(frozen=True)
class Identity:
    user_id: int
    session_id: int
    session: SessionInfo


class LoginLimit:
    """One bounded window for the local single-process demo."""

    def __init__(self) -> None:
        self.window: deque[float] = deque()
        self.lock = Lock()

    def check(self) -> None:
        with self.lock:
            now = monotonic()
            while self.window and now - self.window[0] >= 60:
                self.window.popleft()
            if len(self.window) >= 20:
                retry = max(1, int(61 + self.window[0] - now))
                raise Problem(429, "RATE_LIMITED", f"登录尝试过多，请在 {retry} 秒后重试。", retry)
            self.window.append(now)


def check_source(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        try:
            ref = urlsplit(request.headers.get("referer", ""))
            origin = f"{ref.scheme}://{ref.netloc}"
        except ValueError:
            origin = ""
    if origin != request.app.state.settings.origin:
        raise Problem(403, "FORBIDDEN", "请从本机 SkillPath 页面操作。")


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def csrf_token(raw: str) -> str:
    return hmac.digest(raw.encode(), b"skillpath:csrf:v1", "sha256").hex()


def find_identity(db: Connection, raw: str) -> Identity | None:
    if not raw:
        return None
    row = db.execute(
        text("""
        SELECT u.id AS user_id, u.public_id, u.username, u.role, s.id AS session_id
          FROM login_sessions s JOIN users u ON u.id = s.user_id
         WHERE s.token_hash = :digest AND s.revoked_at IS NULL AND s.expires_at > now()
           AND u.status = 'active' AND u.session_epoch = s.epoch
    """),
        {"digest": token_hash(raw)},
    ).one_or_none()
    if row is None:
        return None
    account = Account(id=row.public_id, username=row.username, role=row.role)
    return Identity(
        row.user_id, row.session_id, SessionInfo(account=account, csrf_token=csrf_token(raw))
    )


def require_identity(request: Request, db: Database) -> Identity:
    raw = request.cookies.get(request.app.state.cookie, "")
    current = find_identity(db, raw)
    if current is None:
        raise Problem(401, "SESSION_EXPIRED" if raw else "AUTH_REQUIRED", "请重新登录。")
    write = request.method not in {"GET", "HEAD"}
    if write:
        check_source(request)
    # An already-open page can be using a cookie replaced by a different tab.
    if write or "x-csrf-token" in request.headers:
        supplied = request.headers.get("x-csrf-token", "").encode()
        if not hmac.compare_digest(current.session.csrf_token.encode(), supplied):
            raise Problem(403, "CSRF_INVALID", "登录状态已变化，请刷新页面。")
    return current


Current = Annotated[Identity, Depends(require_identity, scope="function")]


@router.post("/session")
def login(body: Login, request: Request, response: Response, db: Database) -> Result[SessionInfo]:
    check_source(request)
    if request.headers.get("x-skillpath-client") != "web":
        raise Problem(403, "FORBIDDEN", "请使用 SkillPath 网页登录。")
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        raise Problem(400, "INVALID_REQUEST", "请使用 JSON 请求。")
    request.app.state.login_limit.check()
    cookie = request.app.state.cookie
    if find_identity(db, request.cookies.get(cookie, "")):
        raise Problem(409, "STATE_CONFLICT", "当前浏览器已登录，请刷新或先退出。")
    row = db.execute(
        text("""
        SELECT id, public_id, username, password_hash, role, status, session_epoch
          FROM users WHERE lower(username) = lower(:username)
    """),
        {"username": body.username.strip()},
    ).one_or_none()
    try:
        ok = hasher.verify(
            row.password_hash if row else DUMMY_HASH, body.password.get_secret_value()
        )
    except VerifyMismatchError:
        ok = False
    if not ok or row is None or row.status != "active":
        raise Problem(401, "AUTH_REQUIRED", "用户名或密码不正确。")

    raw = secrets.token_urlsafe(32)
    db.execute(
        text("""
        INSERT INTO login_sessions (user_id, token_hash, epoch, expires_at)
        VALUES (:uid, :digest, :epoch, now() + make_interval(secs => :seconds))
    """),
        {
            "uid": row.id,
            "digest": token_hash(raw),
            "epoch": row.session_epoch,
            "seconds": SESSION_SECONDS,
        },
    )
    response.set_cookie(
        cookie, raw, httponly=True, samesite="lax", path="/", max_age=SESSION_SECONDS
    )
    account = Account(id=row.public_id, username=row.username, role=row.role)
    return Result(
        data=SessionInfo(account=account, csrf_token=csrf_token(raw)),
        trace_id=request.state.trace_id,
    )


@router.get("/session")
def session(request: Request, current: Current) -> Result[SessionInfo]:
    return Result(data=current.session, trace_id=request.state.trace_id)


@router.delete("/session", status_code=204)
def logout(request: Request, current: Current, db: Database, response: Response) -> None:
    db.execute(
        text("UPDATE login_sessions SET revoked_at = now() WHERE id = :id"),
        {"id": current.session_id},
    )
    response.delete_cookie(request.app.state.cookie, path="/", httponly=True, samesite="lax")
