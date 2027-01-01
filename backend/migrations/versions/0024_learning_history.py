"""Independent learner positions, private notes and time-limited browsing."""

from alembic import op

revision = "0024_learning_history"
down_revision = "0023_route_nodes"


def _events(*, extended: bool) -> None:
    kinds = (
        ",'browsing_event','node_item','goal_resume','revisit_mark','material_vote'"
        if extended
        else ""
    )
    preferences = (
        """
        OR (kind='browsing_preference' AND object_id IN ('on14','on30','off14','off30'))
    """
        if extended
        else ""
    )
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                           'suggestion','journal_candidate','suggestion_rejection'{kinds})
                      AND object_id ~ '^[0-9a-f-]{{36}}$')
                  OR (kind='resource' AND object_id ~ '^lib[.][0-9a-f]{{32}}$')
                  OR (kind='inference' AND object_id IN
                        ('preferred_language','media_types','free_only','session_min'))
                  {preferences})
                ELSE kind IS NULL AND object_id IS NULL END);
    """)


def upgrade() -> None:
    _events(extended=True)
    op.execute("""
        ALTER TABLE s1_topic_marks ADD COLUMN id uuid UNIQUE NOT NULL DEFAULT gen_random_uuid();
        CREATE TABLE s1_material_feedback (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            resource_code text NOT NULL REFERENCES resources(code) ON DELETE CASCADE,
            resource_version bigint NOT NULL CHECK(resource_version>0),
            helpful boolean NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE(user_id,resource_code)
        );
        CREATE INDEX feedback_version ON s1_material_feedback(resource_code,resource_version);
        CREATE TABLE goal_resumes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            node_id uuid NOT NULL,
            position text NOT NULL DEFAULT '' CHECK(length(position)<=2000),
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            deleted_at timestamptz,
            UNIQUE(user_id,goal_id),
            FOREIGN KEY(user_id,goal_id,node_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE
        );
        CREATE TABLE node_notes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            node_id uuid NOT NULL,
            kind text NOT NULL CHECK(kind IN ('note','bookmark')),
            body text NOT NULL CHECK(length(body)<=12000 AND (kind='bookmark' OR length(btrim(body))>0)),
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            deleted_at timestamptz,
            FOREIGN KEY(user_id,goal_id,node_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE
        );
        CREATE INDEX node_notes_by_owner ON node_notes(user_id,goal_id,node_id,created_at DESC);
        CREATE UNIQUE INDEX node_bookmark ON node_notes(user_id,node_id)
            WHERE kind='bookmark' AND deleted_at IS NULL;
        CREATE INDEX node_notes_purge ON node_notes(deleted_at) WHERE deleted_at IS NOT NULL;
        CREATE INDEX goal_resumes_purge ON goal_resumes(deleted_at) WHERE deleted_at IS NOT NULL;
        -- Catalog positions have no goal_id. Only a single matching explicit
        -- position in a single unambiguous goal can seed its first resume.
        CREATE FUNCTION map_saved_positions(p_uid bigint DEFAULT NULL)
        RETURNS void LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $map$
          WITH candidates AS (
            SELECT n.*,p.position,p.updated_at,
                count(*) OVER (PARTITION BY n.user_id,n.item_code) owners,
                count(*) OVER (PARTITION BY n.user_id,n.goal_id) candidates
            FROM route_nodes n JOIN route_heads h USING(user_id,goal_id)
            JOIN library_positions p ON p.user_id=n.user_id AND p.item_code=n.item_code
            WHERE h.legacy AND NOT n.removed AND NOT n.skipped AND p.position<>''
              AND (p_uid IS NULL OR n.user_id=p_uid)
              AND NOT EXISTS(SELECT FROM s1_rollout s WHERE s.user_id=n.user_id)
          )
          INSERT INTO goal_resumes(user_id,goal_id,node_id,position,updated_at)
          SELECT user_id,goal_id,id,position,updated_at FROM candidates
          WHERE owners=1 AND candidates=1 AND length(position)<=2000
          ON CONFLICT(user_id,goal_id) DO UPDATE
            SET node_id=EXCLUDED.node_id,position=EXCLUDED.position,updated_at=EXCLUDED.updated_at
            WHERE (goal_resumes.node_id,goal_resumes.position,goal_resumes.updated_at)
              IS DISTINCT FROM (EXCLUDED.node_id,EXCLUDED.position,EXCLUDED.updated_at);
        $map$;
        REVOKE EXECUTE ON FUNCTION map_saved_positions(bigint) FROM PUBLIC;
        SELECT map_saved_positions();

        CREATE TABLE browsing_preferences (
            user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            enabled boolean NOT NULL DEFAULT true,
            retention_days integer NOT NULL DEFAULT 14 CHECK(retention_days IN (14,30)),
            explicit boolean NOT NULL DEFAULT false,
            preference_version bigint NOT NULL DEFAULT 1 CHECK(preference_version>0),
            history_epoch bigint NOT NULL DEFAULT 1 CHECK(history_epoch>0)
        );
        CREATE TABLE browsing_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            opening_id uuid NOT NULL,
            item_code text NOT NULL REFERENCES resource_items ON DELETE CASCADE,
            material_version bigint NOT NULL,
            opened_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CHECK (expires_at-opened_at IN (interval '336 hours',interval '720 hours')),
            UNIQUE(user_id,opening_id)
        );
        CREATE INDEX browsing_recent ON browsing_events(user_id,opened_at DESC);
        CREATE INDEX browsing_expiry ON browsing_events(expires_at);
        -- Recovery decisions only store opaque references or the selected setting.
        -- Reject arbitrary trigger attachments and suppress only trusted owner replays.
        CREATE FUNCTION privacy_learning_decision() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
          SET search_path=pg_catalog,public,pg_temp AS $body$
        DECLARE uid bigint; k text; ref text;
        BEGIN
          IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
          THEN RETURN NULL; END IF;
          IF TG_RELID='public.browsing_preferences'::regclass THEN
            IF NOT NEW.explicit OR (TG_OP='UPDATE' AND
                (NEW.enabled,NEW.retention_days,NEW.explicit) IS NOT DISTINCT FROM
                (OLD.enabled,OLD.retention_days,OLD.explicit)) THEN RETURN NULL; END IF;
            uid:=NEW.user_id;
            k:='browsing_preference';
            ref:=(CASE WHEN NEW.enabled THEN 'on' ELSE 'off' END)||NEW.retention_days::text;
          ELSIF TG_RELID IN ('public.node_notes'::regclass,'public.goal_resumes'::regclass,
                              'public.browsing_events'::regclass,'public.s1_topic_marks'::regclass,
                              'public.s1_material_feedback'::regclass) THEN
            uid:=OLD.user_id; ref:=OLD.id::text;
            k:=CASE TG_TABLE_NAME WHEN 'browsing_events' THEN 'browsing_event'
                    WHEN 's1_topic_marks' THEN 'revisit_mark'
                    WHEN 's1_material_feedback' THEN 'material_vote'
                    WHEN 'node_notes' THEN 'node_item' ELSE 'goal_resume' END;
          ELSE RAISE EXCEPTION 'Unexpected relation'; END IF;
          INSERT INTO public.privacy_events(subject,action,kind,object_id)
              SELECT public_id,'purge',k,ref FROM public.users WHERE id=uid;
          RETURN NULL;
        END $body$;
        REVOKE EXECUTE ON FUNCTION privacy_learning_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_browsing_preferences AFTER INSERT OR UPDATE ON browsing_preferences
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
        CREATE TRIGGER privacy_browsing_delete AFTER DELETE ON browsing_events
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
        CREATE TRIGGER privacy_node_notes_delete AFTER DELETE ON node_notes
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
        CREATE TRIGGER privacy_revisit_delete AFTER DELETE ON s1_topic_marks
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
        CREATE TRIGGER privacy_material_vote_delete AFTER DELETE ON s1_material_feedback
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
        CREATE TRIGGER privacy_goal_resumes_delete AFTER DELETE ON goal_resumes
            FOR EACH ROW EXECUTE FUNCTION privacy_learning_decision();
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS(SELECT FROM node_notes) OR EXISTS(SELECT FROM goal_resumes)
                OR EXISTS(SELECT FROM s1_material_feedback)
                OR EXISTS(SELECT FROM browsing_events) OR EXISTS(SELECT FROM browsing_preferences)
                OR EXISTS(SELECT FROM privacy_events WHERE kind IN
                    ('browsing_event','browsing_preference','node_item','goal_resume','revisit_mark','material_vote'))
            THEN RAISE EXCEPTION 'Learning data present. Use compatibility reads.';
            END IF;
        END $$;
        DROP FUNCTION map_saved_positions(bigint);
        DROP TRIGGER privacy_revisit_delete ON s1_topic_marks;
        ALTER TABLE s1_topic_marks DROP COLUMN id;
        DROP TABLE browsing_events,browsing_preferences,node_notes,goal_resumes,s1_material_feedback;
        DROP FUNCTION privacy_learning_decision();
    """)
    _events(extended=False)
