"""Personal library API. The authenticated user, never a request field, owns a book."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import Connection, text

from app.auth import Current, Identity, lock_current, verify_password
from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Database, Problem, Result
from app.library_models import Bookmark, Deletion, Edit, Personal
from app.library_reviews import router as reviews
from app.library_store import (
    active_topics,
    conflict,
    listing,
    merged,
    missing,
    replace_goals,
    resource,
    revision,
    save_material,
)
from app.library_switch import router as changes
from app.week import planning_context
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
router.include_router(reviews)
router.include_router(changes)


def grant(db: Connection) -> None:
    """Additional grants over the shared account, catalog and planning permissions."""
    db.execute(
        text("""
        GRANT INSERT(code,owner_id,library_managed,title,kind,url,source,author,language,cost,
            currency,audience,difficulty,minutes,checked_on,status),
            DELETE,UPDATE(title,kind,url,source,author,language,cost,currency,audience,
            difficulty,minutes,checked_on,status,library_managed,version) ON resources TO skillpath_app;
        GRANT INSERT(code,resource_code,title,position,minutes,device,url,location,unmapped),
            UPDATE(active,position) ON resource_items TO skillpath_app;
        GRANT INSERT ON item_topics TO skillpath_app;
        GRANT SELECT,INSERT,DELETE ON goal_resources TO skillpath_app;
        GRANT SELECT,INSERT(user_id,item_code,position),UPDATE(position,version,updated_at)
            ON library_positions TO skillpath_app;
        GRANT SELECT,INSERT(resource_code,version,snapshot) ON library_versions TO skillpath_app;
        GRANT SELECT,INSERT(user_id,goal_id,ordinal,old_resource,new_resource,start_item_code,reason)
            ON library_changes TO skillpath_app;
        GRANT SELECT,INSERT(submitted_by,operation,target_id,base_version,items),
            UPDATE(items,version,state,decided_at,decided_by,reason,published_codes)
            ON material_reviews TO skillpath_app;
        GRANT UPDATE(primary_resource_code) ON stages TO skillpath_app;
        GRANT UPDATE(item_code,topic_code,completion_rule,reason,device,estimated_min) ON tasks TO skillpath_app;
        GRANT UPDATE(item_code,completion_rule) ON study_sessions TO skillpath_app;
        GRANT UPDATE(item_code) ON study_records TO skillpath_app;
        GRANT UPDATE(item_code) ON difficulties TO skillpath_app;
    """)
    )


def learner(current: Identity) -> int:
    """An administrator can also learn, with the same personal scope as any account."""
    return current.user_id


@router.get("/library/context")
def context(current: Current, request: Request, db: Database) -> Result[dict]:
    uid = learner(current)
    goals = (
        db.execute(
            text("""
        SELECT public_id AS id,title,state,version FROM goals
         WHERE user_id=:uid AND state<>'trashed' ORDER BY state='active' DESC,id
    """),
            {"uid": uid},
        )
        .mappings()
        .all()
    )
    stages = (
        db.execute(
            text("""
        SELECT g.public_id AS goal_id,coalesce(s.ordinal,0) AS ordinal,
               coalesce(s.title,'未分阶段') AS title,s.primary_resource_code AS resource_id
        FROM goals g JOIN task_goals l ON (l.user_id,l.goal_id)=(g.user_id,g.id)
            LEFT JOIN stages s ON (s.user_id,s.goal_id,s.id)=(g.user_id,g.id,l.stage_id)
        WHERE g.user_id=:uid AND g.state='active' AND NOT l.skipped
        GROUP BY g.public_id,s.id ORDER BY g.public_id,s.ordinal
    """),
            {"uid": uid},
        )
        .mappings()
        .all()
    )
    difficulties = (
        db.execute(
            text(f"""
        SELECT d.id,coalesce(d.topic_code,t.topic_code) AS topic_id,t.title
        FROM difficulties d LEFT JOIN tasks t ON (t.user_id,t.id)=(d.user_id,d.task_id)
        WHERE d.user_id=:uid AND d.state='open' AND {VISIBLE_SOURCE}
          AND (coalesce(d.topic_code,t.topic_code) IS NOT NULL
            OR t.title IN ('读取表格','筛选数据','写入工作表','分组汇总','批量导出'))
        ORDER BY d.created_at DESC
    """),
            {"uid": uid},
        )
        .mappings()
        .all()
    )
    return Result(
        data={
            "goals": [dict(g) for g in goals],
            "topics": active_topics(db),
            "stages": [dict(s) for s in stages],
            "difficulties": [dict(d) for d in difficulties],
        },
        trace_id=request.state.trace_id,
    )


@router.get("/resources")
def resources(
    current: Current,
    request: Request,
    db: Database,
    scope: Literal["mine", "public", "private", "all"] = "all",
    goal_id: UUID | None = None,
    topic_id: str | None = None,
    q: Annotated[str, Query(max_length=200)] = "",
    kind: str | None = None,
    language: str | None = None,
    difficulty: Annotated[int | None, Query(ge=1, le=5)] = None,
    max_cost: Annotated[float | None, Query(ge=0, le=9999999999)] = None,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
) -> Result[dict]:
    uid = learner(current)
    if goal_id and not db.scalar(
        text("""
        SELECT 1 FROM goals WHERE public_id=:goal AND user_id=:uid AND state<>'trashed'
    """),
        {"uid": uid, "goal": goal_id},
    ):
        raise missing()
    data = listing(
        db,
        uid,
        scope=scope,
        goal_id=goal_id,
        topic_id=topic_id,
        q=q,
        kind=kind,
        language=language,
        difficulty=difficulty,
        max_cost=max_cost,
        page=page,
    )
    return Result(data=data, trace_id=request.state.trace_id)


@router.get("/resources/{code}")
def detail(
    code: str, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    data = resource(db, learner(current), code)
    response.headers["ETag"] = revision(data)
    return Result(data=data, trace_id=request.state.trace_id)


@router.post("/resources", status_code=201)
def create(
    body: Personal, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = learner(current)
    write = begin_write(request, response, db, uid, body)
    code = write.replay
    if not code:
        lock_current(db, request, current)
        planning_context(db, uid, write=True)
        code = save_material(db, uid, body, verified=body.verified)
        replace_goals(db, uid, code, body.goal_ids)
        write.remember(code)
    response.headers["Location"] = f"/api/v1/resources/{code}"
    return detail(code, current, request, response, db)


@router.patch("/resources/{code}")
def edit(
    code: str, body: Edit, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = learner(current)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        lock_current(db, request, current)
        planning_context(db, uid, write=True)
        old = resource(db, uid, code, own=True, lock=True)
        check_version(request, revision(old))
        if body.goal_ids is not None:
            replace_goals(db, uid, code, body.goal_ids)
        if body.model_fields_set == {"goal_ids"}:
            db.execute(
                text("UPDATE resources SET version=version+1 WHERE code=:code AND owner_id=:uid"),
                {"code": code, "uid": uid},
            )
        else:
            new = merged(old, body)
            verified = body.verified
            if verified is None:
                old_links = (old["url"], *(i["url"] for i in old["items"]))
                verified = old["status"] == "published" and new.links() == old_links
            save_material(db, uid, new, old, verified=verified)
            db.execute(
                text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"),
                {"uid": uid},
            )
        write.remember(code)
    return detail(code, current, request, response, db)


@router.patch("/resources/{code}/items/{item_id}/position")
def bookmark(
    code: str,
    item_id: str,
    body: Bookmark,
    current: Current,
    request: Request,
    response: Response,
    db: Database,
) -> Result[dict]:
    uid = learner(current)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        lock_current(db, request, current)
        doc = resource(db, uid, code, lock=True)
        item = next((i for i in doc["items"] if i["id"] == item_id), None)
        if not item:
            raise missing()
        if doc["status"] == "withdrawn":
            raise conflict()
        check_version(request, item["position_etag"])
        db.execute(
            text("""
            INSERT INTO library_positions(user_id,item_code,position) VALUES(:uid,:item,:position)
            ON CONFLICT(user_id,item_code) DO UPDATE SET position=excluded.position,
                version=library_positions.version+1,updated_at=clock_timestamp()
        """),
            {"uid": uid, "item": item_id, "position": body.position},
        )
        write.remember(item_id)
    return detail(code, current, request, response, db)


@router.get("/resources/{code}/history")
def history(code: str, current: Current, request: Request, db: Database) -> Result[dict]:
    uid = learner(current)
    resource(db, uid, code)
    params = {"uid": uid, "code": code}
    versions = db.execute(
        text("""
        SELECT version,saved_at,snapshot FROM library_versions WHERE resource_code=:code
            ORDER BY version DESC
    """),
        params,
    ).mappings()
    # History is for reference, never a way to reopen a withdrawn URL.
    archived = []
    for row in versions:
        snapshot = row["snapshot"]
        archived.append(
            {
                "version": row["version"],
                "saved_at": row["saved_at"],
                "title": snapshot["title"],
                "items": [
                    {"id": i["id"], "title": i["title"], "location": i["location"]}
                    for i in snapshot["items"]
                ],
            }
        )
    records = (
        db.execute(
            text("""
        SELECT h.public_id AS id,h.local_day,h.duration_sec,h.position,i.title,i.location
        FROM study_records h JOIN resource_items i ON i.code=h.item_code
        WHERE h.user_id=:uid AND i.resource_code=:code AND h.deleted_at IS NULL
        ORDER BY h.occurred_at DESC,h.id DESC
    """),
            params,
        )
        .mappings()
        .all()
    )
    bookmarks = (
        db.execute(
            text("""
        SELECT p.position,i.title,i.location FROM library_positions p
            JOIN resource_items i ON i.code=p.item_code
            WHERE p.user_id=:uid AND i.resource_code=:code AND p.position<>'' ORDER BY p.updated_at DESC
    """),
            params,
        )
        .mappings()
        .all()
    )
    swaps = (
        db.execute(
            text("""
        SELECT g.title AS goal,c.ordinal,old.title AS old_title,new.title AS new_title,c.reason,
            i.title AS start_title,c.created_at FROM library_changes c
            JOIN goals g ON (g.user_id,g.id)=(c.user_id,c.goal_id)
            LEFT JOIN resources old ON old.code=c.old_resource AND (old.owner_id IS NULL OR old.owner_id=c.user_id)
            LEFT JOIN resources new ON new.code=c.new_resource AND (new.owner_id IS NULL OR new.owner_id=c.user_id)
            LEFT JOIN resource_items i ON i.code=c.start_item_code AND i.resource_code=new.code
        WHERE c.user_id=:uid AND :code IN (c.old_resource,c.new_resource)
        ORDER BY c.created_at DESC
    """),
            params,
        )
        .mappings()
        .all()
    )
    return Result(
        data={
            "versions": archived,
            "records": list(map(dict, records)),
            "positions": list(map(dict, bookmarks)),
            "changes": list(map(dict, swaps)),
        },
        trace_id=request.state.trace_id,
    )


# Exactly the goals whose route options or material references are changed on removal.
_USING_RESOURCE = """
    WHERE g.user_id=:uid AND (
      EXISTS (SELECT FROM jsonb_each_text(g.route_options->'selected_resources') WHERE value=:code)
      OR EXISTS (SELECT FROM stages s WHERE s.user_id=:uid AND s.goal_id=g.id AND s.primary_resource_code=:code)
      OR EXISTS (SELECT FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        JOIN resource_items i ON i.code=t.item_code
        WHERE l.user_id=:uid AND l.goal_id=g.id AND i.resource_code=:code))
