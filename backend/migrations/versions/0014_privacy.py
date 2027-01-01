"""Recovery decisions outlive the account. No private text or internal user ids."""

from alembic import op

revision = "0014_privacy"
down_revision = "0013_services"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE privacy_origin (
            singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
            installation uuid NOT NULL DEFAULT gen_random_uuid()
        );
        INSERT INTO privacy_origin DEFAULT VALUES;
        CREATE TABLE privacy_events (
            sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            subject uuid NOT NULL,
            action text NOT NULL CHECK (action IN
                ('close','reverse','erase','restrict','revoke','purge')),
            kind text,
            object_id text,
            effective_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome')
                    AND object_id::text ~ '^[0-9a-f-]{36}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{32}$'))
                ELSE kind IS NULL AND object_id IS NULL END)
        );
        CREATE INDEX privacy_by_subject ON privacy_events(subject,sequence);
        CREATE INDEX privacy_goal_due ON goals(deleted_at) WHERE deleted_at IS NOT NULL;
        CREATE INDEX privacy_record_due ON study_records(deleted_at) WHERE deleted_at IS NOT NULL;
        CREATE INDEX privacy_journal_due ON journals(deleted_at) WHERE deleted_at IS NOT NULL;
        CREATE INDEX privacy_outcome_due ON outcomes(deleted_at) WHERE deleted_at IS NOT NULL;
        ALTER TABLE tasks ADD COLUMN needs_review boolean NOT NULL DEFAULT false;
        -- Keep monthly totals and unresolved charges without an account or source link.
        ALTER TABLE ai_calls ALTER COLUMN user_id DROP NOT NULL,
            ALTER COLUMN source_id DROP NOT NULL,
            ADD CONSTRAINT anonymous_ledger CHECK (
                (user_id IS NOT NULL AND source_id IS NOT NULL) OR
                (user_id IS NULL AND source_id IS NULL AND base_url IS NULL
                 AND response_model IS NULL AND state NOT IN ('reserved','running')));

        -- An API transaction cannot write, enumerate, suppress or erase the recovery log.
        -- Check the relation even if somebody can create a trigger on a temporary table.
        CREATE FUNCTION privacy_decision() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,public,pg_temp AS $body$
        DECLARE
            who uuid;
            what text;
            object_kind text;
            object_ref text;
            at_time timestamptz := clock_timestamp();
        BEGIN
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            IF TG_RELID='public.users'::regclass THEN
                who := OLD.public_id;
                IF TG_OP='DELETE' THEN
                    IF OLD.status<>'closing' OR OLD.closing_at IS NULL
                       OR at_time<OLD.closing_at+interval '168 hours' THEN RETURN NULL; END IF;
                    what := 'erase';
                ELSIF NEW.status='closing' AND NEW.closing_at IS NOT NULL
                      AND OLD.closing_at IS DISTINCT FROM NEW.closing_at THEN
                    what := 'close';
                    at_time := NEW.closing_at;
                ELSIF OLD.status='closing' AND NEW.status='active' THEN
                    what := 'reverse';
                ELSIF NEW.status='disabled' OR OLD.password_hash IS DISTINCT FROM NEW.password_hash THEN
                    what := 'restrict';
                ELSIF OLD.auth_rev<>NEW.auth_rev OR OLD.group_rev<>NEW.group_rev THEN
                    what := 'revoke';
                ELSE RETURN NULL;
                END IF;
            ELSIF TG_OP='DELETE' AND TG_RELID='public.resources'::regclass THEN
                IF OLD.owner_id IS NULL THEN RETURN NULL; END IF;
                SELECT public_id INTO who FROM public.users WHERE id=OLD.owner_id;
                what := 'purge';
                object_kind := 'resource';
                object_ref := OLD.code;
            ELSIF TG_OP='DELETE' AND TG_RELID IN ('public.goals'::regclass,
                  'public.study_records'::regclass,'public.journals'::regclass,
                  'public.outcomes'::regclass) THEN
                IF OLD.deleted_at IS NULL THEN RETURN NULL; END IF;
                SELECT public_id INTO who FROM public.users WHERE id=OLD.user_id;
                what := 'purge';
                IF TG_RELID='public.goals'::regclass THEN
                    object_kind := 'goal';
                    object_ref := OLD.public_id;
                ELSIF TG_RELID='public.study_records'::regclass THEN
                    object_kind := 'record';
                    object_ref := OLD.public_id;
                ELSIF TG_RELID='public.journals'::regclass THEN
                    object_kind := OLD.kind;
                    object_ref := OLD.id;
                ELSE
                    object_kind := 'outcome';
                    object_ref := OLD.id;
                END IF;
            ELSE RETURN NULL;
            END IF;
            -- Owner cascades during closure are covered by the single erase event.
            IF who IS NOT NULL THEN
                INSERT INTO public.privacy_events(subject,action,kind,object_id,effective_at)
                    VALUES(who,what,object_kind,object_ref,at_time);
            END IF;
            RETURN NULL;
        END $body$;
        CREATE TRIGGER privacy_account AFTER UPDATE OF status,closing_at,password_hash,auth_rev,group_rev
            OR DELETE ON users FOR EACH ROW EXECUTE FUNCTION privacy_decision();
        CREATE TRIGGER privacy_material AFTER DELETE ON resources
            FOR EACH ROW EXECUTE FUNCTION privacy_decision();
        CREATE TRIGGER privacy_goal AFTER DELETE ON goals
            FOR EACH ROW EXECUTE FUNCTION privacy_decision();
        CREATE TRIGGER privacy_record AFTER DELETE ON study_records
            FOR EACH ROW EXECUTE FUNCTION privacy_decision();
        CREATE TRIGGER privacy_journal AFTER DELETE ON journals
            FOR EACH ROW EXECUTE FUNCTION privacy_decision();
        CREATE TRIGGER privacy_outcome AFTER DELETE ON outcomes
            FOR EACH ROW EXECUTE FUNCTION privacy_decision();

        -- All record writers use this boundary. Never infer a new level or reopen a task.
        CREATE FUNCTION privacy_review_record() RETURNS trigger LANGUAGE plpgsql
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
            IF NEW.result='completed' AND NEW.recommendation_id IS NULL THEN
                UPDATE tasks SET needs_review=true
                 WHERE user_id=NEW.user_id AND id=NEW.task_id AND state='completed'
                   AND NOT EXISTS (
                       SELECT FROM study_records r WHERE r.user_id=NEW.user_id
                         AND r.task_id=NEW.task_id AND r.result='completed'
                         AND r.recommendation_id IS NULL AND r.deleted_at IS NULL);
            END IF;
            RETURN NULL;
        END $review$;
        CREATE TRIGGER privacy_review AFTER UPDATE OF deleted_at ON study_records
            FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
            EXECUTE FUNCTION privacy_review_record();
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE users,goals,study_records,journals,outcomes,resources,tasks IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM privacy_events) OR EXISTS (SELECT FROM users WHERE status='closing')
               OR EXISTS (SELECT FROM ai_calls WHERE user_id IS NULL)
               OR EXISTS (SELECT FROM tasks WHERE needs_review)
               OR EXISTS (SELECT FROM goals WHERE deleted_at IS NOT NULL)
               OR EXISTS (SELECT FROM study_records WHERE deleted_at IS NOT NULL)
               OR EXISTS (SELECT FROM journals WHERE deleted_at IS NOT NULL)
               OR EXISTS (SELECT FROM outcomes WHERE deleted_at IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Pending recovery or erasure history. Downgrade would lose privacy protections.';
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='skillpath_app') THEN
                REVOKE DELETE ON goals,task_goals,task_links,tasks,study_records,study_sessions,
                    journals,outcomes,knowledge_evidence FROM skillpath_app;
                REVOKE UPDATE (evidence_refs,reason) ON knowledge_evidence FROM skillpath_app;
                REVOKE UPDATE (goal_titles) ON plan_entries FROM skillpath_app;
                REVOKE UPDATE (scheduled_min) ON weekly_plans FROM skillpath_app;
                REVOKE UPDATE (recommendation_id) ON study_sessions FROM skillpath_app;
                REVOKE UPDATE (recommendation_id) ON study_records FROM skillpath_app;
            END IF;
        END $guard$;
        DROP TRIGGER privacy_review ON study_records;
        DROP FUNCTION privacy_review_record();
        DROP TRIGGER privacy_account ON users;
        DROP TRIGGER privacy_material ON resources;
        DROP TRIGGER privacy_goal ON goals;
        DROP TRIGGER privacy_record ON study_records;
        DROP TRIGGER privacy_journal ON journals;
        DROP TRIGGER privacy_outcome ON outcomes;
        DROP FUNCTION privacy_decision();
        DROP INDEX privacy_goal_due,privacy_record_due,privacy_journal_due,privacy_outcome_due;
        ALTER TABLE tasks DROP COLUMN needs_review;
        ALTER TABLE ai_calls DROP CONSTRAINT anonymous_ledger,
            ALTER COLUMN user_id SET NOT NULL,ALTER COLUMN source_id SET NOT NULL;
        DROP TABLE privacy_events,privacy_origin;
    """)
