"""Keep the reported obstacle intact while linking it to its final study record."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator
from sqlalchemy import Connection, text

from app.auth import Current
from app.http import Database, Problem, Result
from app.review_jobs import enqueue
from app.week import planning_context
from app.writes import begin_write, check_version

router = APIRouter()
Category = Literal["knowledge", "environment"]
State = Literal["open", "resolved"]


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    session_id: UUID | None = None
    record_id: UUID | None = None
    category: Category
    description: str | None = Field(default=None, max_length=600)
    # A local-only retry still refers to the same report. Keep the queue gate
    # out of the idempotency fingerprint, which covers the feedback itself.
    review_auth_rev: int | None = Field(default=None, strict=True, ge=0, exclude=True)

    @field_validator("review_auth_rev")
    @classmethod
    def explicit_revision(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("请提供授权版本，或传 0 仅保存在本机。")
        return value


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    record_id: UUID | None = None
    state: Literal["resolved"] | None = None
    result: str | None = Field(default=None, max_length=400)


class Difficulty(BaseModel):
    id: UUID
    task_id: UUID
    title: str
    session_id: UUID
    record_id: UUID | None
    category: Category
    description: str
    state: State
    resolution: str | None
    version: int
    source_version: int
    job_id: UUID | None
    reviewed: bool

    @computed_field
    @property
    def etag(self) -> str:
        return f'"difficulty-{self.id}-{self.version}"'

    @computed_field
    @property
    def advice(self) -> str | None:
        if self.state == "resolved":
            return None
        if self.category == "environment":
            return "保留练习位置。等电脑或文件可用时再继续，也可以调整日历。"
        if self.reviewed:
            return "复习已记录。回到电脑重试原练习，确认问题解决后再标记。"
        return "先对照材料找出卡住的步骤，再回原练习验证。"


class Difficulties(BaseModel):
    items: list[Difficulty]


_QUERY = """
    SELECT d.id,t.public_id AS task_id,t.title,d.session_id,r.public_id AS record_id,
           (SELECT j.id FROM review_jobs j WHERE j.user_id=d.user_id AND j.source_id=d.id
                  AND j.source_version=d.source_version) AS job_id,
           d.description,d.state,d.category,d.version,d.source_version,d.resolution,
           EXISTS(SELECT 1 FROM study_records v WHERE v.user_id=d.user_id
                  AND v.recommendation_id=d.id AND v.result='completed') AS reviewed
      FROM difficulties d JOIN tasks t ON (t.user_id,t.id)=(d.user_id,d.task_id)
      LEFT JOIN study_records r ON (r.user_id,r.id)=(d.user_id,d.record_id)
     WHERE d.user_id=:uid
