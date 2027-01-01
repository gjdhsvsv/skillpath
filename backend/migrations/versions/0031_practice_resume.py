"""Resume a monthly exercise within its existing mainline. Optional private draft names."""

from alembic import op

revision = "0031_practice_resume"
down_revision = "0030_practice_drafts"


def _events(extended: bool) -> None:
    kind = ",'draft_alias','goal_draft'" if extended else ""
    op.execute(f"""
        ALTER TABLE privacy_events DROP CONSTRAINT privacy_events_check,
            ADD CONSTRAINT privacy_events_check CHECK (CASE WHEN action='purge' THEN
                kind IS NOT NULL AND object_id IS NOT NULL AND
                ((kind IN ('goal','journal','note','summary','record','outcome',
                           'suggestion','journal_candidate','suggestion_rejection',
                           'browsing_event','node_item','goal_resume','revisit_mark','material_vote',
                           'discovery_draft','discovery_favorite','use','practice_draft'{kind})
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
        ALTER TABLE edit_drafts ADD COLUMN draft_alias_version bigint NOT NULL DEFAULT 0
            CHECK (draft_alias_version>=0);
        ALTER TABLE edit_drafts ADD COLUMN draft_alias text
            CHECK (length(draft_alias)>=1 AND length(draft_alias)<=40 AND btrim(draft_alias)<>'');
        -- A clear, rename, discard or consumption of a goal draft must not
        -- restore its previous private name from an earlier backup.
        CREATE FUNCTION privacy_goal_draft_decision() RETURNS trigger LANGUAGE plpgsql
            SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $body$
        BEGIN
            IF TG_RELID<>'public.edit_drafts'::regclass OR TG_OP NOT IN ('UPDATE','DELETE')
            THEN RAISE EXCEPTION 'Unexpected draft relation'; END IF;
            IF session_user=current_user AND current_setting('skillpath.privacy_replay',true)='on'
            THEN RETURN NULL; END IF;
            INSERT INTO public.privacy_events(subject,action,kind,object_id)
                SELECT public_id,'purge',CASE WHEN TG_OP='DELETE' THEN 'goal_draft' ELSE 'draft_alias' END,
                       OLD.id::text FROM public.users WHERE id=OLD.user_id;
            RETURN NULL;
        END $body$;
        REVOKE EXECUTE ON FUNCTION privacy_goal_draft_decision() FROM PUBLIC;
        CREATE TRIGGER privacy_goal_draft_delete AFTER DELETE ON edit_drafts
            FOR EACH ROW EXECUTE FUNCTION privacy_goal_draft_decision();
        CREATE TRIGGER privacy_draft_alias AFTER UPDATE OF draft_alias ON edit_drafts
            FOR EACH ROW WHEN (OLD.draft_alias IS NOT NULL AND OLD.draft_alias IS DISTINCT FROM NEW.draft_alias)
            EXECUTE FUNCTION privacy_goal_draft_decision();
        CREATE TABLE practice_positions (
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            node_id uuid NOT NULL,
            stamp uuid NOT NULL DEFAULT gen_random_uuid(),
            chosen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            explicit_code text CHECK(explicit_code IN ('01','02','03','04')),
            work_id uuid REFERENCES node_notes(id) ON DELETE SET NULL,
            draft_id uuid REFERENCES practice_drafts(draft_id)
                ON UPDATE SET NULL ON DELETE SET NULL,
            PRIMARY KEY(user_id,goal_id,node_id),
            FOREIGN KEY(user_id,goal_id) REFERENCES goal_resumes(user_id,goal_id)
                ON DELETE CASCADE,
            FOREIGN KEY(user_id,goal_id,node_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE,
            -- A forgotten source leaves only a concurrency token, never its exercise or text.
            CHECK (num_nonnulls(explicit_code,work_id,draft_id)<=1)
        );
        CREATE INDEX practice_positions_drafts ON practice_positions(draft_id)
            WHERE draft_id IS NOT NULL;
        CREATE INDEX practice_positions_work ON practice_positions(work_id)
            WHERE work_id IS NOT NULL;
        -- Only actual, retained work attached to a saved position qualifies.
        -- Neither a star nor a browse nor a tied timestamp identifies the last group.
        WITH sources AS (
            SELECT user_id,goal_id,node_id,created_at AS at,id AS work_id,NULL::uuid AS draft_id
            FROM node_notes WHERE exercise_code IN ('01','02','03','04')
                AND edition IS NOT NULL AND deleted_at IS NULL
            UNION ALL
            SELECT user_id,goal_id,node_id,saved_at,NULL,draft_id FROM practice_drafts
                WHERE exercise_code IN ('01','02','03','04') AND draft_id IS NOT NULL
        ), ordered AS (
            SELECT *,rank() OVER w AS rn,count(*) OVER (PARTITION BY user_id,goal_id,node_id,at) AS ties
            FROM sources WINDOW w AS (PARTITION BY user_id,goal_id,node_id ORDER BY at DESC)
        )
        INSERT INTO practice_positions(user_id,goal_id,node_id,chosen_at,work_id,draft_id)
        SELECT s.user_id,s.goal_id,s.node_id,s.at,s.work_id,s.draft_id
          FROM ordered s JOIN goal_resumes p USING (user_id,goal_id)
          JOIN goals g ON g.user_id=s.user_id AND g.id=s.goal_id
          JOIN route_nodes n ON n.user_id=s.user_id AND n.id=s.node_id AND n.goal_id=s.goal_id
         WHERE s.rn=1 AND s.ties=1 AND g.template_code='excel-monthly' AND NOT n.removed;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='skillpath_app') THEN
                GRANT SELECT,INSERT,UPDATE(stamp,chosen_at,explicit_code,work_id,draft_id)
                    ON practice_positions TO skillpath_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE practice_positions,edit_drafts,privacy_events IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM practice_positions)
               OR EXISTS(SELECT FROM edit_drafts WHERE draft_alias IS NOT NULL)
               OR EXISTS(SELECT FROM privacy_events WHERE kind IN ('goal_draft','draft_alias')) THEN
                RAISE EXCEPTION 'Keep 0031 for exercise positions, write tokens and draft names.';
            END IF;
        END $$;
        DROP TABLE practice_positions;
        DROP TRIGGER privacy_goal_draft_delete ON edit_drafts;
        DROP TRIGGER privacy_draft_alias ON edit_drafts;
        DROP FUNCTION privacy_goal_draft_decision();
        ALTER TABLE edit_drafts DROP COLUMN draft_alias, DROP COLUMN draft_alias_version;
    """)
    _events(False)
