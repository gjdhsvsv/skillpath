"""Keep the reported obstacle intact while linking it to its final study record."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, computed_field
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Database, Problem, Result
from app.journal_records import Code, Input, valid_item, valid_topics
from app.review_jobs import enqueue
from app.s1 import member
from app.week import planning_context
from app.writes import begin_write, check_version

router = APIRouter()
Category = Literal[
    "knowledge",
    "practice",
    "prerequisite",
    "resource",
    "time",
    "environment",
    "condition",
    "motivation",
    "other",
]
State = Literal["open", "resolved"]
ADVICE: dict[Category, str] = {
    "knowledge": "先对照材料找出卡住的步骤，再回原练习验证。",
    "practice": "看懂和独立操作之间可能还差一次练习。换一组数据，关掉示例再做一遍。",
    "prerequisite": "可能缺少前置知识。回看这一步依赖的概念，做一道小题后再继续。",
    "resource": "材料的讲解或难度可能不合适。先记下章节，换一份同主题的讲解对照。",
    "time": "时间可能不够做完整任务。只选一个能在十分钟内完成的步骤，余下部分另排。",
    "environment": "保留练习位置。等电脑或文件可用时再继续，也可以调整日历。",
    "condition": "精力不足时容易遗漏步骤。先休息，恢复后从上次的位置开始。",
    "motivation": "目标可能离眼前太远。先做一件能看到结果的小事，例如跑通一个示例。",
    "other": "先记下最后顺利完成的一步和下一步的预期结果，再决定需要什么帮助。",
}


class Report(Input):
    session_id: UUID | None = None
    record_id: UUID | None = None
    category: Category | None = None
    categories: list[Category] = Field(default_factory=list, max_length=9)
    topic_id: Code | None = None
    item_id: Code | None = None
    description: str | None = Field(default=None, max_length=600)
    # A local-only retry still refers to the same report. Keep the queue gate
    # out of the idempotency fingerprint, which covers the feedback itself.
    # A client with no displayed consent revision may still save local feedback.
    review_auth_rev: int = Field(default=0, strict=True, ge=0, exclude=True)


class Change(Input):
    record_id: UUID | None = None
    state: Literal["resolved"] | None = None
    result: str | None = Field(default=None, max_length=400)
    action: str | None = Field(default=None, min_length=1, max_length=400)
    decision: Literal["reject"] | None = None


class Action(BaseModel):
    action: str | None
    result: str | None
    created_at: datetime


class Difficulty(BaseModel):
    id: UUID
    task_id: UUID | None
    title: str
    session_id: UUID | None
    record_id: UUID | None
    category: Category
    categories: list[Category]
    topic_id: str | None
    item_id: str | None
    item_title: str | None
    actions: list[Action]
    advice_rejected: bool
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
        if self.state == "resolved" or self.advice_rejected:
            return None
        return " ".join(
            "复习已记录。回到电脑重试原练习，确认问题解决后再标记。"
            if key == "knowledge" and self.reviewed
            else ADVICE[key]
            for key in self.categories
        )


class Difficulties(BaseModel):
    items: list[Difficulty]


_QUERY = f"""
    SELECT d.id,t.public_id AS task_id,
           coalesce(r.title,t.title,'线下学习') AS title,
           d.session_id,r.public_id AS record_id,
           CASE WHEN cardinality(d.categories)=0 THEN ARRAY[d.category] ELSE d.categories END AS categories,
           coalesce(d.topic_code,t.topic_code) AS topic_id,
           coalesce(d.item_code,s.item_code,t.item_code) AS item_id,i.title AS item_title,
           d.advice_rejected,
           coalesce((SELECT jsonb_agg(jsonb_build_object('action',a.action,'result',a.result,
                'created_at',a.created_at) ORDER BY a.id) FROM difficulty_actions a
                WHERE a.user_id=d.user_id AND a.difficulty_id=d.id),'[]') AS actions,
           (SELECT j.id FROM review_jobs j WHERE j.user_id=d.user_id AND j.source_id=d.id
                  AND j.source_version=d.source_version) AS job_id,
           d.description,d.state,d.category,d.version,d.source_version,d.resolution,
           EXISTS(SELECT 1 FROM study_records v WHERE v.user_id=d.user_id
                  AND v.recommendation_id=d.id AND v.result='completed' AND v.deleted_at IS NULL) AS reviewed
      FROM difficulties d LEFT JOIN tasks t ON (t.user_id,t.id)=(d.user_id,d.task_id)
      LEFT JOIN study_sessions s ON (s.user_id,s.id)=(d.user_id,d.session_id)
      LEFT JOIN study_records r ON (r.user_id,r.id)=(d.user_id,d.record_id)
      LEFT JOIN resource_items i ON i.code=coalesce(d.item_code,s.item_code,t.item_code)
     WHERE d.user_id=:uid AND {VISIBLE_SOURCE}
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
    topic_id: str | None = None,
) -> list[Difficulty]:
    rows = db.execute(
        text(
            _QUERY
            + """
        AND (CAST(:state AS text) IS NULL OR d.state=:state)
        AND (CAST(:session AS uuid) IS NULL OR d.session_id=:session)
        AND (CAST(:record AS uuid) IS NULL OR r.public_id=:record)
        AND (CAST(:topic AS text) IS NULL OR coalesce(d.topic_code,t.topic_code)=:topic)
        ORDER BY d.created_at DESC,d.id
    """
        ),
        {"uid": uid, "state": state, "session": session_id, "record": record_id, "topic": topic_id},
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
    topic_id: Code | None = None,
) -> Result[Difficulties]:
    items = reports(db, current.user_id, state, session_id, record_id, topic_id)
    return Result(data=Difficulties(items=items), trace_id=request.state.trace_id)