"""


def read_difficulty(db: Connection, uid: int, did: UUID) -> Difficulty:
    row = (
        db.execute(text(_QUERY + " AND d.id=:id"), {"uid": uid, "id": did}).mappings().one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这条困难反馈。")
    return Difficulty.model_validate(row)


def reports(
    db: Connection,
    uid: int,
    state: State | None = None,
    session_id: UUID | None = None,
    record_id: UUID | None = None,
) -> list[Difficulty]:
    rows = db.execute(
        text(
            _QUERY
            + """
        AND (CAST(:state AS text) IS NULL OR d.state=:state)
        AND (CAST(:session AS uuid) IS NULL OR d.session_id=:session)
        AND (CAST(:record AS uuid) IS NULL OR r.public_id=:record)
        ORDER BY d.created_at DESC,d.id
    """
        ),
        {"uid": uid, "state": state, "session": session_id, "record": record_id},
    ).mappings()
    return [Difficulty.model_validate(row) for row in rows]


@router.get("/difficulties")
def listing(
    request: Request,
    current: Current,
    db: Database,
    state: State | None = None,
    session_id: UUID | None = None,
    record_id: UUID | None = None,
) -> Result[Difficulties]:
    items = reports(db, current.user_id, state, session_id, record_id)
    return Result(data=Difficulties(items=items), trace_id=request.state.trace_id)


@router.get("/difficulties/{did}")
def detail(
    did: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Difficulty]:
    value = read_difficulty(db, current.user_id, did)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


@router.post("/difficulties", status_code=201)
def report(
    body: Report, request: Request, response: Response, current: Current, db: Database
) -> Result[Difficulty]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    if write.replay:
        did = UUID(write.replay)
    else:
        if bool(body.session_id) == bool(body.record_id):
            raise Problem(422, "VALIDATION_FAILED", "请关联学习会话或记录。")
        source = db.execute(
            text("""
            SELECT s.id,s.task_id,s.state,r.id AS rid,r.public_id,s.recommendation_id
            FROM study_sessions s LEFT JOIN study_records r
              ON (r.user_id,r.session_id)=(s.user_id,s.id)
            WHERE s.user_id=:uid AND (CAST(:session AS uuid) IS NULL OR s.id=:session)
            AND (CAST(:record AS uuid) IS NULL OR r.public_id=:record)
        """),
            {"uid": uid, "session": body.session_id, "record": body.record_id},
        ).one_or_none()
        if not source:
            raise Problem(404, "NOT_FOUND", "找不到相关学习会话或记录。")
        if source.state == "abandoned" or source.recommendation_id:
            raise Problem(409, "INVALID_REFERENCE", "请在原任务的会话或记录上反馈。")
        did = db.execute(
            text("""
            INSERT INTO difficulties(user_id,task_id,session_id,record_id,category,description)
            VALUES(:uid,:tid,:sid,:rid,:category,:description) RETURNING id
        """),
            {
                "uid": uid,
                "tid": source.task_id,
                "sid": source.id,
                "rid": source.rid,
                "category": body.category,
                "description": body.description or "",
            },
        ).scalar_one()
        if (
            body.category == "knowledge"
            and body.description
            and body.review_auth_rev != 0
            and request.app.state.review_enabled
        ):
            enqueue(
                db, request, uid, did, 1, automatic=True, expected_revision=body.review_auth_rev
            )
        write.remember(str(did))
    return detail(did, request, response, current, db)


@router.patch("/difficulties/{did}")
def change(
    did: UUID, body: Change, request: Request, response: Response, current: Current, db: Database
) -> Result[Difficulty]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    value = read_difficulty(db, uid, did)
    if not write.replay:
        check_version(request, value.etag)
        params = {"uid": uid, "did": did}
        if body.record_id and not (body.state or body.result):
            if value.record_id and body.record_id != value.record_id:
                raise Problem(409, "RECORD_MISMATCH", "已关联的学习记录不能更换。")
            target = db.execute(
                text("""
                SELECT id,session_id FROM study_records WHERE user_id=:uid AND public_id=:rid
            """),
                {"uid": uid, "rid": body.record_id},
            ).one_or_none()
            if not target:
                raise Problem(404, "NOT_FOUND", "找不到这条学习记录。")
            if target.session_id != value.session_id:
                raise Problem(409, "RECORD_MISMATCH", "这条记录来自另一次学习。")
            if not value.record_id:
                db.execute(
                    text("""
                    UPDATE difficulties SET record_id=:rid,version=version+1,updated_at=now()
                     WHERE user_id=:uid AND id=:did
                """),
                    {**params, "rid": target.id},
                )
        elif body.state and not body.record_id:
            if value.state == "open":
                db.execute(
                    text("""
                    UPDATE difficulties SET state='resolved',resolution=:result,suggestion=NULL,version=version+1,
                        source_version=source_version+1,updated_at=now() WHERE user_id=:uid AND id=:did
                """),
                    {**params, "result": body.result},
                )
        else:
            raise Problem(422, "VALIDATION_FAILED", "请补充记录关联或单独标记解决。")
        write.remember(str(did))
    return detail(did, request, response, current, db)
