"""Goal-local uses and explicitly saved outcomes, independent of study time."""

from datetime import date
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import Field, model_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.journal_records import Body, Input, Title, valid_day
from app.library_models import Url, Version
from app.s1 import member, require_write
from app.week import planning_context
from app.writes import Write, begin_write, check_version, fingerprint

router = APIRouter(prefix="/goals")


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT(user_id,outcome_id,version,snapshot) ON outcome_editions TO skillpath_app;
        GRANT SELECT,INSERT(user_id,goal_id,local_day,text,url,checklist,script_location,
              outcome_id,outcome_version,new_outcome_id,origin_key,input_hash),
              UPDATE(deleted_at,version),DELETE ON goal_uses TO skillpath_app;
        GRANT INSERT(checklist,script_location), UPDATE(checklist,script_location)
              ON outcomes TO skillpath_app;
    """)
    )


class Use(Input):
    goal_version: Version
    local_day: date
    text: Body | None = None
    url: Url | None = None
    checklist: Body | None = None
    script_location: str | None = Field(None, min_length=1, max_length=2000)
    outcome_id: UUID | None = None
    outcome_version: Version | None = None
    new_outcome_title: Title | None = None
    origin_key: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if not any([self.text, self.url, self.checklist, self.script_location]):
            raise ValueError("请填写说明、链接、清单或脚本位置。")
        if (self.outcome_id is None) != (self.outcome_version is None):
            raise ValueError("请核对关联的成果和版本。")
        return self


def missing() -> Problem:
    return Problem(404, "NOT_FOUND", "找不到该对象。")


def goal_of(db: Connection, uid: int, gid: UUID, *, lock: bool = False):
    if not member(db, uid):
        raise missing()
    goal = db.execute(
        text(
            """
        SELECT id,title,version,state,achieved_at FROM goals WHERE user_id=:uid AND public_id=:gid
    """
            + (" FOR UPDATE" if lock else "")
        ),
        {"uid": uid, "gid": gid},
    ).one_or_none()
    if not goal or (goal.state == "trashed" and not lock):
        raise missing()
    if goal.state == "trashed":
        raise Problem(409, "STATE_CONFLICT", "目标已在回收站。")
    return goal


def remember_edition(db: Connection, uid: int, oid: UUID) -> None:
    # No current goal, internal keys or access grants are frozen into an edition.
    db.execute(
        text("""
        INSERT INTO outcome_editions(user_id,outcome_id,version,snapshot)
        SELECT user_id,id,version,jsonb_build_object('id',id,'version',version,'title',title,
          'description',description,'url',url,'checklist',checklist,'script_location',script_location,
          'kind',kind,'origin',origin,'local_day',local_day,'topic_ids',topic_ids)
        FROM outcomes WHERE user_id=:uid AND id=:id AND deleted_at IS NULL
        ON CONFLICT DO NOTHING
    """),
        {"uid": uid, "id": oid},
    )


_READ = """
    SELECT u.id,g.public_id AS goal_id,u.text,u.url,u.checklist,u.script_location,
           u.local_day,u.created_at,g.achieved_at,g.state AS goal_state,u.version,
           e.snapshot AS outcome,b.id AS new_outcome_id,b.title AS new_outcome_title,
           b.local_day AS new_outcome_day
      FROM goal_uses u JOIN goals g ON (g.user_id,g.id)=(u.user_id,u.goal_id)
      LEFT JOIN outcomes a ON (a.user_id,a.id,a.goal_id)=(u.user_id,u.outcome_id,u.goal_id)
                            AND a.deleted_at IS NULL
      LEFT JOIN outcome_editions e ON (e.user_id,e.outcome_id,e.version)=(a.user_id,a.id,u.outcome_version)
      LEFT JOIN outcomes b ON (b.user_id,b.id,b.goal_id)=(u.user_id,u.new_outcome_id,u.goal_id)
                            AND b.deleted_at IS NULL
     WHERE u.user_id=:uid AND g.public_id=:goal AND g.state<>'trashed' AND u.deleted_at IS NULL
