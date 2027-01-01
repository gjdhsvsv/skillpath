"""Preserve restrictions, profile decisions and exact journal candidate references."""

from alembic import op

revision = "0016_privacy_fixes"
down_revision = "0015_evidence"


def upgrade() -> None:
    op.execute("""
        -- A closure and a credential restriction can apply to the same restored user.
        ALTER TABLE users ADD COLUMN privacy_closure_hold boolean NOT NULL DEFAULT false
            CHECK (NOT privacy_closure_hold OR status='closing');
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                            'suggestion','journal_candidate') AND object_id ~ '^[0-9a-f-]{36}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{32}$')
                  OR (kind='inference' AND object_id IN
                        ('preferred_language','media_types','free_only','session_min')))
                ELSE kind IS NULL AND object_id IS NULL END);

        CREATE FUNCTION privacy_profile_decision() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,public,pg_temp AS $profile$
        DECLARE
            previous text[] := '{}';
        BEGIN
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            IF TG_RELID='public.profile_suggestions'::regclass AND TG_OP='DELETE' THEN
                INSERT INTO public.privacy_events(subject,action,kind,object_id)
                    SELECT public_id,'purge','suggestion',OLD.id::text FROM public.users
                     WHERE id=OLD.user_id;
            ELSIF TG_RELID='public.learner_profiles'::regclass AND TG_OP IN ('INSERT','UPDATE') THEN
                IF TG_OP='UPDATE' THEN previous := OLD.disabled_inferences; END IF;
                INSERT INTO public.privacy_events(subject,action,kind,object_id)
                    SELECT DISTINCT u.public_id,'purge','inference',k
                      FROM public.users u CROSS JOIN unnest(NEW.disabled_inferences) AS keys(k)
                     WHERE u.id=NEW.user_id AND NOT k=ANY(previous);
            END IF;
            RETURN NULL;
        END $profile$;
        REVOKE EXECUTE ON FUNCTION privacy_profile_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_inference AFTER INSERT OR UPDATE OF disabled_inferences ON learner_profiles
            FOR EACH ROW EXECUTE FUNCTION privacy_profile_decision();
        CREATE TRIGGER privacy_suggestion AFTER DELETE ON profile_suggestions
            FOR EACH ROW EXECUTE FUNCTION privacy_profile_decision();

        -- The editor clears extraction on edit, trash and restore. Retain only validated
        -- service UUIDs, never text, tags or the local extraction payload.
        ALTER TABLE journals ADD COLUMN privacy_job_ids uuid[] NOT NULL DEFAULT '{}';
        CREATE FUNCTION privacy_forget_candidate(owner_key bigint, job_key uuid) RETURNS void
            LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $clear$
            UPDATE public.service_drafts SET candidate=NULL,source_text=NULL,version=version+1,
                status='stale',error_code='SOURCE_CHANGED',expires_at=clock_timestamp(),
                finished_at=coalesce(finished_at,clock_timestamp())
             WHERE user_id=owner_key AND id=job_key AND purpose='journal_extract'
               AND (candidate IS NOT NULL OR source_text IS NOT NULL OR status IN ('queued','running'));
            -- An older backup may predate dispatch or receipt of this very candidate.
            UPDATE public.ai_calls SET
                state=CASE WHEN state='reserved' AND started_at IS NULL THEN 'cancelled'
                           ELSE 'uncertain' END,
                finished_at=CASE WHEN state='reserved' AND started_at IS NULL THEN clock_timestamp() END,
                error_code='SOURCE_CHANGED'
             WHERE user_id=owner_key AND source_id=job_key AND purpose='journal_extract'
               AND state IN ('reserved','running');
        $clear$;
        REVOKE EXECUTE ON FUNCTION privacy_forget_candidate(bigint,uuid) FROM PUBLIC;

        CREATE FUNCTION privacy_journal_source() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,public,pg_temp AS $source$
        DECLARE
            job uuid;
            who uuid;
        BEGIN
            IF TG_RELID<>'public.journals'::regclass THEN RAISE EXCEPTION 'Invalid source'; END IF;
            IF TG_OP<>'DELETE' THEN
                IF NEW.kind='journal' AND NEW.source='manual' AND NEW.extraction_id IS NOT NULL
                   AND NEW.extraction->>'service_job_id' IS NOT NULL THEN
                    SELECT id INTO job FROM public.service_drafts
                     WHERE user_id=NEW.user_id AND purpose='journal_extract'
                       AND id::text=NEW.extraction->>'service_job_id';
                    IF job IS NOT NULL AND NOT job=ANY(NEW.privacy_job_ids) THEN
                        NEW.privacy_job_ids := array_append(NEW.privacy_job_ids,job);
                    END IF;
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.kind<>'journal' OR OLD.source<>'manual' THEN RETURN OLD; END IF;
            SELECT public_id INTO who FROM public.users WHERE id=OLD.user_id;
            IF who IS NULL THEN RETURN OLD; END IF;
            FOREACH job IN ARRAY OLD.privacy_job_ids LOOP
                -- A single accepted result can be shared by two independently saved journals.
                IF EXISTS (SELECT FROM public.journals j WHERE j.user_id=OLD.user_id
                    AND j.id<>OLD.id AND j.kind='journal' AND j.deleted_at IS NULL
                    AND j.extraction_id IS NOT NULL AND j.extraction->>'service_job_id'=job::text)
                THEN CONTINUE; END IF;
                PERFORM public.privacy_forget_candidate(OLD.user_id,job);
                IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
                THEN CONTINUE; END IF;
                INSERT INTO public.privacy_events(subject,action,kind,object_id)
                    VALUES(who,'purge','journal_candidate',job::text);
            END LOOP;
            RETURN OLD;
        END $source$;
        REVOKE EXECUTE ON FUNCTION privacy_journal_source() FROM PUBLIC;
        CREATE TRIGGER privacy_journal_reference BEFORE INSERT OR UPDATE OF extraction_id,extraction
            OR DELETE ON journals FOR EACH ROW EXECUTE FUNCTION privacy_journal_source();
        UPDATE journals SET extraction_id=extraction_id WHERE kind='journal' AND source='manual'
           AND extraction_id IS NOT NULL AND extraction->>'service_job_id' IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE users,learner_profiles,profile_suggestions,journals,privacy_events
            IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM users WHERE privacy_closure_hold)
                OR EXISTS (SELECT FROM privacy_events
                            WHERE kind IN ('inference','suggestion','journal_candidate'))
                OR EXISTS (SELECT FROM journals WHERE cardinality(privacy_job_ids)>0)
                OR EXISTS (SELECT FROM learner_profiles WHERE cardinality(disabled_inferences)>0)
            THEN
                RAISE EXCEPTION 'Downgrade would lose pending restrictions or privacy decisions.';
            END IF;
        END $guard$;
        DROP TRIGGER privacy_journal_reference ON journals;
        DROP FUNCTION privacy_journal_source();
        DROP FUNCTION privacy_forget_candidate(bigint,uuid);
        ALTER TABLE journals DROP COLUMN privacy_job_ids;
        DROP TRIGGER privacy_suggestion ON profile_suggestions;
        DROP TRIGGER privacy_inference ON learner_profiles;
        DROP FUNCTION privacy_profile_decision();
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome')
                    AND object_id::text ~ '^[0-9a-f-]{36}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{32}$'))
                ELSE kind IS NULL AND object_id IS NULL END);
        ALTER TABLE users DROP COLUMN privacy_closure_hold;
    """)
