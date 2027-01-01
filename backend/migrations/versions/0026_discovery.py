"""Private discovery state. Removal decisions retain opaque IDs only."""

from alembic import op

revision = "0026_discovery"
down_revision = "0025_memo_updated_at"


def _events(extended: bool) -> None:
    kinds = ",'discovery_draft','discovery_favorite'" if extended else ""
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                           'suggestion','journal_candidate','suggestion_rejection',
                           'browsing_event','node_item','goal_resume','revisit_mark','material_vote'{kinds})
                      AND object_id ~ '^[0-9a-f-]{{36}}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{{32}}$')
                  OR (kind='inference' AND object_id IN
                        ('preferred_language','media_types','free_only','session_min'))
                  OR (kind='browsing_preference' AND object_id IN ('on14','on30','off14','off30')))
                ELSE kind IS NULL AND object_id IS NULL END);
    """)


def upgrade() -> None:
    _events(True)
    op.execute("""
        CREATE TABLE discovery_state (
            user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            version bigint NOT NULL CHECK (version>0),
            dismissed boolean NOT NULL DEFAULT false,
            favorites jsonb NOT NULL DEFAULT '[]' CHECK (
                jsonb_typeof(favorites)='array' AND jsonb_array_length(favorites)<=11
            ),
            draft jsonb CHECK (jsonb_typeof(draft)='object'),
            draft_id uuid,
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((draft IS NULL) = (draft_id IS NULL))
        );
        CREATE FUNCTION privacy_discovery_decision() RETURNS trigger LANGUAGE plpgsql
          SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $body$
        DECLARE subject_id uuid;
        BEGIN
            IF TG_RELID<>'public.discovery_state'::regclass OR TG_OP<>'UPDATE'
            THEN RAISE EXCEPTION 'Unexpected discovery relation'; END IF;
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            SELECT public_id INTO subject_id FROM public.users WHERE id=OLD.user_id;
            IF OLD.draft_id IS NOT NULL AND OLD.draft_id IS DISTINCT FROM NEW.draft_id THEN
                INSERT INTO public.privacy_events(subject,action,kind,object_id)
                    VALUES (subject_id,'purge','discovery_draft',OLD.draft_id::text);
            END IF;
            INSERT INTO public.privacy_events(subject,action,kind,object_id)
                SELECT subject_id,'purge','discovery_favorite',(f->>'id')::uuid::text
                FROM jsonb_array_elements(OLD.favorites) AS f
                WHERE NOT EXISTS (
                    SELECT FROM jsonb_array_elements(NEW.favorites) AS n
                    WHERE n->>'id'=f->>'id'
                );
            RETURN NULL;
        END $body$;
        REVOKE EXECUTE ON FUNCTION privacy_discovery_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_discovery AFTER UPDATE ON discovery_state
            FOR EACH ROW EXECUTE FUNCTION privacy_discovery_decision();
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE discovery_state,privacy_events IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM discovery_state)
                OR EXISTS(SELECT FROM privacy_events WHERE kind IN
                    ('discovery_draft','discovery_favorite'))
            THEN RAISE EXCEPTION 'Learning data present. Use compatibility reads.';
            END IF;
        END $$;
        DROP TABLE discovery_state;
        DROP FUNCTION privacy_discovery_decision();
    """)
    _events(False)