"""


def read_use(db: Connection, uid: int, gid: UUID, key: UUID) -> dict:
    row = (
        db.execute(text(_READ + " AND u.id=:key"), {"uid": uid, "goal": gid, "key": key})
        .mappings()
        .one_or_none()
    )
    if not row:
        raise missing()
    return {**row, "etag": f'"use-{key}-{row["version"]}"'}


@router.get("/{goal_id}/uses")
def listing(
    goal_id: UUID,
    request: Request,
    current: Current,
    db: Database,
    start_day: date | None = None,
    end_day: date | None = None,
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Result[dict]:
    uid = current.user_id
    clock = planning_context(db, uid).now
    goal = goal_of(db, uid, goal_id)
    if start_day and end_day and end_day <= start_day:
        raise Problem(422, "VALIDATION_FAILED", "结束日需要晚于起始日。")
    params = {
        "uid": uid,
        "goal": goal_id,
        "start": start_day,
        "end": end_day,
        "cursor": cursor,
        "limit": limit + 1,
    }
    scope = """ AND (CAST(:start AS date) IS NULL OR u.local_day>=:start)
              AND (CAST(:end AS date) IS NULL OR u.local_day<:end)"""
    if cursor:
        anchor = db.execute(text(_READ + scope + " AND u.id=:cursor"), params).one_or_none()
        if not anchor:
            raise Problem(409, "SOURCE_CHANGED", "列表已变化，请刷新后再试。")
        scope += " AND (u.local_day,u.created_at,u.id)<(:day,:at,:cursor)"
        params.update(day=anchor.local_day, at=anchor.created_at)
    rows = (
        db.execute(
            text(
                _READ
                + scope
                + " ORDER BY u.local_day DESC,u.created_at DESC,u.id DESC LIMIT :limit"
            ),
            params,
        )
        .mappings()
        .all()
    )
    return Result(
        data={
            "items": [dict(r) for r in rows[:limit]],
            "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
            "goal_title": goal.title,
            "goal_state": goal.state,
            "goal_version": goal.version,
            "achieved_at": goal.achieved_at,
            "today": clock.date(),
            "timezone": str(clock.tzinfo),
        },
        trace_id=request.state.trace_id,
    )


@router.get("/{goal_id}/uses/{key}")
def detail(
    goal_id: UUID, key: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[dict]:
    if not member(db, current.user_id):
        raise missing()
    result = read_use(db, current.user_id, goal_id, key)
    response.headers["ETag"] = result["etag"]
    return Result(data=result, trace_id=request.state.trace_id)


def _insert(db: Connection, uid: int, gid: int, body: Use, today: date, tag: str) -> UUID:
    valid_day(body.local_day, today)
    params = {**body.model_dump(), "uid": uid, "gid": gid, "today": today, "hash": tag}
    if body.outcome_id:
        version = db.scalar(
            text("""
            SELECT version FROM outcomes WHERE user_id=:uid AND goal_id=:gid
             AND id=:outcome_id AND deleted_at IS NULL FOR UPDATE
        """),
            params,
        )
        if not version:
            raise missing()
        if version != body.outcome_version:
            raise Problem(409, "SOURCE_CHANGED", "原成果已变化，请重新核对。")
        remember_edition(db, uid, body.outcome_id)
    params["new_id"] = None
    if body.new_outcome_title:
        # Separate explicit artifact: it belongs to today even for a backdated use.
        params["new_id"] = db.scalar(
            text("""
            INSERT INTO outcomes(user_id,goal_id,kind,title,description,url,origin,local_day,
              checklist,script_location)
            VALUES (:uid,:gid,'project',:new_outcome_title,:text,
                    :url,'self',:today,:checklist,:script_location) RETURNING id
        """),
            params,
        )
    return db.execute(
        text("""
        INSERT INTO goal_uses(user_id,goal_id,local_day,text,url,checklist,script_location,
               outcome_id,outcome_version,new_outcome_id,origin_key,input_hash)
        VALUES(:uid,:gid,:local_day,:text,:url,:checklist,:script_location,:outcome_id,
               :outcome_version,:new_id,:origin_key,:hash) RETURNING id
    """),
        params,
    ).scalar_one()


@router.post("/{goal_id}/uses", status_code=201)
def save(
    goal_id: UUID, body: Use, request: Request, response: Response, current: Current, db: Database
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    goal = goal_of(db, uid, goal_id, lock=True)
    if write.replay:
        key = UUID(write.replay)
    else:
        require_write(db, uid, "s5_history")
        tag = fingerprint([str(goal_id), body.model_dump(mode="json")])
        # A transport retry may arrive with a fresh HTTP key. Retain an opaque
        # receipt after permanent deletion, never the body or raw origin string.
        stamp = UUID(fingerprint([uid, body.origin_key])[:32])
        prior = db.execute(
            text("""
            SELECT result_ref,input_tag FROM request_keys WHERE user_id=:uid
              AND operation='reuse-origin' AND request_id=:stamp
        """),
            {"uid": uid, "stamp": stamp},
        ).one_or_none()
        if prior:
            if prior.input_tag != tag:
                raise Problem(409, "IDEMPOTENCY_MISMATCH", "这次使用已登记，请核对原内容。")
            key = UUID(prior.result_ref)
            response.headers["Idempotency-Replayed"] = "true"
        else:
            if body.goal_version != goal.version:
                raise Problem(409, "SOURCE_CHANGED", "目标已有变化，请刷新核对。")
            if goal.state not in {"completed", "archived"}:
                raise Problem(409, "STATE_CONFLICT", "仅能为已达成或已归档的目标登记再次使用。")
            key = _insert(db, uid, goal.id, body, ctx.now.date(), tag)
            Write(db, uid, "reuse-origin", stamp, tag, None).remember(str(key))
        write.remember(str(key))
    response.headers["Location"] = f"/api/v2/goals/{goal_id}/uses/{key}"
    return detail(goal_id, key, request, response, current, db)


@router.delete("/{goal_id}/uses/{key}", status_code=204)
def remove(
    goal_id: UUID, key: UUID, request: Request, response: Response, current: Current, db: Database
) -> None:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid)
    planning_context(db, uid, write=True)
    goal = goal_of(db, uid, goal_id, lock=True)
    if write.replay:
        return
    check_version(request, read_use(db, uid, goal_id, key)["etag"])
    db.execute(
        text("""
        UPDATE goal_uses SET deleted_at=clock_timestamp(),version=version+1
         WHERE user_id=:uid AND id=:key AND goal_id=:gid AND deleted_at IS NULL
    """),
        {"uid": uid, "gid": goal.id, "key": key},
    )
    write.remember("deleted")
