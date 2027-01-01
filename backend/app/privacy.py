"""Personal data rights. No maintenance or administrative override is exposed here."""

from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator
from sqlalchemy import Connection, text

from app import privacy_recycle as recycle
from app.accounts import audit
from app.auth import Current, lock_current, verify_password
from app.http import Database, Problem, Result
from app.journals import read_journal
from app.plans import advance
from app.privacy_export import Export, archive
from app.privacy_purge import purge
from app.privacy_recycle import Item, Kind
from app.s1 import member
from app.week import planning_context
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()


def grant(db: Connection) -> None:
    """Additional permissions over the other domains' read and soft-delete grants."""
    db.execute(
        text("""
        REVOKE ALL ON privacy_origin,privacy_events FROM PUBLIC,skillpath_app;
        REVOKE EXECUTE ON FUNCTION privacy_decision(),privacy_review_record(),
            privacy_profile_decision(),privacy_model_rejection(),privacy_journal_source(),
            privacy_forget_candidate(bigint,uuid)
            FROM PUBLIC,skillpath_app;
        GRANT DELETE ON goals,task_goals,task_links,tasks,study_records,study_sessions,
            journals,outcomes,knowledge_evidence TO skillpath_app;
        GRANT UPDATE (needs_review) ON tasks TO skillpath_app;
        GRANT UPDATE (evidence_refs,reason) ON knowledge_evidence TO skillpath_app;
        GRANT UPDATE (goal_titles) ON plan_entries TO skillpath_app;
        GRANT UPDATE (scheduled_min) ON weekly_plans TO skillpath_app;
        GRANT UPDATE (recommendation_id) ON study_sessions TO skillpath_app;
        REVOKE UPDATE (recommendation_id) ON study_records FROM skillpath_app;
    """)
    )


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(strict=True, gt=0)
    decision: Literal["restore", "purge"]
    current_password: SecretStr | None = Field(
        None, min_length=1, max_length=256, repr=False, exclude=True
    )
    confirm: StrictBool = False

    @model_validator(mode="after")
    def confirmed(self) -> Self:
        if self.decision == "purge" and (not self.confirm or not self.current_password):
            raise ValueError("请重新验证并确认永久删除。")
        if self.decision == "restore" and (self.confirm or self.current_password is not None):
            raise ValueError("请核对恢复操作。")
        return self


class ReviewGoal(BaseModel):
    id: UUID
    title: str
    node_id: UUID


class PendingTask(BaseModel):
    id: UUID
    title: str
    version: int
    goal_count: int
    review_goals: list[ReviewGoal] | None = Field(default=None, exclude_if=lambda v: v is None)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)
    decision: Literal["keep_completed", "reopen"]


class PageMeta(BaseModel):
    page: int
    page_size: int
    has_more: bool
    retention_days: int = 30
    review_tasks: int
    review_topics: int
    pending_tasks: list[PendingTask]


class Page(Result[list[Item]]):
    meta: PageMeta


