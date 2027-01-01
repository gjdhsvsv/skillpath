"""Browse the public graph with only the signed-in learner's evidence overlaid."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.catalog import Code
from app.goals import owned_goal
from app.http import Database, Problem, Result
from app.route_planner import reviewed_chapters
from app.s1 import member, require_write
from app.week import planning_context
from app.writes import begin_write

router = APIRouter(prefix="/knowledge")
Level = Literal["unknown", "learning", "struggling", "understood", "applied"]
_HIGH = ("understood", "applied")


def s1_grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,DELETE,INSERT(user_id,topic_code) ON s1_topic_marks TO skillpath_app
    """)
    )


def _require_member(db: Database, current: Current) -> None:
    if not member(db, current.user_id):
        raise Problem(404, "NOT_FOUND", "找不到该入口。")


s1_router = APIRouter(
    prefix="/knowledge", dependencies=[Depends(_require_member, scope="function")]
)


class Revisit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    marked: bool


def _opposed_levels(feeling: str | None) -> tuple[str, ...]:
    # Match check_skill_feedback, which handles newly linked records.
    if feeling == "有些困难":
        return _HIGH
    if feeling in ("很顺利", "基本理解"):
        return ("struggling",)
    return ()


def review_changed_feedback(
    db: Connection, uid: int, topics: list[str], previous: str | None, current: str | None
) -> None:
    levels = _opposed_levels(current)
    if not topics or not levels or levels == _opposed_levels(previous):
        return
    db.execute(
        text("""
        UPDATE knowledge_status SET needs_review=true,version=version+1,updated_at=now()
        WHERE user_id=:uid AND topic_code=ANY(:topics) AND level=ANY(:levels) AND NOT needs_review
    """),
        {"uid": uid, "topics": topics, "levels": list(levels)},
    )


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    progress_version: int = Field(ge=0, strict=True)
    level: Level
    reason: str = Field(min_length=1, max_length=800)
    evidence_refs: list[UUID] = Field(default_factory=list, max_length=25)
    confirm_conflict: bool = False
    review_requested: bool = False


def _scope(db: Connection, uid: int, key: UUID) -> set[str]:
    gid, goal = owned_goal(db, uid, key)
    codes = set(goal.options.target_topic_ids)
    if goal.template_id:
        for stage in (
            db.scalar(
                text("SELECT stages FROM goal_templates WHERE code=:code"),
                {"code": goal.template_id},
            )
            or []
        ):
            codes.update(stage["topics"])
    codes.update(
        db.scalars(
            text("""
        SELECT t.topic_code FROM task_goals l JOIN tasks t ON (l.user_id,l.task_id)=(t.user_id,t.id)
        WHERE l.user_id=:uid AND l.goal_id=:gid AND NOT l.removed AND t.topic_code IS NOT NULL
    """),
            {"uid": uid, "gid": gid},
        )
    )
    return set(
        db.scalars(
            text("""
        WITH RECURSIVE scoped(code) AS (
            SELECT code FROM topics WHERE code=ANY(:targets)
            UNION
            SELECT from_code FROM topic_edges JOIN scoped ON to_code=scoped.code WHERE kind='required'
        ) SELECT code FROM scoped
    """),
            {"targets": list(codes)},
        )
    )


_NODES = """
    SELECT t.code AS id,t.domain_id,t.name,t.description,t.minutes,t.difficulty,
           coalesce(k.level,'unknown') AS level,coalesce(k.version,0) AS progress_version,
           coalesce(k.needs_review,false) AS needs_review,coalesce(k.review_requested,false) AS review_requested,
           k.updated_at
      FROM topics t JOIN learning_domains d ON d.code=t.domain_id
      LEFT JOIN knowledge_status k ON k.topic_code=t.code AND k.user_id=:uid
     WHERE d.active AND t.active
"""

_FACT_NODES = """
    SELECT t.code AS id,t.domain_id,t.name,t.description,t.minutes,t.difficulty,
           m.created_at IS NOT NULL AS marked,m.created_at AS marked_at
      FROM topics t JOIN learning_domains d ON d.code=t.domain_id
      LEFT JOIN s1_topic_marks m ON m.topic_code=t.code AND m.user_id=:uid
     WHERE d.active AND t.active
"""


