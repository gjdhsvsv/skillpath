"""The database owner opts individual learners into R or W after migration.

A rollback keeps membership (and compatibility reads). Neither account preferences
nor client headers grant access to a rollout. The web role has SELECT only.
"""

from collections.abc import Iterable

from sqlalchemy import Connection, text

from app.http import Problem

FEATURES = frozenset(
    {
        "record_only",
        "route_gaps",
        "resume_v2",
        "browse_events",
        "goal_state",
        "task_marks",
        "material_feedback",
        "lesson_v2",
        "discovery_v2",
        "s4_learning",
        "s5_history",
        "s6_extension",
    }
)


def grant(db: Connection) -> None:
    db.execute(text("GRANT SELECT ON s1_rollout TO skillpath_app"))


def member(db: Connection, uid: int) -> bool:
    return bool(db.scalar(text("SELECT 1 FROM s1_rollout WHERE user_id=:uid"), {"uid": uid}))


def mode(db: Connection, uid: int) -> dict | None:
    row = db.execute(
        text("""
        SELECT write_gate,features FROM s1_rollout WHERE user_id=:uid
    """),
        {"uid": uid},
    ).first()
    if not row:
        return None
    return {"member": True, "features": row.features if row.write_gate else []}


def enabled(db: Connection, uid: int, feature: str) -> bool:
    if feature not in FEATURES:
        raise ValueError("Unknown S1 feature")
    return bool(
        db.scalar(
            text("""
        SELECT write_gate AND :feature=ANY(features) FROM s1_rollout WHERE user_id=:uid
    """),
            {"uid": uid, "feature": feature},
        )
    )


def require_write(db: Connection, uid: int, feature: str) -> None:
    if not enabled(db, uid, feature):
        raise Problem(409, "FEATURE_DISABLED", "当前仅可查看，未保存此次更改。")


def guard_legacy_learning(db: Connection, uid: int) -> None:
    """After account lock and successful receipt replay, protect shared v1 writes.

    A paused member must not fall back to writing via the old goal form or
    timer. Unenrolled learners keep their original flow. Privacy actions, e.g.
    discarding a draft, use their own checks and remain available.
    """
    current = mode(db, uid)
    if current and not current["features"]:
        raise Problem(409, "FEATURE_DISABLED", "当前仅可查看，未保存此次更改。")


def configure(db: Connection, uid: int, *, write: bool, features: Iterable[str] = FEATURES) -> None:
    """Owner-only maintenance operation. Serialize with learner writes and invalidate old tabs."""
    selected = sorted(set(features))
    if not set(selected) <= FEATURES:
        raise ValueError("Unknown S1 feature")
    if not db.scalar(
        text("""
        SELECT id FROM users WHERE id=:uid AND role='learner' AND status='active'
        FOR NO KEY UPDATE
    """),
        {"uid": uid},
    ):
        raise ValueError("Expected one active learner")
    if not member(db, uid) and db.scalar(
        text("SELECT to_regprocedure('map_legacy_routes(bigint,bigint)') IS NOT NULL")
    ):
        db.execute(text("SELECT map_legacy_routes(CAST(:uid AS bigint))"), {"uid": uid})
        if db.scalar(text("SELECT to_regprocedure('map_saved_positions(bigint)') IS NOT NULL")):
            db.execute(text("SELECT map_saved_positions(CAST(:uid AS bigint))"), {"uid": uid})
    db.execute(
        text("""
        INSERT INTO s1_rollout(user_id,write_gate,features)
        VALUES(:uid,:gate,CAST(:features AS text[]))
        ON CONFLICT (user_id) DO UPDATE
        SET write_gate=EXCLUDED.write_gate, features=EXCLUDED.features, generation=s1_rollout.generation+1
        WHERE (s1_rollout.write_gate,s1_rollout.features)
          IS DISTINCT FROM (EXCLUDED.write_gate,EXCLUDED.features)
    """),
        {"uid": uid, "gate": write, "features": selected},
    )