@router.get("/difficulties/{did}")
def detail(
    did: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Difficulty]:
    value = read_difficulty(db, current.user_id, did)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


def save_report(db: Connection, uid: int, body: Report, *, journal: bool = False) -> UUID:
    if bool(body.session_id) == bool(body.record_id):
        raise Problem(422, "VALIDATION_FAILED", "请关联学习会话或记录。")
    categories: list[Category] = []
    if body.category:
        categories.append(body.category)
    for category in body.categories:
        if category not in categories:
            categories.append(category)
    if not categories:
        if not body.description:
            raise Problem(422, "VALIDATION_FAILED", "请选一种困难或描述遇到的问题。")
        categories = ["other"]
    if body.topic_id:
        valid_topics(db, [body.topic_id])
    valid_item(db, uid, body.item_id)
    if body.session_id:
        query = """
            SELECT s.id AS sid,s.task_id,s.state,r.id AS rid,s.recommendation_id,
                   s.item_code,t.topic_code
            FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
            LEFT JOIN study_records r ON (r.user_id,r.session_id)=(s.user_id,s.id)
            WHERE s.user_id=:uid AND s.id=:session AND r.deleted_at IS NULL
        """
    else:
        query = """
            SELECT r.session_id AS sid,r.task_id,s.state,r.id AS rid,r.recommendation_id,
                   r.item_code,coalesce(t.topic_code,(SELECT min(rt.topic_code) FROM record_topics rt
                   WHERE rt.user_id=r.user_id AND rt.record_id=r.id)) AS topic_code
            FROM study_records r LEFT JOIN study_sessions s
              ON (s.user_id,s.id)=(r.user_id,r.session_id)
            LEFT JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
            WHERE r.user_id=:uid AND r.public_id=:record AND r.deleted_at IS NULL
        """
    source = db.execute(
        text(query),
        {
            "uid": uid,
            "session": body.session_id,
            "record": body.record_id,
        },
    ).one_or_none()
    if not source:
        raise Problem(404, "NOT_FOUND", "找不到相关学习会话或记录。")
    if source.state == "abandoned" or source.recommendation_id:
        raise Problem(409, "INVALID_REFERENCE", "请在原任务的会话或记录上反馈。")
    if journal:
        # A journal can describe a difficulty that was already reported during this activity.
        prior = db.scalar(
            text("""
            SELECT id FROM difficulties WHERE user_id=:uid AND description=:description
            AND (record_id=:record OR session_id=CAST(:sid AS uuid)) ORDER BY created_at LIMIT 1
        """),
            {"uid": uid, "description": body.description, "record": source.rid, "sid": source.sid},
        )
        if prior:
            return prior
    return db.execute(
        text("""
        INSERT INTO difficulties(user_id,task_id,session_id,record_id,category,categories,
            description,topic_code,item_code)
        VALUES(:uid,:tid,:sid,:rid,:category,:categories,:description,:topic,:item) RETURNING id
    """),
        {
            "uid": uid,
            "tid": source.task_id,
            "sid": source.sid,
            "rid": source.rid,
            "category": categories[0],
            "categories": categories,
            "description": body.description or "",
            "topic": body.topic_id or source.topic_code,
            "item": body.item_id or source.item_code,
        },
    ).scalar_one()


@router.post("/difficulties", status_code=201)
def report(
    body: Report, request: Request, response: Response, current: Current, db: Database
) -> Result[Difficulty]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    if write.replay:
        did = UUID(write.replay)
    else:
        did = save_report(db, uid, body)
        if (
            body.category == "knowledge"
            and not set(body.categories).difference({"knowledge"})
            and body.description
            and body.review_auth_rev != 0
            and request.app.state.review_enabled
            and not member(db, uid)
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
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    value = read_difficulty(db, uid, did)
    if not write.replay:
        check_version(request, value.etag)
        params = {"uid": uid, "did": did}
        if body.record_id and body.model_fields_set == {"record_id"}:
            if value.record_id and body.record_id != value.record_id:
                raise Problem(409, "RECORD_MISMATCH", "已关联的学习记录不能更换。")
            target = db.execute(
                text("""
                SELECT id,session_id FROM study_records WHERE user_id=:uid AND public_id=:rid
                AND deleted_at IS NULL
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
        elif body.decision and body.model_fields_set == {"decision"} and value.state == "open":
            db.execute(
                text("""
                UPDATE difficulties SET advice_rejected=true,version=version+1,updated_at=now()
                WHERE user_id=:uid AND id=:did AND NOT advice_rejected
            """),
                params,
            )
        elif (
            not body.record_id and not body.decision and (body.state or body.action or body.result)
        ):
            if value.state != "open" and (body.action or body.result):
                raise Problem(409, "STATE_CONFLICT", "这条困难已解决，处理记录已保留。")
            if body.action or body.result:
                db.execute(
                    text("""
                    INSERT INTO difficulty_actions(user_id,difficulty_id,action,result)
                    VALUES(:uid,:did,:action,:result)
                """),
                    {**params, "action": body.action, "result": body.result},
                )
            if body.state and value.state == "open":
                db.execute(
                    text("""
                    UPDATE difficulties SET state='resolved',resolution=:result,suggestion=NULL,version=version+1,
                        source_version=source_version+1,updated_at=now() WHERE user_id=:uid AND id=:did
                """),
                    {**params, "result": body.result},
                )
            elif not body.state:
                db.execute(
                    text("""
                    UPDATE difficulties SET version=version+1,updated_at=now()
                    WHERE user_id=:uid AND id=:did
                """),
                    params,
                )
        else:
            raise Problem(422, "VALIDATION_FAILED", "请单独补关联、记录处理过程或回应建议。")
        write.remember(str(did))
    return detail(did, request, response, current, db)