"""


def deletion_impact(db: Connection, uid: int, code: str, *, lock: bool = False) -> dict:
    params = {"uid": uid, "code": code}
    version = db.scalar(
        text(
            "SELECT version FROM resources WHERE code=:code AND owner_id=:uid"
            + (" FOR UPDATE" if lock else " FOR SHARE")
        ),
        params,
    )
    if version is None:
        raise missing()
    # Bind the decision to identities and versions, not just counts. Editing an
    # existing bookmark or replacing one linked task must invalidate the preview.
    refs = (
        db.execute(
            text(f"""
        WITH chapters AS (SELECT code FROM resource_items WHERE resource_code=:code)
        SELECT
          ARRAY(SELECT goal_id FROM goal_resources
                WHERE user_id=:uid AND resource_code=:code ORDER BY goal_id) AS goals,
          ARRAY(SELECT jsonb_build_array(g.id,g.version) FROM goals g
                {_USING_RESOURCE} ORDER BY g.id) AS route_goals,
          ARRAY(SELECT id FROM stages
                WHERE user_id=:uid AND primary_resource_code=:code ORDER BY id) AS stages,
          ARRAY(SELECT jsonb_build_array(id,item_code,state) FROM tasks
                WHERE user_id=:uid AND item_code IN (SELECT code FROM chapters) ORDER BY id) AS tasks,
          ARRAY(SELECT jsonb_build_array(id,version) FROM study_records
                WHERE user_id=:uid AND item_code IN (SELECT code FROM chapters) ORDER BY id) AS records,
          ARRAY(SELECT jsonb_build_array(id,version,state) FROM study_sessions
                WHERE user_id=:uid AND item_code IN (SELECT code FROM chapters) ORDER BY id) AS sessions,
          ARRAY(SELECT jsonb_build_array(id,version) FROM difficulties
                WHERE user_id=:uid AND item_code IN (SELECT code FROM chapters) ORDER BY id) AS difficulties,
          ARRAY(SELECT jsonb_build_array(item_code,version) FROM library_positions
                WHERE user_id=:uid AND item_code IN (SELECT code FROM chapters) ORDER BY item_code) AS positions,
          ARRAY(SELECT id::text FROM library_changes
                WHERE user_id=:uid AND :code IN (old_resource,new_resource) ORDER BY id) AS changes,
          ARRAY(SELECT version FROM library_versions
                WHERE resource_code=:code ORDER BY version) AS versions
    """),
            params,
        )
        .mappings()
        .one()
    )
    counts = {name: len(items) for name, items in refs.items()}
    counts["open_sessions"] = sum(s[2] in ("running", "paused") for s in refs["sessions"])
    tag = '"impact-' + fingerprint([uid, code, version, dict(refs)]) + '"'
    return {"id": code, "version": version, "impact_etag": tag, **counts}


@router.get("/resources/{code}/deletion-impact")
def impact(
    code: str, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = learner(current)
    lock_current(db, request, current)
    planning_context(db, uid)
    data = deletion_impact(db, uid, code)
    response.headers["ETag"] = data["impact_etag"]
    return Result(data=data, trace_id=request.state.trace_id)


@router.post("/resources/{code}/deletions", status_code=204, response_class=Response)
def delete_private(
    code: str, body: Deletion, current: Current, request: Request, response: Response, db: Database
) -> Response:
    uid = learner(current)
    if not body.confirm:
        raise Problem(422, "VALIDATION_FAILED", "请先核对删除影响并明确确认。")
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        request.app.state.login_limit.check("purge")
        lock_current(db, request, current)
        planning_context(db, uid, write=True)
        counts = deletion_impact(db, uid, code, lock=True)
        check_version(request, counts["impact_etag"])
        if counts["version"] != body.version:
            raise Problem(412, "VERSION_MISMATCH", "资料已变化，请重新查看删除影响。")
        verify_password(db, uid, body.current_password)
        if counts["open_sessions"]:
            raise Problem(409, "SESSION_ACTIVE", "请先结束或放弃使用这份资料的会话。")
        params = {"uid": uid, "code": code}
        db.execute(
            text(
                """
            UPDATE goals g SET version=version+1,updated_at=now(),input_revision=NULL,
              route_options=CASE WHEN route_options ? 'selected_resources'
                THEN jsonb_set(route_options,'{selected_resources}',coalesce(
                    (SELECT jsonb_object_agg(key,value) FROM jsonb_each_text(route_options->'selected_resources')
                     WHERE value<>:code),'{}'::jsonb)) ELSE route_options END
        """
                + _USING_RESOURCE
            ),
            params,
        )
        db.execute(
            text("""
            UPDATE stages SET primary_resource_code=NULL WHERE user_id=:uid AND primary_resource_code=:code
        """),
            params,
        )
        # Only detach the owner's references. Time, results, notes and completed tasks survive.
        for table, assignments in (
            ("tasks", "item_code=NULL,completion_rule=NULL,reason=NULL"),
            (
                "study_sessions",
                "item_code=NULL,completion_rule='原私人材料已删除',version=version+1",
            ),
            ("study_records", "item_code=NULL,version=version+1"),
            ("difficulties", "item_code=NULL,version=version+1"),
        ):
            db.execute(
                text(f"""UPDATE {table} SET {assignments}
                WHERE user_id=:uid AND item_code IN (SELECT code FROM resource_items WHERE resource_code=:code)
            """),
                params,
            )
        db.execute(text("DELETE FROM resources WHERE owner_id=:uid AND code=:code"), params)
        db.execute(text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), params)
        write.remember(code)
    response.status_code = 204
    return response
