"""Remember declined model preferences and review only main session completions."""

from alembic import op

revision = "0018_privacy_reviews"
down_revision = "0017_profile_review"


def _event_kinds(*, include_rejection: bool) -> None:
    extra = ",'suggestion_rejection'" if include_rejection else ""
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                            'suggestion','journal_candidate'{extra}) AND object_id ~ '^[0-9a-f-]{{36}}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{{32}}$')
                  OR (kind='inference' AND object_id IN
                        ('preferred_language','media_types','free_only','session_min')))
                ELSE kind IS NULL AND object_id IS NULL END);
    """)


def _review_record(*, sessions_only: bool) -> None:
    # D04 has main session records without a study_sessions row.
    removed = "NEW.source='session' AND " if sessions_only else ""
    remaining = "AND r.source='session'" if sessions_only else ""
    op.execute(f"""
        CREATE OR REPLACE FUNCTION privacy_review_record() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public,pg_temp AS $review$
        BEGIN
            UPDATE knowledge_status k SET needs_review=true,version=version+1,updated_at=now()
             WHERE k.user_id=NEW.user_id AND NOT k.needs_review AND EXISTS (
                SELECT FROM knowledge_evidence e
                 WHERE e.user_id=k.user_id AND e.topic_code=k.topic_code
                   AND NEW.public_id=ANY(e.evidence_refs)
                   AND NOT EXISTS (
                       SELECT FROM study_records r WHERE r.user_id=e.user_id
                         AND r.public_id=ANY(e.evidence_refs) AND r.deleted_at IS NULL));
            IF {removed}NEW.result='completed' AND NEW.recommendation_id IS NULL THEN
                UPDATE tasks SET needs_review=true
                 WHERE user_id=NEW.user_id AND id=NEW.task_id AND state='completed'
                   AND NOT EXISTS (
                       SELECT FROM study_records r WHERE r.user_id=NEW.user_id
                         AND r.task_id=NEW.task_id {remaining} AND r.result='completed'
                         AND r.recommendation_id IS NULL AND r.deleted_at IS NULL);
            END IF;
            RETURN NULL;
        END $review$;
    """)


def upgrade() -> None:
    op.execute("LOCK TABLE profile_suggestions,study_records,tasks IN SHARE ROW EXCLUSIVE MODE")
    _event_kinds(include_rejection=True)
    op.execute("""
        -- Historical decisions are collected by the source snapshot only. An
        -- upgraded recovery copy must not mint events outside the signed log.
        CREATE FUNCTION privacy_model_rejection() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,public,pg_temp AS $reject$
        BEGIN
            IF TG_RELID<>'public.profile_suggestions'::regclass THEN RAISE EXCEPTION 'Invalid source'; END IF;
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            INSERT INTO public.privacy_events(subject,action,kind,object_id,effective_at)
                SELECT public_id,'purge','suggestion_rejection',NEW.id::text,
                       coalesce(NEW.decided_at,clock_timestamp())
                  FROM public.users WHERE id=NEW.user_id;
            RETURN NULL;
        END $reject$;
        REVOKE EXECUTE ON FUNCTION privacy_model_rejection() FROM PUBLIC;
        CREATE TRIGGER privacy_rejection AFTER UPDATE OF state ON profile_suggestions
            FOR EACH ROW WHEN (NEW.source='model' AND NEW.state='rejected' AND OLD.state<>'rejected')
            EXECUTE FUNCTION privacy_model_rejection();
    """)
    _review_record(sessions_only=True)
    op.execute("""
        -- Repair only the old false negative with both kinds of evidence still
        -- present. Never guess from a missing row or override a later user review.
        WITH lost AS (
            SELECT user_id,task_id,max(deleted_at) FILTER (WHERE source='session') AS removed_at
              FROM study_records
             WHERE task_id IS NOT NULL AND result='completed' AND recommendation_id IS NULL
             GROUP BY user_id,task_id
            HAVING bool_or(source='session' AND deleted_at IS NOT NULL)
               AND NOT bool_or(source='session' AND deleted_at IS NULL)
               AND bool_or(source IN ('manual','journal') AND deleted_at IS NULL)
        ), repaired AS (
            UPDATE tasks t SET needs_review=true FROM lost l
             WHERE (t.user_id,t.id)=(l.user_id,l.task_id) AND t.state='completed' AND NOT t.needs_review
               AND NOT EXISTS (
                   SELECT FROM request_keys k WHERE k.user_id=t.user_id AND k.created_at>=l.removed_at
                     AND k.result_ref=t.public_id::text
                     AND lower(k.operation)='post /api/v1/me/task-reviews/'||t.public_id||'/decisions')
             RETURNING t.user_id
        )
        UPDATE planning_state SET revision=revision+1 WHERE user_id IN (SELECT user_id FROM repaired);
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE profile_suggestions,study_records,tasks,privacy_events IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM privacy_events WHERE kind='suggestion_rejection')
               OR EXISTS (SELECT FROM profile_suggestions WHERE source='model' AND state='rejected')
               OR EXISTS (SELECT FROM tasks t JOIN study_records r ON (r.user_id,r.task_id)=(t.user_id,t.id)
                           WHERE t.needs_review AND r.source<>'session' AND r.result='completed')
            THEN
                RAISE EXCEPTION 'Downgrade would weaken a profile or completion review decision.';
            END IF;
        END $guard$;
        DROP TRIGGER privacy_rejection ON profile_suggestions;
        DROP FUNCTION privacy_model_rejection();
    """)
    _event_kinds(include_rejection=False)
    _review_record(sessions_only=False)
