"""Account lifecycle. All web-created accounts use the database learner default."""

import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
)
from sqlalchemy import Connection, text

from app import profile
from app.auth import (
    DUMMY_HASH,
    Account,
    Admin,
    Current,
    Login,
    check_anonymous,
    clear_cookie,
    hasher,
    lock_current,
    password_matches,
    token_hash,
    verify_password,
)
from app.http import Database, Problem, Result
from app.service_policy import change_permissions
from app.writes import begin_write, check_version

router = APIRouter()
router.include_router(profile.router)


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT INSERT (username,password_hash,invited_by_code),
            UPDATE (password_hash,status,session_epoch,version,closing_at,allow_group_stats,group_rev)
            ON users TO skillpath_app;
        GRANT INSERT (user_id) ON planning_state TO skillpath_app;
        GRANT SELECT, INSERT (issuer_id,code_hash,max_uses,expires_at),
            UPDATE (used_count,revoked_at) ON invite_codes TO skillpath_app;
        GRANT SELECT, INSERT (request_id,user_id) ON registration_requests TO skillpath_app;
        GRANT INSERT (actor_id,target_id,invitation_id,plan_id,action,trace_id) ON account_events TO skillpath_app;
        GRANT SELECT, INSERT (user_id,manual,disabled_inferences),
            UPDATE (manual,disabled_inferences,version) ON learner_profiles TO skillpath_app;
        GRANT SELECT, DELETE, INSERT (user_id,preference_key,source,proposed_value,basis,scope),
            UPDATE (state,proposed_value,version,decided_at) ON profile_suggestions TO skillpath_app;
    """)
    )


Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\s\p{C}]+$"),
]
NewPassword = Annotated[SecretStr, Field(min_length=8, max_length=256, repr=False, exclude=True)]
CurrentPassword = Annotated[
    SecretStr, Field(min_length=1, max_length=256, repr=False, exclude=True)
]
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Size = Annotated[int, Query(ge=1, le=100)]
Status = Literal["active", "disabled", "closing"]
InviteState = Literal["active", "revoked", "expired", "exhausted"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Confirm(Input):
    confirm: StrictBool = Field(json_schema_extra={"const": True})


class Registration(Input):
    username: Username
    password: NewPassword
    invite_code: SecretStr = Field(min_length=1, max_length=128, repr=False, exclude=True)


class ChangePassword(Input):
    current_password: CurrentPassword
    new_password: NewPassword


class CreateAccount(Input):
    username: Username
    initial_password: NewPassword


class ChangeStatus(Input):
    status: Literal["active", "disabled"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ResetPassword(ChangePassword):
    version: int = Field(strict=True, gt=0)
    identity_verified: StrictBool


class AccountState(Account):
    status: Status
    version: int


class Issue(Input):
    max_uses: int = Field(strict=True, gt=0, le=2_147_483_647)
    expires_at: AwareDatetime


class Invitation(BaseModel):
    id: UUID
    max_uses: int
    used_count: int
    expires_at: datetime
    state: InviteState


class Issued(BaseModel):
    id: UUID
    state: InviteState
    invite_code: str | None = Field(default=None, repr=False)


class GroupChoice(Input):
    allowed: StrictBool


class GroupConsent(GroupChoice):
    version: int


class Close(Confirm):
    current_password: CurrentPassword


class Reverse(Login, Confirm):
    pass


class Closure(BaseModel):
    requested_at: datetime
    due_at: datetime


def audit(
    db: Connection,
    request: Request,
    actor: int,
    action: str,
    *,
    target: int | None = None,
    invitation: UUID | None = None,
    plan: UUID | None = None,
) -> None:
    db.execute(
        text("""
        INSERT INTO account_events(actor_id,target_id,invitation_id,plan_id,action,trace_id)
        VALUES(:actor,:target,:invitation,:plan,:action,:trace)
    """),
        {
            "actor": actor,
            "target": target,
            "invitation": invitation,
            "plan": plan,
            "action": action,
            "trace": UUID(request.state.trace_id),
        },
    )


def missing() -> Problem:
    return Problem(404, "NOT_FOUND", "未找到可管理的对象。")


def mismatch() -> Problem:
    return Problem(409, "IDEMPOTENCY_MISMATCH", "请求标识已使用，请核对原操作。")


def require_confirmed(value: bool) -> None:
    if not value:
        raise Problem(422, "VALIDATION_FAILED", "请明确确认此操作。")


def new_password_hash(password: SecretStr) -> str:
    secret = password.get_secret_value()
    if not secret.strip():
        raise Problem(422, "VALIDATION_FAILED", "密码不能只包含空白字符。")
    return hasher.hash(secret)


def create_learner(
    db: Connection, username: str, digest: str, invitation: UUID | None = None
) -> tuple[int, Account]:
    row = db.execute(
        text("""
        INSERT INTO users(username,password_hash,invited_by_code) VALUES(:name,:digest,:code)
        ON CONFLICT DO NOTHING RETURNING id,public_id,username,role
    """),
        {"name": username, "digest": digest, "code": invitation},
    ).one_or_none()
    if row is None:
        raise Problem(409, "STATE_CONFLICT", "用户名不可用，请换一个。")
    db.execute(text("INSERT INTO planning_state(user_id) VALUES(:uid)"), {"uid": row.id})
    return row.id, Account(id=row.public_id, username=row.username, role=row.role)


@router.post("/auth/registrations", status_code=201)
def register(
    body: Registration, request: Request, response: Response, db: Database
) -> Result[Account]:
    check_anonymous(request, db, "register")
    try:
        key = UUID(request.headers.get("idempotency-key", ""))
    except ValueError:
        raise Problem(400, "IDEMPOTENCY_KEY_REQUIRED", "请提供有效的请求标识。") from None
    if not db.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:scope,0))"),
        {"scope": f"register {key}"},
    ):
        raise Problem(409, "REQUEST_IN_PROGRESS", "正在处理注册，请稍后重试。", retry_after=1)
    code_hash = token_hash(body.invite_code.get_secret_value().strip())
    prior = db.execute(
        text("""
        SELECT u.public_id,u.username,u.password_hash,u.status,u.version,c.code_hash
        FROM registration_requests r JOIN users u ON u.id=r.user_id
        JOIN invite_codes c ON c.id=u.invited_by_code
        WHERE r.request_id=:key AND u.role='learner'
    """),
        {"key": key},
    ).one_or_none()
    if prior:
        if (
            prior.status != "active"
            or prior.version != 1
            or prior.username != body.username
            or prior.code_hash != code_hash
            or not password_matches(prior.password_hash, body.password)
        ):
            raise mismatch()
        response.headers["Idempotency-Replayed"] = "true"
        return Result(
            data=Account(id=prior.public_id, username=prior.username, role="learner"),
            trace_id=request.state.trace_id,
        )
    digest = new_password_hash(body.password)
    invitation = db.scalar(
        text("""
        UPDATE invite_codes SET used_count=used_count+1
        WHERE code_hash=:digest AND revoked_at IS NULL AND used_count<max_uses
          AND expires_at>clock_timestamp() RETURNING id
    """),
        {"digest": code_hash},
    )
    if not invitation:
        raise Problem(422, "INVITATION_INVALID", "邀请码无效、已过期或名额已用完。")
    uid, account = create_learner(db, body.username, digest, invitation)
    db.execute(
        text("INSERT INTO registration_requests(request_id,user_id) VALUES(:key,:uid)"),
        {"key": key, "uid": uid},
    )
    audit(db, request, uid, "register", invitation=invitation)
    return Result(data=account, trace_id=request.state.trace_id)


INVITATIONS = """
    SELECT id,max_uses,used_count,expires_at,created_at,
           CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
                WHEN expires_at<=clock_timestamp() THEN 'expired'
                WHEN used_count>=max_uses THEN 'exhausted' ELSE 'active' END AS state
    FROM invite_codes
