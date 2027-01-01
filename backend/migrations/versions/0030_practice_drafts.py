"""Keep an unsubmitted answer separate from notes, activities and the current position."""

from alembic import op

revision = "0030_practice_drafts"
down_revision = "0029_history"


def _events(extended: bool) -> None:
    kind = ",'practice_draft'" if extended else ""
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                           'suggestion','journal_candidate','suggestion_rejection',
                           'browsing_event','node_item','goal_resume','revisit_mark','material_vote',
                           'discovery_draft','discovery_favorite','use'{kind})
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
        -- Clearing keeps the revision counter, never a copy of the answer.
        -- A later answer in this slot gets its own draft_id for restore decisions.
        CREATE TABLE practice_drafts (
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            node_id uuid NOT NULL,
            exercise_code text NOT NULL CHECK(exercise_code IN ('01','02','03','04','step')),
            version bigint NOT NULL CHECK(version>0),
            draft_id uuid UNIQUE,
            saved_at timestamptz,
            kind text CHECK(kind IN ('solution','method','correction')),
            body text CHECK(length(body) BETWEEN 1 AND 12000),
            linked boolean NOT NULL,
            record_id bigint,
            PRIMARY KEY(user_id,node_id,exercise_code),
            FOREIGN KEY(user_id,goal_id,node_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE,
            FOREIGN KEY(user_id,record_id) REFERENCES study_records(user_id,id)
                ON DELETE SET NULL (record_id),
            CHECK(linked OR record_id IS NULL),
            CHECK((draft_id IS NULL AND saved_at IS NULL AND kind IS NULL AND body IS NULL AND NOT linked)
               OR (draft_id IS NOT NULL AND saved_at IS NOT NULL AND kind IS NOT NULL AND body IS NOT NULL))
        );
        CREATE INDEX practice_draft_link ON practice_drafts(user_id,record_id)
            WHERE record_id IS NOT NULL;
        -- A direct rollback and re-upgrade recreates the table after runtime grants.
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='skillpath_app') THEN
                GRANT SELECT, INSERT, UPDATE (version,draft_id,saved_at,kind,body,linked,record_id)
                    ON practice_drafts TO skillpath_app;
            END IF;
        END $$;

        CREATE FUNCTION privacy_practice_decision() RETURNS trigger LANGUAGE plpgsql
            SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $body$
        BEGIN
            IF TG_RELID<>'public.practice_drafts'::regclass OR TG_OP<>'UPDATE'
            THEN RAISE EXCEPTION 'Unexpected practice relation'; END IF;
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            INSERT INTO public.privacy_events(subject,action,kind,object_id)
                SELECT public_id,'purge','practice_draft',OLD.draft_id::text
                  FROM public.users WHERE id=OLD.user_id;
            RETURN NULL;
        END $body$;
        REVOKE EXECUTE ON FUNCTION privacy_practice_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_practice AFTER UPDATE OF draft_id ON practice_drafts
            FOR EACH ROW WHEN (OLD.draft_id IS NOT NULL AND OLD.draft_id IS DISTINCT FROM NEW.draft_id)
            EXECUTE FUNCTION privacy_practice_decision();
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE practice_drafts,privacy_events IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM practice_drafts)
               OR EXISTS(SELECT FROM privacy_events WHERE kind='practice_draft') THEN
                RAISE EXCEPTION 'Keep 0030 for practice drafts, version guards and erasure decisions.';
            END IF;
        END $$;
        DROP TABLE practice_drafts;
        DROP FUNCTION privacy_practice_decision();
    """)
    _events(False)
