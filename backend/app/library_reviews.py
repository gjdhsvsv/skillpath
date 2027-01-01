"""Administrative inbox. A draft can contain gaps but cannot publish them."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from app.auth import Admin, lock_current
from app.http import Database, Problem, Result
from app.library_models import Correction, Decision, Material, Proposal
from app.library_store import (
    active_topics,
    archive,
    conflict,
    listing,
    missing,
    resource,
    save_material,
)
from app.writes import begin_write, check_version

router = APIRouter(prefix="/admin")


def review_topics(db: Connection, items: list[dict]) -> dict[str, str]:
    # Only editor dropdowns need the full catalog. Resolve the batch's mappings once.
    return active_topics(
        db, {m["topic_id"] for doc in items for item in doc["items"] for m in item["topics"]}
    )


def validation(items: list[dict], topics: dict[str, str]) -> list[str]:
    issues = []
    for index, data in enumerate(items, 1):
        material = Material.model_validate(data)
        if (
            not material.metadata.source
            and not material.url
            and not any(i.url for i in material.items)
        ):
            issues.append(f"第 {index} 份资料缺少可核对的来源。")
        for number, item in enumerate(material.items, 1):
            label = f"材料 {index} 第 {number} 项"
            if not (item.location or item.url or material.url):
                issues.append(f"{label}未填写定位或网址。")
            if not item.minutes:
                issues.append(f"{label}缺少学习分钟数。")
            if not item.topics:
                issues.append(f"{label}缺少知识映射。")
            for mapping in item.topics:
                if mapping.topic_id not in topics:
                    issues.append(f"{label}的知识点 {mapping.topic_id} 未确认或已停用。")
    return issues


def review_tag(row) -> str:
    return f'"material-review-{row.id}-{row.version}"'


def read_review(db: Connection, key: UUID, *, lock: bool = False):
    row = db.execute(
        text("SELECT * FROM material_reviews WHERE id=:id" + (" FOR UPDATE" if lock else "")),
        {"id": key},
    ).one_or_none()
    if not row:
        raise missing()
    return row


def check_target(db: Connection, body: Proposal, *, lock: bool = False) -> dict | None:
    target = None
    allowed = set()
    if body.target_id:
        target = resource(db, 0, body.target_id, admin=True, lock=lock)
        if target["version"] != body.base_version or (
            body.operation == "withdraw" and target["status"] != "published"
        ):
            raise conflict()
        allowed = {i["id"] for i in target["items"]}
    if any(i.id and i.id not in allowed for m in body.items for i in m.items):
        raise Problem(422, "INVALID_REFERENCE", "章节标识必须属于这份公共材料。")
    return target


def view(row, topics: dict[str, str], *, full: bool = False) -> dict:
    info = {
        "id": row.id,
        "version": row.version,
        "operation": row.operation,
        "base_version": row.base_version,
        "target_id": row.target_id,
        "state": row.state,
        "created_at": row.created_at,
        "decided_at": row.decided_at,
        "reason": row.reason,
        "published_codes": row.published_codes,
        "titles": [m["title"] for m in row.items],
        "etag": review_tag(row),
    }
    if full:
        info.update(
            items=row.items, issues=validation(row.items, topics) if row.state == "pending" else []
        )
    return info


@router.get("/materials")
def public_catalog(
    current: Admin,
    request: Request,
    db: Database,
    q: Annotated[str, Query(max_length=200)] = "",
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
) -> Result[dict]:
    data = listing(
        db,
        0,
        scope="admin",
        goal_id=None,
        topic_id=None,
        q=q,
        kind=None,
        language=None,
        difficulty=None,
        max_cost=None,
        page=page,
    )
    return Result(data={**data, "topics": active_topics(db)}, trace_id=request.state.trace_id)


@router.get("/materials/{code}")
def public_detail(code: str, current: Admin, request: Request, db: Database) -> Result[dict]:
    return Result(data=resource(db, 0, code, admin=True), trace_id=request.state.trace_id)


@router.get("/material-reviews")
def inbox(
    current: Admin,
    request: Request,
    db: Database,
    state: Literal["pending", "published", "rejected"] = "pending",
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
) -> Result[dict]:
    rows = db.execute(
        text("""
        SELECT * FROM material_reviews WHERE state=:state ORDER BY created_at DESC,id LIMIT 26 OFFSET :offset
    """),
        {"state": state, "offset": (page - 1) * 25},
    ).all()
    return Result(
        data={"items": [view(row, {}) for row in rows[:25]], "more": len(rows) > 25},
        trace_id=request.state.trace_id,
    )


@router.get("/material-reviews/{key}")
def review(
    key: UUID, current: Admin, request: Request, response: Response, db: Database
) -> Result[dict]:
    row = read_review(db, key)
    response.headers["ETag"] = review_tag(row)
    topics = review_topics(db, row.items) if row.state == "pending" else {}
    data = view(row, topics, full=True)
    if row.target_id:
        target = resource(db, 0, row.target_id, admin=True)
        data["target"] = target
        if row.state == "pending" and target["version"] != row.base_version:
            data["issues"].append("原材料版本已变化，请拒绝旧单并根据最新目录重新提交。")
    return Result(data=data, trace_id=request.state.trace_id)


@router.post("/material-reviews", status_code=201)
def submit(
    body: Proposal, current: Admin, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        key = UUID(write.replay)
    else:
        lock_current(db, request, current)
        check_target(db, body)
        key = db.execute(
            text("""
            INSERT INTO material_reviews(submitted_by,operation,target_id,base_version,items)
            VALUES(:uid,:op,:code,:version,:items) RETURNING id
        """),
            {
                "uid": uid,
                "op": body.operation,
                "code": body.target_id,
                "version": body.base_version,
                "items": Jsonb(body.model_dump(mode="json")["items"]),
            },
        ).scalar_one()
        write.remember(str(key))
    return review(key, current, request, response, db)


@router.patch("/material-reviews/{key}")
def correct(
    key: UUID, body: Correction, current: Admin, request: Request, response: Response, db: Database
) -> Result[dict]:
    write = begin_write(request, response, db, current.user_id, body)
    if not write.replay:
        lock_current(db, request, current)
        row = read_review(db, key, lock=True)
        check_version(request, review_tag(row))
        if row.state != "pending" or row.operation == "withdraw":
            raise conflict()
        if row.operation == "update" and len(body.items) != 1:
            raise Problem(422, "VALIDATION_FAILED", "一张修改单只能对应一份原材料。")
        proposal = Proposal(
            operation=row.operation,
            target_id=row.target_id,
            base_version=row.base_version,
            items=body.items,
        )
        check_target(db, proposal)
        db.execute(
            text("""
            UPDATE material_reviews SET items=:items,version=version+1 WHERE id=:id
        """),
            {"items": Jsonb(body.model_dump(mode="json")["items"]), "id": key},
        )
        write.remember(str(key))
    return review(key, current, request, response, db)


@router.post("/material-reviews/{key}/decisions")
def decide(
    key: UUID, body: Decision, current: Admin, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        lock_current(db, request, current)
        row = read_review(db, key, lock=True)
        if row.version != body.version or row.state != "pending":
            raise conflict()
        codes = []
        if body.decision == "publish":
            db.execute(text("SELECT version FROM catalog_revision FOR SHARE"))
            proposal = Proposal(
                operation=row.operation,
                target_id=row.target_id,
                base_version=row.base_version,
                items=row.items,
            )
            target = check_target(db, proposal, lock=True)
            known = review_topics(db, row.items)
            issues = validation(row.items, known)
            if issues:
                raise Problem(422, "INVALID_REFERENCE", "请先修正目录。" + issues[0])
            if row.operation == "withdraw" and target:
                archive(db, target)
                db.execute(
                    text("""
                    UPDATE resources SET status='withdrawn',version=version+1
                     WHERE code=:id AND owner_id IS NULL
                """),
                    {"id": row.target_id},
                )
                codes.append(row.target_id)
            else:
                codes = [save_material(db, None, m, target, known=known) for m in proposal.items]
        db.execute(
            text("""
            UPDATE material_reviews SET version=version+1,decided_by=:uid,decided_at=clock_timestamp(),
                state=:state,reason=:reason,published_codes=:codes WHERE id=:id
        """),
            {
                "id": key,
                "uid": uid,
                "reason": body.reason,
                "codes": codes,
                "state": "published" if body.decision == "publish" else "rejected",
            },
        )
        write.remember(str(key))
    return review(key, current, request, response, db)
