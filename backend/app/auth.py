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
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=256, repr=False)


class Account(BaseModel):
    id: UUID
    username: str
    role: Literal["learner", "admin"]


class SessionInfo(BaseModel):
    account: Account
    csrf_token: str = Field(repr=False)
    learning_mode: dict | None = None


@dataclass(frozen=True)
class Identity:
    user_id: int
    session_id: int
    session: SessionInfo


class LoginLimit:
    """Separate bounded windows for the local single-process login and recovery flows."""

    def __init__(self) -> None:
        self.window: deque[float] = deque()
        self.windows: dict[str, deque[float]] = {"login": self.window}
        self.lock = Lock()

    def check(self, kind: str = "login") -> None:
        with self.lock:
            window = self.windows.setdefault(kind, deque())
            now = monotonic()
            while window and now - window[0] >= 60:
                window.popleft()
            if len(window) >= 20:
                retry = max(1, int(61 + window[0] - now))
                action = "登录" if kind == "login" else "操作"
                raise Problem(
                    429, "RATE_LIMITED", f"{action}尝试过多，请在 {retry} 秒后重试。", retry
                )
            window.append(now)


def check_source(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        try:
            ref = urlsplit(request.headers.get("referer", ""))
            origin = f"{ref.scheme}://{ref.netloc}"
        except ValueError:
            origin = ""
    if origin != request.app.state.settings.origin:
        message = (
            "请从 SkillPath 站点页面操作。"
            if request.app.state.settings.environment == "prod"
            else "请从本机 SkillPath 页面操作。"
        )
        raise Problem(403, "FORBIDDEN", message)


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
         WHERE s.token_hash = :digest AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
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


def require_admin(current: Current) -> Identity:
    if current.session.account.role != "admin":
        raise Problem(403, "FORBIDDEN", "此操作需要管理员权限。")
    return current


Admin = Annotated[Identity, Depends(require_admin, scope="function")]


def lock_current(db: Connection, request: Request, current: Identity) -> None:
    """Serialize account changes, then recheck the cookie after any lock wait."""
    db.execute(
        text("SELECT id FROM users WHERE id=:uid FOR NO KEY UPDATE"), {"uid": current.user_id}
    )
    if require_identity(request, db) != current:
        raise Problem(401, "SESSION_EXPIRED", "请重新登录。")


def password_matches(digest: str, password: SecretStr) -> bool:
    try:
        return hasher.verify(digest, password.get_secret_value())
    except VerifyMismatchError:
        return False


def verify_password(db: Connection, uid: int, password: SecretStr) -> None:
    digest = db.scalar(
        text("SELECT password_hash FROM users WHERE id=:uid AND status='active'"), {"uid": uid}
    )
    if not password_matches(digest or DUMMY_HASH, password) or not digest:
        raise Problem(403, "FORBIDDEN", "当前密码不正确。")


def check_anonymous(request: Request, db: Connection, kind: str) -> None:
    check_source(request)
    if request.headers.get("x-skillpath-client") != "web":
        raise Problem(403, "FORBIDDEN", "请使用 SkillPath 网页登录。")
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        raise Problem(400, "INVALID_REQUEST", "请使用 JSON 请求。")
    request.app.state.login_limit.check(kind)
    cookie = request.app.state.cookie
    if find_identity(db, request.cookies.get(cookie, "")):
        raise Problem(409, "STATE_CONFLICT", "当前浏览器已登录，请刷新或先退出。")


@router.post("/session", response_model_exclude_none=True)
def login(body: Login, request: Request, response: Response, db: Database) -> Result[SessionInfo]:
    check_anonymous(request, db, "login")
    cookie = request.app.state.cookie
    row = db.execute(
        text("""
        SELECT id, public_id, username, password_hash, role, status, session_epoch
          FROM users WHERE lower(username) = lower(:username)
    """),
        {"username": body.username.strip()},
    ).one_or_none()
    ok = password_matches(row.password_hash if row else DUMMY_HASH, body.password)
    if not ok or row is None or row.status != "active":
        raise Problem(401, "AUTH_REQUIRED", "用户名或密码不正确。")

    if not db.scalar(
        text("""SELECT id FROM users WHERE id=:uid AND status='active'
                AND session_epoch=:epoch FOR SHARE"""),
        {"uid": row.id, "epoch": row.session_epoch},
    ):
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
        cookie,
        raw,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=SESSION_SECONDS,
        secure=request.app.state.settings.environment == "prod",
    )
    account = Account(id=row.public_id, username=row.username, role=row.role)
    from app.s1 import mode

    return Result(
        data=SessionInfo(
            account=account, csrf_token=csrf_token(raw), learning_mode=mode(db, row.id)
        ),
        trace_id=request.state.trace_id,
    )


@router.get("/session", response_model_exclude_none=True)
def session(request: Request, current: Current, db: Database) -> Result[SessionInfo]:
    from app.s1 import mode

    current.session.learning_mode = mode(db, current.user_id)
    return Result(data=current.session, trace_id=request.state.trace_id)


def clear_cookie(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    response.delete_cookie(
        request.app.state.cookie,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.environment == "prod",
    )


@router.delete("/session", status_code=204)
def logout(request: Request, current: Current, db: Database, response: Response) -> None:
    db.execute(
        text("UPDATE login_sessions SET revoked_at = now() WHERE id = :id"),
        {"id": current.session_id},
    )
    clear_cookie(request, response)
