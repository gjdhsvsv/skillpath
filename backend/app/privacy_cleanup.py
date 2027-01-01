"""Owner-only maintenance. No web route, scheduler or connection is created on import."""

import secrets
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import Connection, text

from app.accounts import stop_services
from app.auth import hasher
from app.plans import advance
from app.privacy_purge import purge
from app.privacy_recycle import Kind, find, recycled
from app.profile import discard_profile_reviews


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    event_id: UUID
    subject: UUID
    action: Literal["close", "reverse", "restrict", "revoke", "purge", "erase"]
    kind: (
        Kind
        | Literal[
            "resource",
            "inference",
            "suggestion",
            "suggestion_rejection",
            "journal_candidate",
            "browsing_preference",
            "browsing_event",
            "goal_resume",
            "node_item",
            "revisit_mark",
            "material_vote",
            "discovery_draft",
            "discovery_favorite",
            "practice_draft",
            "draft_alias",
            "goal_draft",
        ]
        | None
    )
    object_id: str | None
    effective_at: AwareDatetime


def require_owner(db: Connection) -> None:
    if not db.scalar(
        text("""
        SELECT current_user=session_user AND current_user<>'skillpath_app'
           AND current_user=pg_get_userbyid(relowner)
        FROM pg_catalog.pg_class WHERE oid='public.privacy_origin'::regclass
    """)
    ):
        raise PermissionError("仅限数据库维护人员。")


def decisions(db: Connection, *, subject: UUID | None = None) -> list[Event]:
    require_owner(db)
    return [
        Event.model_validate(row)
        for row in db.execute(
            text("""
        SELECT event_id,subject,action,kind,object_id,effective_at FROM privacy_events
        WHERE CAST(:subject AS uuid) IS NULL OR subject=:subject ORDER BY sequence
    """),
            {"subject": subject},
        ).mappings()
    ]


def due_subjects(db: Connection, limit: int) -> list[UUID]:
    require_owner(db)
    # Plan cleanup by owner, never by a reused numeric identity from a backup.
    return list(
        db.scalars(
            text("""
        SELECT public_id FROM users u
         WHERE (u.status='closing' AND u.closing_at<=statement_timestamp()-interval '168 hours')
            OR u.id IN (
                SELECT user_id FROM goals WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM study_records WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM journals WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM outcomes WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM goal_uses WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM goal_resumes WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM node_notes WHERE deleted_at<=statement_timestamp()-interval '720 hours'
                UNION SELECT user_id FROM browsing_events WHERE expires_at<=statement_timestamp())
         ORDER BY closing_at NULLS LAST,id LIMIT :limit
    """),
            {"limit": limit},
        )
    )


def _erase(db: Connection, uid: int) -> None:
    # The user and planning rows are already locked. Account, invitation and review
    # audits have nullable actors. Owned documents cascade, public publications do not.
    args = {"uid": uid}
    db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
    db.execute(
        text("""
        UPDATE ai_calls SET user_id=NULL,source_id=NULL,base_url=NULL,response_model=NULL,
            error_code=NULL,auth_rev=0,source_version=0,
            state=CASE WHEN state='reserved' THEN 'cancelled'
                       WHEN state='running' THEN 'uncertain' ELSE state END
         WHERE user_id=:uid
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE invite_codes SET revoked_at=clock_timestamp()
        WHERE issuer_id=:uid AND revoked_at IS NULL AND used_count<max_uses
    """),
        args,
    )
    db.execute(
        text("""
        DELETE FROM material_reviews WHERE submitted_by=:uid AND state<>'published'
    """),
        args,
    )
    # Clear non-cascading M1 references before the user and their owned resources.
    for table in ("login_sessions", "study_records", "task_links", "task_goals", "tasks", "goals"):
        db.execute(text(f"DELETE FROM {table} WHERE user_id=:uid"), args)
    db.execute(text("DELETE FROM users WHERE id=:uid"), args)


def _lock(db: Connection, subject: UUID) -> int | None:
    uid = db.scalar(
        text("SELECT id FROM users WHERE public_id=:subject FOR UPDATE"), {"subject": subject}
    )
    if uid is not None:
        db.execute(
            text("SELECT user_id FROM planning_state WHERE user_id=:uid FOR UPDATE"), {"uid": uid}
        )
    return uid