@s1_router.get("/graph")
@router.get("/graph")
def graph(
    request: Request,
    current: Current,
    db: Database,
    domain_id: Code | None = None,
    goal_id: UUID | None = None,
    focus_topic_id: Code | None = None,
) -> Result[dict]:
    uid = current.user_id
    scope = _scope(db, uid, goal_id) if goal_id else None
    query = _FACT_NODES if member(db, uid) else _NODES
    nodes = [
        dict(t)
        for t in db.execute(text(query + " ORDER BY t.name,t.code"), {"uid": uid}).mappings()
        if (not domain_id or t["domain_id"] == domain_id) and (scope is None or t["id"] in scope)
    ]
    codes = [n["id"] for n in nodes]
    if focus_topic_id and focus_topic_id not in codes:
        raise Problem(404, "NOT_FOUND", "当前范围内没有这个知识点。")
    edges = db.execute(
        text("""
        SELECT from_code AS source,to_code AS target,kind FROM topic_edges
        WHERE from_code=ANY(:codes) AND to_code=ANY(:codes) ORDER BY kind,from_code,to_code
    """),
        {"codes": codes},
    ).mappings()
    return Result(
        data={"nodes": nodes, "edges": [dict(e) for e in edges], "focus_topic_id": focus_topic_id},
        trace_id=request.state.trace_id,
    )


