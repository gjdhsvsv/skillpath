"""Independent, dated use of finished work. Never reopen the learning schedule."""

from alembic import op

revision = "0028_reuse"
down_revision = "0027_practice"


def _events(extended: bool) -> None:
    kinds = ",'use'" if extended else ""
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                           'suggestion','journal_candidate','suggestion_rejection',
                           'browsing_event','node_item','goal_resume','revisit_mark','material_vote',
                           'discovery_draft','discovery_favorite'{kinds})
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
        ALTER TABLE outcomes ADD COLUMN checklist text, ADD COLUMN script_location text,
          DROP CONSTRAINT outcomes_check,
          ADD CONSTRAINT outcome_content CHECK (num_nonnulls(description,url,checklist,script_location)>0);
        CREATE TABLE outcome_editions (
          user_id bigint NOT NULL, outcome_id uuid NOT NULL, version bigint NOT NULL CHECK(version>0),
          snapshot jsonb NOT NULL, PRIMARY KEY(user_id,outcome_id,version),
          FOREIGN KEY(user_id,outcome_id) REFERENCES outcomes(user_id,id) ON DELETE CASCADE
        );
        CREATE TABLE goal_uses (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE, goal_id bigint NOT NULL,
          local_day date NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
          text text, url text, checklist text, script_location text,
          outcome_id uuid, outcome_version bigint, new_outcome_id uuid,
          origin_key text NOT NULL CHECK(length(origin_key) BETWEEN 1 AND 128),
          input_hash text NOT NULL, version bigint NOT NULL DEFAULT 1 CHECK(version>0),
          deleted_at timestamptz,
          CHECK (num_nonnulls(text,url,checklist,script_location)>0),
          CHECK ((outcome_id IS NULL)=(outcome_version IS NULL)),
          FOREIGN KEY(user_id,goal_id) REFERENCES goals(user_id,id) ON DELETE CASCADE,
          FOREIGN KEY(user_id,outcome_id,outcome_version)
            REFERENCES outcome_editions(user_id,outcome_id,version)
            ON DELETE SET NULL (outcome_id,outcome_version),
          FOREIGN KEY(user_id,new_outcome_id) REFERENCES outcomes(user_id,id)
            ON DELETE SET NULL (new_outcome_id),
          UNIQUE (user_id,origin_key)
        );
        CREATE INDEX goal_uses_dates ON goal_uses(user_id,goal_id,local_day DESC,created_at DESC,id)
          WHERE deleted_at IS NULL;
        CREATE INDEX goal_uses_expiry ON goal_uses(deleted_at) WHERE deleted_at IS NOT NULL;
        CREATE FUNCTION privacy_use_decision() RETURNS trigger LANGUAGE plpgsql
          SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $body$
        BEGIN
          IF TG_RELID<>'public.goal_uses'::regclass OR TG_OP<>'DELETE'
          THEN RAISE EXCEPTION 'Unexpected use relation'; END IF;
          IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
          THEN RETURN NULL; END IF;
          INSERT INTO public.privacy_events(subject,action,kind,object_id)
              SELECT public_id,'purge','use',OLD.id::text FROM public.users WHERE id=OLD.user_id;
          RETURN NULL;
        END $body$;
        REVOKE EXECUTE ON FUNCTION privacy_use_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_use_delete AFTER DELETE ON goal_uses
            FOR EACH ROW EXECUTE FUNCTION privacy_use_decision();
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE goal_uses,outcome_editions,outcomes,s1_rollout,privacy_events IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
          IF EXISTS(SELECT FROM goal_uses) OR EXISTS(SELECT FROM outcome_editions)
            OR EXISTS(SELECT FROM privacy_events WHERE kind='use')
            OR EXISTS(SELECT FROM outcomes WHERE checklist IS NOT NULL OR script_location IS NOT NULL) THEN
            RAISE EXCEPTION 'Keep 0028 for compatible access to saved uses and outcome versions.';
          END IF;
        END $$;
        UPDATE s1_rollout SET features=array_remove(features,'s5_history'),generation=generation+1
          WHERE 's5_history'=ANY(features);
        DROP TABLE goal_uses,outcome_editions;
        DROP FUNCTION privacy_use_decision();
        ALTER TABLE outcomes DROP CONSTRAINT outcome_content,DROP COLUMN checklist,DROP COLUMN script_location,
          ADD CONSTRAINT outcomes_check CHECK (description IS NOT NULL OR url IS NOT NULL);
    """)
    _events(False)