def cleanup_subject(db: Connection, subject: UUID, *, item_limit: int = 100) -> tuple[int, int]:
    """One short transaction per subject. The caller controls the commit boundary."""
    require_owner(db)
    uid = _lock(db, subject)
    if uid is None:
        return 0, 0
    # Keep this check after the account lock, including after waiting for a reversal.
    if db.scalar(
        text("""
        SELECT status='closing' AND closing_at+interval '168 hours'<=clock_timestamp()
          FROM users WHERE id=:uid
    """),
        {"uid": uid},
    ):
        _erase(db, uid)
        return 1, 0
    removed = 0
    for candidate in recycled(db, uid, None, item_limit, 0, due=True):
        row = find(db, uid, candidate.kind, candidate.id, lock=True)
        if row and row.expired:
            purge(db, uid, row, maintenance=True)
            removed += 1
    for table, condition in (
        ("node_notes", "deleted_at<=clock_timestamp()-interval '720 hours'"),
        ("goal_resumes", "deleted_at<=clock_timestamp()-interval '720 hours'"),
        ("browsing_events", "expires_at<=clock_timestamp()"),
    ):
        if removed >= item_limit:
            break
        removed += len(
            db.execute(
                text(f"""
            DELETE FROM {table} WHERE user_id=:uid AND id IN (
                SELECT id FROM {table} WHERE user_id=:uid AND {condition}
                ORDER BY id LIMIT :amount
            ) RETURNING id
        """),
                {"uid": uid, "amount": item_limit - removed},
            ).all()
        )
    if removed:
        advance(db, uid)
    return 0, removed


def _forget_resource(db: Connection, uid: int, code: str) -> None:
    # Replay the material owner's committed erasure against an older, isolated snapshot.
    args = {"uid": uid, "code": code}
    if not db.scalar(
        text("""
        SELECT 1 FROM resources WHERE owner_id=:uid AND code=:code FOR UPDATE
    """),
        args,
    ):
        return
    db.execute(
        text("""
        UPDATE goals g SET version=version+1,updated_at=now(),input_revision=NULL,
            route_options=CASE WHEN route_options ? 'selected_resources'
              THEN jsonb_set(route_options,'{selected_resources}',coalesce(
                (SELECT jsonb_object_agg(key,value) FROM jsonb_each_text(route_options->'selected_resources')
                   WHERE value<>:code),'{}'::jsonb)) ELSE route_options END
        WHERE g.user_id=:uid AND
         (EXISTS (SELECT FROM jsonb_each_text(g.route_options->'selected_resources') WHERE value=:code)
          OR EXISTS (SELECT FROM stages s WHERE s.user_id=:uid AND s.goal_id=g.id AND s.primary_resource_code=:code)
          OR EXISTS (SELECT FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
                     JOIN resource_items i ON i.code=t.item_code WHERE l.user_id=:uid AND l.goal_id=g.id
                     AND i.resource_code=:code))
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE stages SET primary_resource_code=NULL WHERE user_id=:uid AND primary_resource_code=:code
    """),
        args,
    )
    for table, changes in (
        ("tasks", "completion_rule=NULL,reason=NULL"),
        ("study_sessions", "completion_rule='原私人材料已删除',version=version+1"),
        ("study_records", "version=version+1"),
        ("difficulties", "version=version+1"),
    ):
        db.execute(
            text(f"""
            UPDATE {table} SET item_code=NULL,{changes} WHERE user_id=:uid
             AND item_code IN (SELECT code FROM resource_items WHERE resource_code=:code)
        """),
            args,
        )
    db.execute(text("DELETE FROM resources WHERE owner_id=:uid AND code=:code"), args)
    advance(db, uid)


def _disable_inference(db: Connection, uid: int, category: str) -> None:
    # As in profile.save_profile, leave manual preferences alone and retire any
    # prior decision. Restoring a snapshot cannot grant a fresh opt-in.
    args = {"uid": uid, "category": category}
    db.execute(
        text("""
        INSERT INTO learner_profiles(user_id,disabled_inferences) VALUES(:uid,ARRAY[CAST(:category AS text)])
        ON CONFLICT(user_id) DO UPDATE SET version=learner_profiles.version+1,
            disabled_inferences=ARRAY(
                SELECT k FROM unnest(learner_profiles.disabled_inferences || excluded.disabled_inferences)
                AS keys(k) ORDER BY k)
          WHERE NOT :category=ANY(learner_profiles.disabled_inferences)
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE profile_suggestions SET state='superseded',version=version+1,decided_at=clock_timestamp()
         WHERE user_id=:uid AND preference_key=:category AND state IN ('pending','accepted','edited')
    """),
        args,
    )


