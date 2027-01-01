"""One exercise per saved mainline and step. Never infer a choice from a view."""

from uuid import UUID

from sqlalchemy import Connection, text

from app.http import Problem
from app.route_v2 import OwnedNode
from app.s1 import enabled

# Bundled monthly examples, independent of external chapter approval. A retired
# group remains a valid key for looking up earlier work but not for new writes.
AVAILABLE = ("01", "02", "03", "04")


def require_group(code: str) -> None:
    if code not in AVAILABLE:
        raise Problem(409, "SOURCE_CHANGED", "这组练习已不可用。已保存的内容仍可查看，请另选练习。")


def read(db: Connection, uid: int, gid: int, node_id: UUID) -> dict:
    row = (
        db.execute(
            text("""
        SELECT x.stamp,coalesce(x.explicit_code,d.exercise_code,w.exercise_code) AS exercise_code
          FROM practice_positions x
          JOIN goal_resumes p USING(user_id,goal_id)
          LEFT JOIN practice_drafts d ON (x.user_id,x.goal_id,x.node_id,x.draft_id)
              =(d.user_id,d.goal_id,d.node_id,d.draft_id)
          LEFT JOIN node_notes w ON (x.user_id,x.goal_id,x.node_id,x.work_id)
              =(w.user_id,w.goal_id,w.node_id,w.id) AND w.deleted_at IS NULL
         WHERE x.user_id=:uid AND x.goal_id=:gid AND x.node_id=:node AND p.deleted_at IS NULL
    """),
            {"uid": uid, "gid": gid, "node": node_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else {"stamp": None, "exercise_code": None}


def remember(
    db: Connection,
    node: OwnedNode,
    *,
    work: UUID | None = None,
    draft: str | None = None,
    explicit: str | None = None,
    resume_id: UUID | None = None,
) -> UUID | None:
    """Keep practice and position in one transaction, without moving a different step.

    Actual work may be saved independently of the mainline, e.g. from an
    older tab. A missing, replaced or trashed mainline must not be recreated.
    """
    uid = node.user_id
    if not enabled(db, uid, "resume_v2") or not enabled(db, uid, "lesson_v2"):
        return None
    return db.scalar(
        text("""
        INSERT INTO practice_positions AS x(user_id,goal_id,node_id,explicit_code,work_id,draft_id)
        SELECT p.user_id,p.goal_id,p.node_id,:explicit,:work,d.draft_id
          FROM goal_resumes p
          LEFT JOIN practice_drafts d ON (d.user_id,d.goal_id,d.node_id)=(p.user_id,p.goal_id,p.node_id)
             AND d.exercise_code=:draft AND d.draft_id IS NOT NULL
         WHERE p.user_id=:uid AND p.goal_id=:gid AND p.node_id=:node AND p.deleted_at IS NULL
           AND (CAST(:resume AS uuid) IS NULL OR p.id=:resume)
           AND (CAST(:draft AS text) IS NULL OR d.draft_id IS NOT NULL)
        ON CONFLICT(user_id,goal_id,node_id) DO UPDATE
           SET explicit_code=EXCLUDED.explicit_code,work_id=EXCLUDED.work_id,
               draft_id=EXCLUDED.draft_id,chosen_at=EXCLUDED.chosen_at,stamp=EXCLUDED.stamp
        RETURNING stamp
    """),
        {
            "uid": uid,
            "gid": node.goal_id,
            "node": node.id,
            "work": work,
            "draft": draft,
            "explicit": explicit,
            "resume": resume_id,
        },
    )