"""


@router.get("/admin/invitations")
def invitations(
    request: Request,
    admin: Admin,
    db: Database,
    state: InviteState | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> Result[list[Invitation]]:
    rows = db.execute(
        text(f"""
        SELECT * FROM ({INVITATIONS}) invites WHERE (:state='' OR state=:state)
        ORDER BY created_at DESC,id LIMIT :size OFFSET :skip
    """),
        {"state": state or "", "size": page_size, "skip": (page - 1) * page_size},
    )
    return Result(
        data=[Invitation.model_validate(row) for row in rows.mappings()],
        trace_id=request.state.trace_id,
    )


@router.post("/admin/invitations", status_code=201, response_model_exclude_none=True)
def issue(
    body: Issue, request: Request, response: Response, admin: Admin, db: Database
) -> Result[Issued]:
    lock_current(db, request, admin)
    write = begin_write(request, response, db, admin.user_id, body)
    if write.replay:
        row = db.execute(
            text(INVITATIONS + " WHERE id=:id"), {"id": UUID(write.replay)}
        ).one_or_none()
        if not row:
            raise missing()
        return Result(data=Issued(id=row.id, state=row.state), trace_id=request.state.trace_id)
    code = secrets.token_urlsafe(24)
    invitation = db.scalar(
        text("""
        INSERT INTO invite_codes(issuer_id,code_hash,max_uses,expires_at)
        SELECT :uid,:digest,:uses,:expiry WHERE :expiry>clock_timestamp() RETURNING id
    """),
        {
            "uid": admin.user_id,
            "digest": token_hash(code),
            "uses": body.max_uses,
            "expiry": body.expires_at,
        },
    )
    if not invitation:
        raise Problem(422, "VALIDATION_FAILED", "请选择将来的过期时间。")
    audit(db, request, admin.user_id, "issue", invitation=invitation)
    write.remember(str(invitation))
    return Result(
        data=Issued(id=invitation, state="active", invite_code=code),
        trace_id=request.state.trace_id,
    )


@router.post("/admin/invitations/{invitation_id}/revocations", status_code=204)
def revoke(
    invitation_id: UUID,
    body: Confirm,
    request: Request,
    response: Response,
    admin: Admin,
    db: Database,
) -> None:
    require_confirmed(body.confirm)
    lock_current(db, request, admin)
    write = begin_write(request, response, db, admin.user_id, body)
    if write.replay:
        return
    row = db.execute(
        text("SELECT revoked_at FROM invite_codes WHERE id=:id FOR UPDATE"), {"id": invitation_id}
    ).one_or_none()
    if not row:
        raise missing()
    if row.revoked_at is None:
        db.execute(
            text("UPDATE invite_codes SET revoked_at=clock_timestamp() WHERE id=:id"),
            {"id": invitation_id},
        )
        audit(db, request, admin.user_id, "revoke", invitation=invitation_id)
    write.remember(str(invitation_id))


def account_tag(value: AccountState) -> str:
    return f'"account-{value.id}-{value.version}"'


def managed(db: Connection, account_id: UUID, *, lock: bool = False) -> tuple[int, AccountState]:
    row = (
        db.execute(
            text(
                """
        SELECT id AS uid,public_id AS id,username,status,role,version FROM users
         WHERE public_id=:id AND role='learner'
    """
                + (" FOR NO KEY UPDATE" if lock else "")
            ),
            {"id": account_id},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise missing()
    return row["uid"], AccountState.model_validate(row)


@router.get("/admin/accounts")
def accounts(
    request: Request,
    db: Database,
    admin: Admin,
    status: Status | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> Result[list[AccountState]]:
    rows = db.execute(
        text("""
        SELECT public_id AS id,username,status,role,version FROM users
        WHERE role='learner' AND (:state='' OR status=:state)
        ORDER BY users.id DESC LIMIT :size OFFSET :skip
    """),
        {"state": status or "", "size": page_size, "skip": (page - 1) * page_size},
    )
    return Result(
        data=[AccountState.model_validate(row) for row in rows.mappings()],
        trace_id=request.state.trace_id,
    )


@router.get("/admin/accounts/{account_id}")
def account_detail(
    account_id: UUID, request: Request, response: Response, admin: Admin, db: Database
) -> Result[AccountState]:
    _, account = managed(db, account_id)
    response.headers["ETag"] = account_tag(account)
    return Result(data=account, trace_id=request.state.trace_id)


@router.post("/admin/accounts", status_code=201)
def provision(
    body: CreateAccount, request: Request, response: Response, admin: Admin, db: Database
) -> Result[Account]:
    lock_current(db, request, admin)
    write = begin_write(request, response, db, admin.user_id, body)
    if write.replay:
        uid, account = managed(db, UUID(write.replay))
        digest = db.scalar(text("SELECT password_hash FROM users WHERE id=:uid"), {"uid": uid})
        if not digest or not password_matches(digest, body.initial_password):
            raise mismatch()
        value = Account(id=account.id, username=account.username, role=account.role)
    else:
        uid, value = create_learner(db, body.username, new_password_hash(body.initial_password))
        audit(db, request, admin.user_id, "create_learner", target=uid)
        write.remember(str(value.id))
    response.headers["Location"] = f"{request.url.path}/{value.id}"
    return Result(data=value, trace_id=request.state.trace_id)


def revoke_sessions(db: Connection, uid: int) -> None:
    db.execute(text("UPDATE users SET session_epoch=session_epoch+1 WHERE id=:uid"), {"uid": uid})
    db.execute(
        text("""
        UPDATE login_sessions SET revoked_at=clock_timestamp()
        WHERE user_id=:uid AND revoked_at IS NULL
    """),
        {"uid": uid},
    )


@router.patch("/admin/accounts/{account_id}")
def set_status(
    account_id: UUID,
    body: ChangeStatus,
    request: Request,
    response: Response,
    admin: Admin,
    db: Database,
) -> Result[AccountState]:
    lock_current(db, request, admin)
    uid, account = managed(db, account_id, lock=True)
    write = begin_write(request, response, db, admin.user_id, body)
    if not write.replay:
        check_version(request, account_tag(account))
        if account.status == "closing":
            raise Problem(409, "STATE_CONFLICT", "冷静期内仅本人可撤销注销。")
        if account.status != body.status:
            db.execute(
                text("""
                UPDATE users SET status=:status,version=version+1 WHERE id=:uid
            """),
                {"uid": uid, "status": body.status},
            )
            if body.status == "disabled":
                revoke_sessions(db, uid)
            reason = body.reason if body.reason in {"security", "access", "requested"} else "other"
            audit(db, request, admin.user_id, f"{body.status}_{reason}", target=uid)
        write.remember(str(account_id))
    return account_detail(account_id, request, response, admin, db)


def replace_password(db: Connection, uid: int, password: SecretStr) -> None:
    digest = db.scalar(text("SELECT password_hash FROM users WHERE id=:uid"), {"uid": uid})
    if not digest or password_matches(digest, password):
        raise Problem(422, "VALIDATION_FAILED", "请使用不同的新密码。")
    db.execute(
        text("UPDATE users SET password_hash=:digest,version=version+1 WHERE id=:uid"),
        {"uid": uid, "digest": new_password_hash(password)},
    )
    revoke_sessions(db, uid)


@router.put("/me/password", status_code=204)
def change_password(
    body: ChangePassword, request: Request, response: Response, current: Current, db: Database
) -> None:
    request.app.state.login_limit.check("change-password")
    lock_current(db, request, current)
    verify_password(db, current.user_id, body.current_password)
    replace_password(db, current.user_id, body.new_password)
    audit(db, request, current.user_id, "change_password")
    clear_cookie(request, response)


@router.post("/admin/accounts/{account_id}/password-resets", status_code=204)
def reset_password(
    account_id: UUID,
    body: ResetPassword,
    request: Request,
    response: Response,
    admin: Admin,
    db: Database,
) -> None:
    request.app.state.login_limit.check("reset-password")
    require_confirmed(body.identity_verified)
    lock_current(db, request, admin)
    verify_password(db, admin.user_id, body.current_password)
    uid, account = managed(db, account_id, lock=True)
    if account.status == "closing":
        raise Problem(409, "STATE_CONFLICT", "冷静期内不能重置密码。")
    write = begin_write(request, response, db, admin.user_id, body)
    if write.replay:
        digest = db.scalar(text("SELECT password_hash FROM users WHERE id=:uid"), {"uid": uid})
        if not digest or not password_matches(digest, body.new_password):
            raise mismatch()
        return
    if account.version != body.version:
        raise Problem(409, "VERSION_MISMATCH", "账号状态已变化，请重新核对。")
    replace_password(db, uid, body.new_password)
    audit(db, request, admin.user_id, "verified_password_reset", target=uid)
    write.remember(str(account_id))


def group_tag(owner: UUID, version: int) -> str:
    return f'"group-{owner}-{version}"'


@router.get("/me/group-consent")
def group_consent(
    request: Request, response: Response, current: Current, db: Database
) -> Result[GroupConsent]:
    choice = (
        db.execute(
            text("""
        SELECT allow_group_stats AS allowed,group_rev AS version FROM users WHERE id=:uid
    """),
            {"uid": current.user_id},
        )
        .mappings()
        .one()
    )
    response.headers["ETag"] = group_tag(current.session.account.id, choice["version"])
    return Result(data=GroupConsent.model_validate(choice), trace_id=request.state.trace_id)


@router.put("/me/group-consent")
def update_group(
    body: GroupChoice, request: Request, response: Response, current: Current, db: Database
) -> Result[GroupConsent]:
    lock_current(db, request, current)
    uid = current.user_id
    before = group_consent(request, response, current, db).data
    check_version(request, group_tag(current.session.account.id, before.version))
    if before.allowed != body.allowed:
        db.execute(
            text("""
            UPDATE users SET allow_group_stats=:value,group_rev=group_rev+1 WHERE id=:uid
        """),
            {"uid": uid, "value": body.allowed},
        )
        audit(db, request, uid, "group_opt_in" if body.allowed else "group_opt_out")
    return group_consent(request, response, current, db)


def stop_services(db: Connection, uid: int, revision: int) -> None:
    # In-flight calls still need the worker to settle usage. The authorization
    # revisions fence both dispatch and application of late results.
    args = {"uid": uid}
    db.execute(
        text("""
        UPDATE invite_codes SET revoked_at=clock_timestamp()
        WHERE issuer_id=:uid AND revoked_at IS NULL AND used_count<max_uses
    """),
        args,
    )
    change_permissions(db, uid, None, revision, {}, False)
    db.execute(
        text("""
        UPDATE service_drafts SET status='cancelled',version=version+1,finished_at=clock_timestamp(),
            error_code='CONSENT_REQUIRED',source_text=NULL,candidate=NULL
        WHERE user_id=:uid AND status='queued'
    """),
        args,
    )
    db.execute(
        text("""
        WITH waiting AS (
            SELECT id FROM review_jobs WHERE user_id=:uid AND status='queued' FOR UPDATE SKIP LOCKED
        )
        UPDATE review_jobs SET status='cancelled',version=version+1,finished_at=clock_timestamp(),
            error_code='CONSENT_REQUIRED' WHERE id IN (SELECT id FROM waiting)
    """),
        args,
    )
    db.execute(
        text("UPDATE edit_drafts SET candidate=NULL WHERE user_id=:uid AND candidate IS NOT NULL"),
        args,
    )
    db.execute(
        text(
            "UPDATE difficulties SET suggestion=NULL WHERE user_id=:uid AND suggestion IS NOT NULL"
        ),
        args,
    )
    db.execute(text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), args)
    # Replaying a closure on an older backup may encounter a still-running segment.
    # Freeze its upper bound without crediting any time the learner has not confirmed.
    db.execute(
        text("""
        UPDATE study_sessions SET state='paused',version=version+1,
            pauses=pauses||jsonb_build_array(jsonb_build_object(
                'start',u.closing_at,'end',NULL,'pending_start',
                CASE WHEN segment_started_at <= u.closing_at - interval '1 second'
                     THEN segment_started_at END)),
            segment_started_at=NULL
        FROM (SELECT closing_at FROM users WHERE id=:uid) u
        WHERE user_id=:uid AND state='running'
    """),
        args,
    )


@router.post("/me/closure-requests", status_code=201)
def close(
    body: Close, request: Request, response: Response, current: Current, db: Database
) -> Result[Closure]:
    # The planning module used by study_sessions imports audit from this module.
    from app.study_sessions import require_timer_stopped

    request.app.state.login_limit.check("close")
    require_confirmed(body.confirm)
    lock_current(db, request, current)
    uid = current.user_id
    verify_password(db, uid, body.current_password)
    write = begin_write(request, response, db, uid, body)
    # After a reversal a previously successful request must not close the account again.
    if write.replay:
        raise Problem(409, "STATE_CONFLICT", "该注销申请已撤销，请重新确认。")
    # Study transitions take the same account lock. Check before revoking any access.
    require_timer_stopped(db, uid)
    row = db.execute(
        text("""
        UPDATE users SET status='closing',closing_at=clock_timestamp(),version=version+1,
            ai_enabled=false,allow_goal_parse=false,allow_difficulty_review=false,
            goal_target=NULL,review_target=NULL,auth_rev=auth_rev+1,goal_rev=auth_rev+1,
            review_rev=auth_rev+1,allow_group_stats=false,group_rev=group_rev+1
        WHERE id=:uid AND status='active'
        RETURNING closing_at,closing_at+interval '168 hours' AS due_at,auth_rev
    """),
        {"uid": uid},
    ).one()
    revoke_sessions(db, uid)
    stop_services(db, uid, row.auth_rev)
    audit(db, request, uid, "close")
    write.remember(str(current.session.account.id))
    clear_cookie(request, response)
    return Result(
        data=Closure(requested_at=row.closing_at, due_at=row.due_at),
        trace_id=request.state.trace_id,
    )


@router.post("/auth/closure-reversals", status_code=204)
def reverse(body: Reverse, request: Request, db: Database) -> None:
    check_anonymous(request, db, "reverse")
    require_confirmed(body.confirm)
    row = db.execute(
        text("""
        SELECT id,password_hash,session_epoch FROM users
         WHERE lower(username)=lower(:name) AND status='closing'
    """),
        {"name": body.username.strip()},
    ).one_or_none()
    failure = Problem(401, "AUTH_REQUIRED", "账号或密码不正确，或已不在注销冷静期内。")
    if not password_matches(row.password_hash if row else DUMMY_HASH, body.password) or not row:
        raise failure
    # Acquire the same lock as cleanup before comparing the live wall clock.
    args = {"uid": row.id, "epoch": row.session_epoch}
    db.execute(text("SELECT id FROM users WHERE id=:uid FOR NO KEY UPDATE"), args)
    if not db.scalar(
        text("""
        UPDATE users SET status='active',closing_at=NULL,version=version+1,session_epoch=session_epoch+1
        WHERE id=:uid AND status='closing' AND session_epoch=:epoch
          AND clock_timestamp()<closing_at+interval '168 hours' RETURNING id
    """),
        args,
    ):
        raise failure
    audit(db, request, row.id, "reverse_closure")