def _node(db: Connection, uid: int, topic_id: str, *, facts: bool = False):
    query = _FACT_NODES if facts else _NODES
    row = (
        db.execute(text(query + " AND t.code=:topic"), {"uid": uid, "topic": topic_id})
        .mappings()
        .first()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这个知识点。")
    return dict(row)


def _detail(
    db: Connection,
    uid: int,
    topic_id: str,
    goal_id: UUID | None = None,
    for_goal_id: UUID | None = None,
) -> dict:
    facts = member(db, uid)
    node = _node(db, uid, topic_id, facts=facts)
    if goal_id and topic_id not in _scope(db, uid, goal_id):
        raise Problem(404, "NOT_FOUND", "该知识点不在当前目标中。")
    params = {"uid": uid, "topic": topic_id, "goal": goal_id, "facts": facts}

    def rows(sql: str):
        return [dict(r) for r in db.execute(text(sql), params).mappings()]

    node["links"] = rows("""
        SELECT e.from_code AS source,e.to_code AS target,e.kind,n.name FROM topic_edges e
        JOIN topics n ON n.code=CASE WHEN e.from_code=:topic THEN e.to_code ELSE e.from_code END
        JOIN learning_domains d ON d.code=n.domain_id
        WHERE n.active AND d.active AND :topic IN (e.from_code,e.to_code) ORDER BY e.kind,n.name
    """)
    node["tasks"] = rows("""
        SELECT t.public_id AS id,t.title,
               CASE WHEN coalesce(p.needs_review,t.needs_review) THEN 'review'
                    WHEN p.completed THEN 'completed' WHEN p.completed=false THEN 'pending'
                    ELSE t.state END AS state,
               g.public_id AS goal_id,g.title AS goal,l.skipped
          FROM tasks t JOIN task_goals l ON (l.task_id,l.user_id)=(t.id,t.user_id)
          JOIN goals g ON (g.id,g.user_id)=(l.goal_id,l.user_id)
          LEFT JOIN route_task_progress() p ON :facts
            AND (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
         WHERE t.user_id=:uid AND t.topic_code=:topic AND NOT l.removed AND g.state<>'trashed'
           AND (CAST(:goal AS uuid) IS NULL OR g.public_id=:goal) ORDER BY g.id,l.ordinal
    """)
    if facts:
        # Old labels, conflicting assessments and original wording remain an
        # explicitly historical view. Deleted sources are not navigable links.
        previous = rows("""
            SELECT level,updated_at FROM knowledge_status
             WHERE user_id=:uid AND topic_code=:topic
        """)
        node["history"] = {
            "status": previous[0] if previous else None,
            "evidence": rows("""
                SELECT e.id,e.level,e.reason,e.created_at,
                       ARRAY(SELECT r.public_id FROM study_records r
                             WHERE r.user_id=e.user_id AND r.deleted_at IS NULL
                               AND r.public_id=ANY(e.evidence_refs)
                             ORDER BY r.public_id) AS evidence_refs
                  FROM knowledge_evidence e
                 WHERE e.user_id=:uid AND e.topic_code=:topic
                 ORDER BY e.created_at DESC,e.id
            """),
        }
    else:
        node["evidence"] = rows("""
            SELECT id,level,reason,created_at,evidence_refs FROM knowledge_evidence
            WHERE user_id=:uid AND topic_code=:topic ORDER BY created_at DESC
        """)
    node["records"] = rows("""
        SELECT r.public_id AS id,r.local_day,r.title,r.feeling,r.result,r.duration_sec
          FROM record_topics l JOIN study_records r ON (r.user_id,r.id)=(l.user_id,l.record_id)
         WHERE l.user_id=:uid AND l.topic_code=:topic AND r.deleted_at IS NULL
           AND (CAST(:goal AS uuid) IS NULL OR EXISTS (
             SELECT 1 FROM record_goals rg JOIN goals g ON (g.user_id,g.id)=(rg.user_id,rg.goal_id)
             WHERE rg.user_id=:uid AND rg.record_id=r.id AND g.public_id=:goal))
         ORDER BY r.local_day DESC,r.id DESC LIMIT 100
    """)
    # Adding a new topic is distinct from filtering existing evidence by goal.
    selection = owned_goal(db, uid, for_goal_id)[1] if for_goal_id else None
    node["materials"] = [
        c.material().model_dump(mode="json")
        for c in reviewed_chapters(db, uid, topic_ids=[topic_id]).values()
        if c.topic_id == topic_id
        and (
            not selection
            or (selection.domain_id == node["domain_id"] and c.fits(selection.options))
        )
    ]
    return node


@s1_router.get("/topics/{topic_id}")
@router.get("/topics/{topic_id}")
def detail(
    topic_id: Code,
    request: Request,
    current: Current,
    db: Database,
    goal_id: UUID | None = None,
    for_goal_id: UUID | None = None,
) -> Result[dict]:
    return Result(
        data=_detail(db, current.user_id, topic_id, goal_id, for_goal_id),
        trace_id=request.state.trace_id,
    )


@s1_router.put("/topics/{topic_id}/revisit")
def revisit(
    topic_id: Code,
    body: Revisit,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    """A personal bookmark with no scheduling, evidence or progress side effects."""
    uid = current.user_id
    lock_current(db, request, current)
    _node(db, uid, topic_id, facts=True)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        require_write(db, uid, "resume_v2")
        if body.marked:
            command = """
                INSERT INTO s1_topic_marks(user_id,topic_code) VALUES(:uid,:topic)
                ON CONFLICT (user_id,topic_code) DO NOTHING
            """
        else:
            command = "DELETE FROM s1_topic_marks WHERE user_id=:uid AND topic_code=:topic"
        db.execute(text(command), {"uid": uid, "topic": topic_id})
        write.remember(topic_id)
    # A retry after unmarking must never restore the removed mark.
    return Result(data=_node(db, uid, topic_id, facts=True), trace_id=request.state.trace_id)


@router.post("/topics/{topic_id}/assessments", status_code=201)
def assess(
    topic_id: Code,
    body: Assessment,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    if member(db, uid):
        raise Problem(
            409, "CLIENT_UPGRADE_REQUIRED", "知识等级已停止更新，可在知识点中标记想再看。"
        )
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        planning_context(db, uid, write=True)
        node = _node(db, uid, topic_id)
        if body.progress_version != node["progress_version"]:
            raise Problem(409, "VERSION_MISMATCH", "知识依据已变化，请核对最新判断。")
        params = {
            "uid": uid,
            "topic": topic_id,
            "level": body.level,
            "reason": body.reason,
            "refs": body.evidence_refs,
            "review": body.review_requested,
        }
        evidence = db.execute(
            text("""
            SELECT r.feeling FROM study_records r
              JOIN record_topics t ON (t.user_id,t.record_id)=(r.user_id,r.id)
            WHERE r.user_id=:uid AND r.deleted_at IS NULL AND t.topic_code=:topic
              AND r.public_id=ANY(:refs)
        """),
            params,
        ).all()
        if len(evidence) != len(body.evidence_refs):
            raise Problem(422, "INVALID_REFERENCE", "只可引用本人关于这个知识点的有效记录。")
        conflict = (
            node["needs_review"]
            or (node["level"] in _HIGH and body.level == "struggling")
            or (node["level"] == "struggling" and body.level in _HIGH)
            or any(body.level in _opposed_levels(e.feeling) for e in evidence)
        ) and not body.confirm_conflict
        ref = db.scalar(
            text("""
            INSERT INTO knowledge_evidence(user_id,topic_code,level,reason,evidence_refs)
            VALUES (:uid,:topic,:level,:reason,:refs) RETURNING id
        """),
            params,
        )
        db.execute(
            text("""
            INSERT INTO knowledge_status(user_id,topic_code,level,needs_review,review_requested)
            VALUES (:uid,:topic,:chosen,:conflict,:review)
            ON CONFLICT(user_id,topic_code) DO UPDATE SET level=EXCLUDED.level,
                needs_review=EXCLUDED.needs_review, review_requested=EXCLUDED.review_requested,
                version=knowledge_status.version+1,updated_at=now()
        """),
            {**params, "conflict": conflict, "chosen": node["level"] if conflict else body.level},
        )
        write.remember(str(ref))
    return Result(data=_detail(db, uid, topic_id), trace_id=request.state.trace_id)