def _purged(db: Connection, uid: int, event: Event) -> None:
    kind = event.kind
    if not kind or not event.object_id:
        raise ValueError("清理记录不完整。")
    if kind == "resource":
        _forget_resource(db, uid, event.object_id)
        return
    if kind in ("draft_alias", "goal_draft"):
        command = (
            "DELETE FROM edit_drafts"
            if kind == "goal_draft"
            else "UPDATE edit_drafts SET draft_alias=NULL, draft_alias_version=draft_alias_version+1"
        )
        db.execute(
            text(command + " WHERE user_id=:uid AND id=:id"),
            {"uid": uid, "id": UUID(event.object_id)},
        )
        return
    if kind == "practice_draft":
        db.execute(
            text("""
            UPDATE practice_drafts SET version=version+1,draft_id=NULL,saved_at=NULL,
                kind=NULL,body=NULL,linked=false,record_id=NULL
              WHERE user_id=:uid AND draft_id=:id
        """),
            {"uid": uid, "id": UUID(event.object_id)},
        )
        return
    if kind == "discovery_draft":
        db.execute(
            text("""
            UPDATE discovery_state SET version=version+1,draft=NULL,draft_id=NULL,
                updated_at=clock_timestamp() WHERE user_id=:uid AND draft_id=:id
        """),
            {"uid": uid, "id": UUID(event.object_id)},
        )
        return
    if kind == "discovery_favorite":
        db.execute(
            text("""
            UPDATE discovery_state SET version=version+1,updated_at=clock_timestamp(),
                favorites=coalesce((SELECT jsonb_agg(value ORDER BY ordinality)
                    FROM jsonb_array_elements(favorites) WITH ORDINALITY
                    WHERE value->>'id'<>:id),'[]'::jsonb)
            WHERE user_id=:uid AND EXISTS(
                SELECT FROM jsonb_array_elements(favorites) WHERE value->>'id'=:id)
        """),
            {"uid": uid, "id": str(UUID(event.object_id))},
        )
        return
    if kind == "browsing_preference":
        value = event.object_id
        if value not in ("on14", "on30", "off14", "off30"):
            raise ValueError("未知浏览设置。")
        args = {
            "uid": uid,
            "at": event.effective_at,
            "days": int(value[-2:]),
            "on": value.startswith("on"),
        }
        db.execute(
            text("""
            INSERT INTO browsing_preferences(user_id,enabled,retention_days,explicit)
            VALUES(:uid,:on,:days,true)
            ON CONFLICT(user_id) DO UPDATE SET enabled=:on,retention_days=:days,explicit=true,
              preference_version=browsing_preferences.preference_version+1,
              history_epoch=browsing_preferences.history_epoch+1
        """),
            args,
        )
        db.execute(
            text("""
            DELETE FROM browsing_events WHERE user_id=:uid AND
              (expires_at<=:at OR opened_at+(:days*interval '24 hours')<=:at)
        """),
            args,
        )
        db.execute(
            text("""
            UPDATE browsing_events SET expires_at=opened_at+(:days*interval '24 hours')
            WHERE user_id=:uid
        """),
            args,
        )
        return
    if kind in ("browsing_event", "node_item", "goal_resume", "revisit_mark", "material_vote"):
        table = {
            "browsing_event": "browsing_events",
            "node_item": "node_notes",
            "goal_resume": "goal_resumes",
            "revisit_mark": "s1_topic_marks",
            "material_vote": "s1_material_feedback",
        }[kind]
        db.execute(
            text(f"DELETE FROM {table} WHERE user_id=:uid AND id=:key"),
            {"uid": uid, "key": UUID(event.object_id)},
        )
        if kind == "browsing_event":
            db.execute(
                text("""
                INSERT INTO browsing_preferences(user_id,history_epoch) VALUES(:uid,2)
                ON CONFLICT(user_id) DO UPDATE SET history_epoch=browsing_preferences.history_epoch+1
            """),
                {"uid": uid},
            )
        return
    if kind == "inference":
        _disable_inference(db, uid, event.object_id)
        if event.object_id == "session_min":
            discard_profile_reviews(db, uid)
        return
    key = UUID(event.object_id)
    if kind in ("suggestion", "suggestion_rejection"):
        if kind == "suggestion_rejection":
            # Keep the history, including any unrelated recommendation or manual override.
            state = db.scalar(
                text("""
                WITH prior AS (
                    SELECT id,user_id,state FROM profile_suggestions
                     WHERE user_id=:uid AND id=:id AND source='model'
                       AND state IN ('pending','accepted','edited') FOR UPDATE
                )
                UPDATE profile_suggestions s SET state='rejected',version=s.version+1,decided_at=:at
                  FROM prior p WHERE (s.user_id,s.id)=(p.user_id,p.id) RETURNING p.state
            """),
                {"uid": uid, "id": key, "at": event.effective_at},
            )
        else:
            state = db.scalar(
                text(
                    "DELETE FROM profile_suggestions WHERE user_id=:uid AND id=:id RETURNING state"
                ),
                {"uid": uid, "id": key},
            )
            # The snapshot may predate acceptance. Do not restore a candidate that
            # could recreate a since-deleted preference in a later session.
            if state is None:
                discard_profile_reviews(db, uid)
        if state in ("accepted", "edited"):
            db.execute(
                text("UPDATE learner_profiles SET version=version+1 WHERE user_id=:uid"),
                {"uid": uid},
            )
        return
    if kind == "journal_candidate":
        db.execute(text("SELECT privacy_forget_candidate(:uid,:id)"), {"uid": uid, "id": key})
        return
    item = find(db, uid, kind, key, lock=True)
    if item is None:
        return
    if not item.deleted_at:
        # The backup may even predate the first move into the recycle bin.
        params = {"uid": uid, "id": key, "at": event.effective_at}
        if kind == "record":
            db.execute(
                text("""
                UPDATE study_records SET deleted_at=:at WHERE user_id=:uid AND public_id=:id
            """),
                params,
            )
        item = item.model_copy(update={"deleted_at": event.effective_at})
    purge(db, uid, item, maintenance=True)
    advance(db, uid)


