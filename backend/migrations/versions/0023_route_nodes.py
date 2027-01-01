"""Stable goal-local route nodes, optional task bindings and independent marks."""

from alembic import op

revision = "0023_route_nodes"
down_revision = "0022_optional_mastery"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE route_heads (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            version bigint NOT NULL DEFAULT 1 CHECK (version>0),
            legacy boolean NOT NULL DEFAULT false,
            UNIQUE(user_id,goal_id),
            FOREIGN KEY(user_id,goal_id) REFERENCES goals(user_id,id) ON DELETE CASCADE
        );
        CREATE TABLE route_nodes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            stage_id bigint NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal>0),
            topic_code text NOT NULL REFERENCES topics,
            title text NOT NULL,
            item_code text REFERENCES resource_items ON DELETE SET NULL,
            material_version bigint CHECK (material_version>0),
            task_id bigint,
            skipped boolean NOT NULL DEFAULT false,
            removed boolean NOT NULL DEFAULT false,
            checked boolean,
            legacy_credit boolean NOT NULL DEFAULT false,
            legacy_record_max bigint,
            UNIQUE(user_id,goal_id,id),
            UNIQUE(user_id,goal_id,task_id),
            FOREIGN KEY(user_id,goal_id) REFERENCES route_heads(user_id,goal_id) ON DELETE CASCADE,
            FOREIGN KEY(user_id,goal_id,stage_id) REFERENCES stages(user_id,goal_id,id) ON DELETE CASCADE,
            FOREIGN KEY(user_id,task_id,goal_id) REFERENCES task_goals(user_id,task_id,goal_id)
                ON DELETE SET NULL (task_id)
        );
        CREATE INDEX route_task_lookup ON route_nodes(user_id,task_id);
        CREATE TABLE route_edges (
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            before_id uuid NOT NULL,
            after_id uuid NOT NULL,
            PRIMARY KEY(user_id,goal_id,before_id,after_id),
            CHECK (before_id<>after_id),
            FOREIGN KEY(user_id,goal_id,before_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE,
            FOREIGN KEY(user_id,goal_id,after_id) REFERENCES route_nodes(user_id,goal_id,id)
                ON DELETE CASCADE
        );
        ALTER TABLE study_records ADD CONSTRAINT study_route_node_fk
            FOREIGN KEY(user_id,route_goal_id,route_node_id) REFERENCES route_nodes(user_id,goal_id,id)
            ON DELETE SET NULL (route_goal_id,route_node_id);

        -- Only the old, staged task-to-goal relationship identifies an existing node.
        -- No inferred route for fixture tasks, loose records or a pending goal.
        CREATE FUNCTION map_legacy_routes(p_uid bigint DEFAULT NULL,p_gid bigint DEFAULT NULL)
        RETURNS void LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $map$
            INSERT INTO route_heads(user_id,goal_id,legacy)
            SELECT DISTINCT l.user_id,l.goal_id,true
              FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
              JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
             WHERE l.stage_id IS NOT NULL AND t.topic_code IS NOT NULL AND g.state<>'pending'
               AND (p_uid IS NULL OR l.user_id=p_uid) AND (p_gid IS NULL OR l.goal_id=p_gid)
            ON CONFLICT (user_id,goal_id) DO NOTHING;

            INSERT INTO route_nodes AS n(user_id,goal_id,stage_id,ordinal,topic_code,title,
                                        item_code,material_version,task_id,skipped,removed,legacy_credit,
                                        legacy_record_max)
            SELECT l.user_id,l.goal_id,l.stage_id,l.ordinal,t.topic_code,t.title,t.item_code,
                   r.version,t.id,l.skipped,l.removed,
                   t.state='completed' AND (t.needs_review OR prior.last_id IS NOT NULL),
                   prior.last_id
              FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
              JOIN route_heads h ON (h.user_id,h.goal_id)=(l.user_id,l.goal_id)
              CROSS JOIN LATERAL (
                SELECT max(f.id) AS last_id FROM study_records f
                  JOIN record_goals g ON g.user_id=f.user_id AND g.record_id=f.id
                 WHERE f.user_id=l.user_id AND f.task_id=t.id AND g.goal_id=l.goal_id
                   AND f.source='session' AND f.scope_kind='task' AND f.result='completed'
                   AND f.recommendation_id IS NULL
              ) prior
              LEFT JOIN resource_items i ON i.code=t.item_code
              LEFT JOIN resources r ON r.code=i.resource_code
             WHERE h.legacy AND l.stage_id IS NOT NULL AND t.topic_code IS NOT NULL
               AND (p_uid IS NULL OR l.user_id=p_uid) AND (p_gid IS NULL OR l.goal_id=p_gid)
            ON CONFLICT (user_id,goal_id,task_id) DO UPDATE SET
                ordinal=EXCLUDED.ordinal, skipped=EXCLUDED.skipped, removed=EXCLUDED.removed,
                item_code=EXCLUDED.item_code, material_version=EXCLUDED.material_version,
                legacy_credit=EXCLUDED.legacy_credit,legacy_record_max=EXCLUDED.legacy_record_max
            WHERE NOT EXISTS (SELECT FROM s1_rollout s WHERE s.user_id=n.user_id)
              AND (n.ordinal,n.skipped,n.removed,n.item_code,n.material_version,n.legacy_credit,n.legacy_record_max)
               IS DISTINCT FROM (EXCLUDED.ordinal,EXCLUDED.skipped,EXCLUDED.removed,
                                 EXCLUDED.item_code,EXCLUDED.material_version,EXCLUDED.legacy_credit,
                                 EXCLUDED.legacy_record_max);

            INSERT INTO route_edges(user_id,goal_id,before_id,after_id)
            SELECT a.user_id,a.goal_id,a.id,b.id
              FROM route_nodes a JOIN route_heads h USING (user_id,goal_id)
              JOIN task_links e ON (e.user_id,e.before_id)=(a.user_id,a.task_id)
              JOIN route_nodes b ON (b.user_id,b.goal_id,b.task_id)=(a.user_id,a.goal_id,e.after_id)
             WHERE h.legacy AND (p_uid IS NULL OR a.user_id=p_uid)
               AND (p_gid IS NULL OR a.goal_id=p_gid)
            ON CONFLICT DO NOTHING;
        $map$;
        REVOKE EXECUTE ON FUNCTION map_legacy_routes(bigint,bigint) FROM PUBLIC;
        SELECT map_legacy_routes();

        -- No new session, journal, recommendation or short step confers a mark.
        -- Keep the old association even if the last source is purged. Restoration
        -- only clears missing evidence, never a more recent explicit decision.
        CREATE FUNCTION route_task_progress()
        RETURNS TABLE (user_id bigint,goal_id bigint,task_id bigint,node_id uuid,
                       checked boolean,completed boolean,needs_review boolean)
        LANGUAGE sql STABLE AS $progress$
            SELECT n.user_id,n.goal_id,n.task_id,n.id,n.checked,
                   coalesce(n.checked,n.legacy_credit AND source.valid),
                   n.checked IS NULL AND n.legacy_credit AND NOT source.valid
              FROM public.route_nodes n
              CROSS JOIN LATERAL (SELECT EXISTS (
                    SELECT FROM public.study_records r
                      JOIN public.record_goals g ON g.user_id=r.user_id AND g.record_id=r.id
                     WHERE r.user_id=n.user_id AND r.task_id=n.task_id
                       AND g.goal_id=n.goal_id AND r.id<=n.legacy_record_max
                       AND r.source='session' AND r.result='completed' AND r.scope_kind='task'
                       AND r.recommendation_id IS NULL AND r.deleted_at IS NULL
              ) AS valid) source
             WHERE NOT n.removed;
        $progress$;
        REVOKE EXECUTE ON FUNCTION route_task_progress() FROM PUBLIC;
    """)


def downgrade() -> None:
    op.execute("""
        DO $guard$ BEGIN
            IF EXISTS (SELECT FROM route_heads WHERE NOT legacy)
               OR EXISTS (SELECT FROM route_nodes WHERE checked IS NOT NULL)
               OR EXISTS (SELECT FROM study_records WHERE route_node_id IS NOT NULL)
            THEN RAISE EXCEPTION 'Retain route data. Disable writes and use the compatible reader.';
            END IF;
        END $guard$;
        ALTER TABLE study_records DROP CONSTRAINT study_route_node_fk;
        DROP FUNCTION route_task_progress(), map_legacy_routes(bigint,bigint);
        DROP TABLE route_edges, route_nodes, route_heads;
    """)
