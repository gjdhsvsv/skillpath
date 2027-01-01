"""Physical removal after the owner, planning state and source row have been locked."""

from sqlalchemy import Connection, text
from sqlalchemy.exc import OperationalError

from app.http import Problem
from app.privacy_recycle import Item, missing
from app.records import sync_inherited_position


def _goal(db: Connection, args: dict) -> None:
    gid = db.scalar(text("SELECT id FROM goals WHERE user_id=:uid AND public_id=:key"), args)
    args = {**args, "gid": gid}
    # A snapshot may predate several renames. Keep only labels still attributable to
    # other goals on that task. No plan is promoted or re-scheduled by this operation.
    db.execute(
        text("""
        UPDATE plan_entries p SET goal_titles=ARRAY(
            SELECT DISTINCT g.title FROM task_goals other JOIN goals g
                ON (g.user_id,g.id)=(other.user_id,other.goal_id)
             WHERE other.user_id=:uid AND other.task_id=p.task_id AND other.goal_id<>:gid
               AND g.title=ANY(p.goal_titles) ORDER BY g.title
        ) WHERE p.user_id=:uid AND EXISTS (
            SELECT FROM task_goals l WHERE l.user_id=:uid AND l.goal_id=:gid AND l.task_id=p.task_id
        )
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE outcomes SET goal_id=NULL,version=version+1 WHERE user_id=:uid AND goal_id=:gid
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE study_records r SET version=version+1 WHERE user_id=:uid AND EXISTS (
            SELECT FROM record_goals g WHERE g.user_id=:uid AND g.goal_id=:gid AND g.record_id=r.id)
    """),
        args,
    )
    db.execute(
        text("""
        DELETE FROM edit_drafts WHERE user_id=:uid AND kind='goal' AND draft_key=CAST(:key AS text)
    """),
        args,
    )
    # Keep the task identity behind independent facts, paused sessions and plan history.
    # Without a goal link it is not a candidate for new scheduling.
    removed = list(
        db.scalars(
            text("""
        DELETE FROM task_goals WHERE user_id=:uid AND goal_id=:gid RETURNING task_id
    """),
            args,
        )
    )
    if removed:
        orphaned = list(
            db.scalars(
                text("""
            SELECT t.id FROM tasks t WHERE user_id=:uid AND t.id=ANY(:removed)
             AND NOT EXISTS (SELECT FROM task_goals l WHERE l.user_id=:uid AND l.task_id=t.id)
        """),
                {**args, "removed": removed},
            )
        )
        if orphaned:
            args["orphaned"] = orphaned
            db.execute(
                text("""
                DELETE FROM task_links WHERE user_id=:uid AND
                    (before_id=ANY(:orphaned) OR after_id=ANY(:orphaned))
            """),
                args,
            )
            db.execute(
                text("""
                DELETE FROM tasks t WHERE user_id=:uid AND t.id=ANY(:orphaned)
                  AND NOT EXISTS (SELECT FROM study_records r WHERE r.user_id=:uid AND r.task_id=t.id)
                  AND NOT EXISTS (SELECT FROM study_sessions s WHERE s.user_id=:uid AND s.task_id=t.id)
                  AND NOT EXISTS (SELECT FROM difficulties d WHERE d.user_id=:uid AND d.task_id=t.id)
                  AND NOT EXISTS (SELECT FROM plan_entries e WHERE e.user_id=:uid AND e.task_id=t.id)
            """),
                args,
            )
    db.execute(text("DELETE FROM goals WHERE user_id=:uid AND id=:gid"), args)


def _retire_reviews(db: Connection, args: dict, *, maintenance: bool) -> None:
    # Workers lock the job before checking its owner. We already hold the owner
    # lock, so never wait for a worker which may be waiting for this transaction.
    try:
        db.execute(
            text("""
            SELECT id FROM review_jobs WHERE user_id=:uid AND source_id=ANY(:reviews)
             FOR UPDATE NOWAIT
        """),
            args,
        )
    except OperationalError as exc:
        if maintenance or getattr(exc.orig, "sqlstate", None) != "55P03":
            raise
        raise Problem(409, "STATE_CONFLICT", "困难分析正在更新，请稍后重新确认删除。") from None
    # The FK will delete the jobs. A late worker can no longer settle the call.
    db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
    db.execute(
        text("""
        UPDATE ai_calls SET
            state=CASE WHEN state='reserved' AND started_at IS NULL THEN 'cancelled'
                       ELSE 'uncertain' END,
            finished_at=CASE WHEN state='reserved' AND started_at IS NULL THEN clock_timestamp() END,
            error_code='SOURCE_CHANGED'
         WHERE user_id=:uid AND purpose='difficulty_review' AND source_id=ANY(:reviews)
           AND state IN ('reserved','running')
    """),
        args,
    )