def _fence(db: Connection, uid: int, action: str, when: datetime) -> None:
    # The account is locked. A closure has its own clock, independent of a
    # credential hold, which can span several incremental restores and a reversal.
    prior = db.execute(
        text("SELECT status,privacy_closure_hold FROM users WHERE id=:uid"), {"uid": uid}
    ).one()
    invalidate = action == "restrict" or (action == "close" and prior.status == "disabled")
    restricted = invalidate or prior.privacy_closure_hold or prior.status == "disabled"
    closing = action == "close" or (prior.status == "closing" and action != "reverse")
    # Use a valid verifier for an unreachable random input longer than any API
    # password. Even administrative reactivation cannot restore an old password.
    args = {
        "uid": uid,
        "action": action,
        "at": when,
        "status": "closing" if closing else "disabled" if restricted else "active",
        "hold": closing and restricted,
        "replacement": hasher.hash(secrets.token_urlsafe(256)) if invalidate else None,
    }
    revision = db.scalar(
        text("""
        UPDATE users SET version=version+1,session_epoch=session_epoch+1,
            status=:status,privacy_closure_hold=:hold,password_hash=coalesce(:replacement,password_hash),
            closing_at=CASE WHEN :action='reverse' THEN NULL WHEN :action='close' THEN :at
                            ELSE closing_at END,
            ai_enabled=false,allow_goal_parse=false,allow_difficulty_review=false,
            goal_target=NULL,review_target=NULL,auth_rev=auth_rev+1,goal_rev=auth_rev+1,
            review_rev=auth_rev+1,allow_group_stats=false,group_rev=group_rev+1
         WHERE id=:uid RETURNING auth_rev
    """),
        args,
    )
    db.execute(text("DELETE FROM login_sessions WHERE user_id=:uid"), args)
    if action == "close":
        stop_services(db, uid, revision)
    else:
        db.execute(text("DELETE FROM service_permissions WHERE user_id=:uid"), args)
        db.execute(text("UPDATE edit_drafts SET candidate=NULL WHERE user_id=:uid"), args)
        db.execute(text("UPDATE difficulties SET suggestion=NULL WHERE user_id=:uid"), args)
        advance(db, uid)
    db.execute(
        text("""
        UPDATE service_drafts SET source_text=NULL,candidate=NULL,version=version+1,
            status='cancelled',error_code='CONSENT_REQUIRED',finished_at=clock_timestamp()
         WHERE user_id=:uid AND status IN ('queued','running','succeeded')
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE review_jobs SET status='cancelled',version=version+1,
            error_code='CONSENT_REQUIRED',finished_at=clock_timestamp()
         WHERE user_id=:uid AND status IN ('queued','running','succeeded')
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE ai_calls SET state=CASE WHEN state='reserved' THEN 'cancelled' ELSE 'uncertain' END
          WHERE user_id=:uid AND state IN ('reserved','running')
    """),
        args,
    )


def replay_events(db: Connection, events: list[Event]) -> int:
    """Apply missing, authenticated events in order before reopening the restored instance."""
    require_owner(db)
    db.execute(text("SET LOCAL skillpath.privacy_replay='on'"))
    applied = 0
    for event in events:
        if not db.scalar(
            text("""
            INSERT INTO privacy_events(event_id,subject,action,kind,object_id,effective_at)
            VALUES(:event_id,:subject,:action,:kind,:object_id,:effective_at)
            ON CONFLICT (event_id) DO NOTHING RETURNING event_id
        """),
            event.model_dump(),
        ):
            continue
        uid = _lock(db, event.subject)
        if uid is not None:
            if event.action == "erase":
                _erase(db, uid)
            elif event.action == "purge":
                _purged(db, uid, event)
            else:
                _fence(db, uid, event.action, event.effective_at)
        applied += 1
    db.execute(text("SET LOCAL skillpath.privacy_replay='off'"))
    return applied