@router.post(
    "/me/exports",
    response_class=Response,
    responses={
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def export_data(body: Export, request: Request, current: Current, db: Database) -> Response:
    request.app.state.login_limit.check("export")
    lock_current(db, request, current)
    verify_password(db, current.user_id, body.current_password)
    content = archive(db, current.user_id, body)
    audit(db, request, current.user_id, "export")
    return Response(
        content,
        media_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="skillpath-data.zip"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def _etag(db: Connection, uid: int, item: Item) -> str:
    if item.kind in ("journal", "note", "summary") and item.deleted_at is None:
        return read_journal(db, uid, item.id).etag
    return item.etag


@router.get("/deletion-impact")
def deletion_impact(
    kind: Kind | Literal["resource"],
    id: Annotated[str, Query(min_length=1, max_length=96)],
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    # All current editors take these locks in this order. Do not combine an old
    # preview with the new journal ETag if another tab edits its linked records.
    lock_current(db, request, current)
    planning_context(db, uid)
    if kind == "resource":
        from app.library import deletion_impact as resource_impact
        from app.library import learner

        data = resource_impact(db, learner(current), id)
        response.headers["ETag"] = data["impact_etag"]
        return Result(
            data={
                **data,
                "kind": kind,
                "counts": {
                    name: value
                    for name, value in data.items()
                    if name not in ("id", "version", "impact_etag")
                },
                "recoverable": False,
                "impact": "私人材料由资料库单独清理，保留已确认的学习记录。",
            },
            trace_id=request.state.trace_id,
        )
    try:
        key = UUID(id)
    except ValueError:
        raise recycle.missing() from None
    item = recycle.find(db, uid, kind, key)
    if not item or item.expired:
        raise recycle.missing()
    data = recycle.impact(db, uid, item)
    data["etag"] = _etag(db, uid, item)
    # Bind the optional If-Match for destructive decisions to the displayed impact as
    # well as the base version. Clients using only the documented KB contract still work.
    data["impact_etag"] = '"impact-' + fingerprint([data["etag"], data["counts"]]) + '"'
    response.headers["ETag"] = data["impact_etag"] if item.deleted_at else data["etag"]
    return Result(data=data, trace_id=request.state.trace_id)


@router.get("/recycle-bin")
def recycle_bin(
    request: Request,
    current: Current,
    db: Database,
    kind: Kind | None = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page:
    uid = current.user_id
    planning_context(db, uid)
    items = recycle.recycled(db, uid, kind, page_size + 1, (page - 1) * page_size)
    pilot = member(db, uid)
    review_filter = "t.needs_review AND t.state='completed'"
    review_goals = "NULL"
    if pilot:
        scope = """
            FROM route_task_progress() q
            JOIN goals g ON g.user_id=q.user_id AND g.id=q.goal_id
            WHERE q.user_id=:uid AND q.task_id=t.id AND q.needs_review AND g.deleted_at IS NULL
        """
        review_filter = f"""
          CASE WHEN EXISTS (SELECT FROM route_nodes n WHERE n.user_id=:uid AND n.task_id=t.id)
            THEN EXISTS (SELECT {scope})
            ELSE {review_filter} END
        """
        review_goals = f"""
            (SELECT jsonb_agg(jsonb_build_object(
                'id',g.public_id,'title',g.title,'node_id',q.node_id
            ) ORDER BY g.id) {scope})
        """
    checks = db.execute(
        text(f"""
        SELECT (SELECT count(*) FROM tasks t WHERE t.user_id=:uid AND {review_filter}) AS tasks,
               (SELECT count(*) FROM knowledge_status WHERE user_id=:uid AND needs_review
                 AND NOT EXISTS(SELECT FROM s1_rollout WHERE user_id=:uid)) AS topics
    """),
        {"uid": uid},
    ).one()
    pending = db.execute(
        text(f"""
        SELECT t.public_id AS id,t.title,p.revision AS version,{review_goals} AS review_goals,
           (SELECT count(*) FROM task_goals a JOIN goals g ON (a.user_id,a.goal_id)=(g.user_id,g.id)
             WHERE a.user_id=:uid AND a.task_id=t.id AND NOT a.skipped AND g.deleted_at IS NULL) AS goal_count
        FROM tasks t JOIN planning_state p ON p.user_id=t.user_id
        WHERE t.user_id=:uid AND {review_filter}
        ORDER BY t.completed_at DESC,t.public_id LIMIT 20
    """),
        {"uid": uid},
    ).mappings()
    meta = PageMeta(
        page=page,
        page_size=page_size,
        has_more=len(items) > page_size,
        review_tasks=checks.tasks,
        review_topics=checks.topics,
        pending_tasks=[PendingTask.model_validate(row) for row in pending],
    )
    return Page(data=items[:page_size], meta=meta, trace_id=request.state.trace_id)


@router.post("/me/task-reviews/{id}/decisions", status_code=204, response_class=Response)
def review_completion(
    id: UUID,
    body: ReviewDecision,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> None:
    """An erased source can no longer be restored to unblock a task or its dependents."""
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    args = {"uid": uid, "id": id, "reopen": body.decision == "reopen"}
    row = db.execute(
        text("""
        SELECT state,needs_review FROM tasks WHERE user_id=:uid AND public_id=:id FOR UPDATE
    """),
        args,
    ).one_or_none()
    if not row:
        raise recycle.missing()
    if write.replay:
        return
    if member(db, uid) and db.scalar(
        text("""
        SELECT EXISTS(SELECT FROM route_nodes n JOIN tasks t ON n.task_id=t.id AND n.user_id=t.user_id
            WHERE n.user_id=:uid AND t.public_id=:id)
    """),
        args,
    ):
        raise Problem(409, "CLIENT_UPGRADE_REQUIRED", "请在对应目标中分别确认这一步。")
    if not row.needs_review or row.state != "completed" or ctx.revision != body.version:
        raise Problem(409, "SOURCE_CHANGED", "任务或依据已变化，请刷新后复核。")
    db.execute(
        text("""
        UPDATE tasks SET needs_review=false,
            state=CASE WHEN :reopen THEN 'pending' ELSE state END,
            completed_at=CASE WHEN :reopen THEN NULL ELSE completed_at END
         WHERE user_id=:uid AND public_id=:id
    """),
        args,
    )
    advance(db, uid)
    audit(db, request, uid, "review_task_" + body.decision)
    write.remember(str(id))


@router.post(
    "/recycle-bin/{kind}/{id}/decisions",
    response_model=Result[dict],
    responses={204: {"description": "已彻底删除"}},
)
def decide(
    kind: Kind,
    id: UUID,
    body: Decision,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict] | Response:
    uid = current.user_id
    if body.decision == "purge":
        request.app.state.login_limit.check("purge")
    lock_current(db, request, current)
    if body.current_password is not None:
        verify_password(db, uid, body.current_password)
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    item = recycle.find(db, uid, kind, id, lock=True)
    if write.replay:
        if body.decision == "purge" and write.replay == "purged" and not item:
            response.status_code = 204
            return response
        if not item or item.deleted_at is not None or write.replay != str(item.version):
            raise recycle.missing()
    else:
        if not item or not item.deleted_at:
            raise recycle.missing()
        if item.expired:
            raise Problem(409, "RECYCLE_EXPIRED", "已过 30 天恢复期，请刷新回收站。")
        if item.version != body.version:
            raise Problem(409, "VERSION_MISMATCH", "内容已变化，请刷新后核对。")
        if "if-match" in request.headers or "if-none-match" in request.headers:
            tag = '"impact-' + fingerprint([item.etag, recycle.counts(db, uid, item)]) + '"'
            check_version(request, tag)
        if body.decision == "purge":
            purge(db, uid, item)
            advance(db, uid)
            audit(db, request, uid, "purge_" + kind)
            write.remember("purged")
            response.status_code = 204
            return response
        item = recycle.restore(db, uid, item)
        advance(db, uid)
        audit(db, request, uid, "restore_" + kind)
        write.remember(str(item.version))
    response.headers["ETag"] = _etag(db, uid, item)
    return Result(data=recycle.restored(db, uid, item), trace_id=request.state.trace_id)