def _record(db: Connection, args: dict, *, maintenance: bool) -> None:
    row = db.execute(
        text("""
        SELECT id,session_id,source FROM study_records
        WHERE user_id=:uid AND public_id=:key
    """),
        args,
    ).one()
    args = {**args, "rid": row.id, "sid": row.session_id}
    # A pre-upgrade recycle item may have missed the soft-delete trigger.
    # Advance the assessment revision when an evidence link disappears so an
    # older assessment form cannot silently replace the revised judgement.
    db.execute(
        text("""
        UPDATE knowledge_status k SET version=version+1,updated_at=now(),
               needs_review=k.needs_review OR EXISTS (
                 SELECT FROM knowledge_evidence e WHERE e.user_id=k.user_id
                   AND e.topic_code=k.topic_code AND :key=ANY(e.evidence_refs)
                   AND NOT EXISTS (SELECT FROM study_records r WHERE r.user_id=e.user_id
                       AND r.public_id=ANY(e.evidence_refs) AND r.deleted_at IS NULL))
         WHERE k.user_id=:uid AND NOT EXISTS(SELECT FROM s1_rollout WHERE user_id=:uid) AND EXISTS (
           SELECT FROM knowledge_evidence e WHERE e.user_id=k.user_id
             AND e.topic_code=k.topic_code AND :key=ANY(e.evidence_refs))
    """),
        args,
    )
    # Only the session has a cascading review_source FK. Its settled record must
    # retain the opaque recommendation_id so it never counts as a main attempt.
    reviews = list(
        db.scalars(
            text("""
        SELECT id FROM difficulties WHERE user_id=:uid AND (record_id=:rid OR session_id=:sid)
    """),
            args,
        )
    )
    plans = []
    if reviews:
        args["reviews"] = reviews
        if not maintenance and db.scalar(
            text("""
            SELECT 1 FROM study_sessions WHERE user_id=:uid AND recommendation_id=ANY(:reviews)
                AND state IN ('running','paused')
        """),
            args,
        ):
            raise Problem(409, "SESSION_ACTIVE", "请先结束或放弃关联的复习会话，再彻底删除。")
        _retire_reviews(db, args, maintenance=maintenance)
        plans = list(
            db.scalars(
                text("""
            SELECT DISTINCT plan_id FROM plan_entries WHERE user_id=:uid AND recommendation_id=ANY(:reviews)
        """),
                args,
            )
        )
        db.execute(
            text("""
            UPDATE study_sessions SET recommendation_id=NULL,version=version+1
             WHERE user_id=:uid AND recommendation_id=ANY(:reviews) AND state='settled'
        """),
            args,
        )
    db.execute(
        text("""
        DELETE FROM knowledge_evidence WHERE user_id=:uid AND :key=ANY(evidence_refs)
          AND cardinality(array_remove(evidence_refs,:key))=0
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE knowledge_evidence SET evidence_refs=array_remove(evidence_refs,:key),
            reason='部分依据已清理，请核对其余记录。'
         WHERE user_id=:uid AND :key=ANY(evidence_refs)
    """),
        args,
    )
    # Only generated summaries can contain derived excerpts. Independent writing survives.
    db.execute(
        text("""
        UPDATE journals j SET version=version+1,extraction=NULL,extraction_id=NULL,
               title=CASE WHEN source='generated' THEN '原始依据已清理' ELSE title END,
               body=CASE WHEN source='generated' THEN '关联记录已清理，请重新生成。' ELSE body END
        WHERE user_id=:uid AND EXISTS (SELECT FROM journal_records a WHERE a.user_id=:uid
            AND a.record_id=:rid AND a.journal_id=j.id)
    """),
        args,
    )
    if row.source == "session":
        sync_inherited_position(db, args["uid"], args["key"], None)
    db.execute(text("DELETE FROM study_records WHERE user_id=:uid AND id=:rid"), args)
    if row.session_id:
        db.execute(
            text("""
            DELETE FROM study_sessions WHERE user_id=:uid AND id=:sid AND state='settled'
        """),
            args,
        )
    if plans:
        db.execute(
            text("""
            UPDATE weekly_plans p SET scheduled_min=(
                SELECT coalesce(sum(minutes),0) FROM plan_entries e
                 WHERE e.user_id=:uid AND e.plan_id=p.id AND e.change<>'unplaced')
            WHERE p.user_id=:uid AND p.id=ANY(:plans)
        """),
            {**args, "plans": plans},
        )


def purge(db: Connection, uid: int, item: Item, *, maintenance: bool = False) -> None:
    if not item.deleted_at:
        raise missing()
    args = {"uid": uid, "key": item.id}
    if item.kind == "goal":
        _goal(db, args)
    elif item.kind == "use":
        db.execute(text("DELETE FROM goal_uses WHERE user_id=:uid AND id=:key"), args)
    elif item.kind == "record":
        _record(db, args, maintenance=maintenance)
    else:
        db.execute(
            text("""
            DELETE FROM working_drafts WHERE user_id=:uid AND kind=:kind AND draft_key=:draft
        """),
            {**args, "kind": item.kind, "draft": str(item.id)},
        )
        if item.kind == "outcome":
            db.execute(text("DELETE FROM outcomes WHERE user_id=:uid AND id=:key"), args)
        else:
            # privacy_journal_source tracks service job ids before an edit or soft
            # deletion drops extraction_id. Equal text never establishes ownership.
            db.execute(
                text("DELETE FROM journals WHERE user_id=:uid AND id=:key AND kind=:kind"),
                {**args, "kind": item.kind},
            )
    # request_keys stores only hashes and opaque result identifiers. Keep the key as
    # a tombstone so a retry cannot create a second record or restore private text.
