"""Capture public chapter labels on the original row, never an independent copy of private content."""

from alembic import op

revision = "0029_history"
down_revision = "0028_reuse"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE study_records ADD COLUMN history_material jsonb;
        ALTER TABLE study_sessions ADD COLUMN history_material jsonb;
        ALTER TABLE route_nodes ADD COLUMN history_ordinal integer,
            ADD COLUMN history_material jsonb,
            ADD COLUMN history_basis text CHECK(history_basis IN ('original','observed','added'));
        ALTER TABLE node_notes ADD COLUMN history_material jsonb,
            ADD COLUMN record_id bigint,
            ADD FOREIGN KEY(user_id,record_id) REFERENCES study_records(user_id,id)
            ON DELETE SET NULL (record_id);
        CREATE INDEX node_record_links ON node_notes(user_id,record_id)
            WHERE record_id IS NOT NULL AND deleted_at IS NULL;
        ALTER TABLE browsing_events ADD COLUMN goal_id bigint,
            ADD FOREIGN KEY(user_id,goal_id) REFERENCES goals(user_id,id) ON DELETE CASCADE,
            ADD COLUMN origin text NOT NULL DEFAULT 'unknown' CHECK(origin IN ('peek','external','unknown'));

        -- This function reads with the caller's grants. No private names, bodies or URLs
        -- can survive erasure in an independent history table.
        CREATE FUNCTION history_chapter(owner_id_ bigint, code_ text, expected_ bigint)
        RETURNS jsonb LANGUAGE sql STABLE SET search_path=pg_catalog,public,pg_temp AS $$
            SELECT jsonb_strip_nulls(jsonb_build_object(
                'item_id', i.code, 'resource_id', r.code, 'version', r.version,
                'title', CASE WHEN r.owner_id IS NULL THEN i.title END,
                'resource_title', CASE WHEN r.owner_id IS NULL THEN r.title END,
                'location', CASE WHEN r.owner_id IS NULL THEN i.location END,
                'personal',r.owner_id IS NOT NULL))
            FROM resource_items i JOIN resources r ON r.code=i.resource_code
            WHERE i.code=code_ AND (r.owner_id IS NULL OR r.owner_id=owner_id_)
              AND r.status='published' AND i.active AND r.checked_on IS NOT NULL
              AND (expected_ IS NULL OR r.version=expected_)
        $$;
        REVOKE ALL ON FUNCTION history_chapter(bigint,text,bigint) FROM PUBLIC;
        DO $$ BEGIN
            IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='skillpath_app') THEN
                GRANT EXECUTE ON FUNCTION history_chapter(bigint,text,bigint) TO skillpath_app;
            END IF;
        END $$;

        -- Upgraded routes only establish what could be observed on the upgrade date.
        UPDATE route_nodes SET history_ordinal=ordinal,history_basis='observed',
          history_material=history_chapter(user_id,item_code,material_version);

        CREATE FUNCTION remember_chapter()
        RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public,pg_temp AS $$
        DECLARE
            code_ text;
            version_ bigint;
            prior_ jsonb;
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM s1_rollout WHERE user_id=NEW.user_id AND write_gate
                          AND 's5_history'=ANY(features)) THEN
                NEW.history_material := NULL;
                IF TG_TABLE_NAME='route_nodes' THEN NEW.history_basis := NULL; END IF;
                RETURN NEW;
            END IF;
            IF TG_TABLE_NAME='route_nodes' THEN
                NEW.history_ordinal := NEW.ordinal;
                NEW.history_basis := coalesce(NEW.history_basis,'added');
                code_ := coalesce(NEW.history_material->>'item_id',NEW.item_code);
                version_ := NEW.material_version;
            ELSIF TG_TABLE_NAME='study_sessions' THEN
                code_ := NEW.item_code;
            ELSIF TG_TABLE_NAME='node_notes' THEN
                IF NEW.record_id IS NOT NULL THEN
                    SELECT history_material INTO prior_ FROM study_records
                        WHERE user_id=NEW.user_id AND id=NEW.record_id AND deleted_at IS NULL;
                    NEW.history_material := prior_;
                    RETURN NEW;
                END IF;
                SELECT item_code,material_version INTO code_,version_ FROM route_nodes
                    WHERE user_id=NEW.user_id AND id=NEW.node_id;
            ELSE
                IF NEW.session_id IS NOT NULL THEN
                    -- The catalog can change while a timer is held. A session
                    -- started before the upgrade has no version provenance.
                    SELECT history_material INTO prior_ FROM study_sessions
                        WHERE user_id=NEW.user_id AND id=NEW.session_id;
                    NEW.history_material := prior_;
                    RETURN NEW;
                END IF;
                IF NEW.local_day < (statement_timestamp() AT TIME ZONE
                    (SELECT timezone FROM users WHERE id=NEW.user_id))::date THEN
                    -- Keep an explicitly supplied item code, but never assign
                    -- today's resource version to a backdated entry.
                    NEW.history_material := NULL;
                    RETURN NEW;
                END IF;
                code_ := NEW.item_code;
                IF NEW.route_node_id IS NOT NULL THEN
                    SELECT coalesce(code_,item_code),CASE WHEN code_ IS NULL OR code_=item_code
                         THEN material_version END INTO code_,version_ FROM route_nodes
                      WHERE user_id=NEW.user_id AND id=NEW.route_node_id;
                ELSIF code_ IS NULL AND NEW.task_id IS NOT NULL THEN
                    SELECT item_code INTO code_ FROM tasks WHERE user_id=NEW.user_id AND id=NEW.task_id;
                END IF;
            END IF;
            NEW.history_material := history_chapter(NEW.user_id,code_,version_);
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION remember_chapter() FROM PUBLIC;
        CREATE TRIGGER record_chapter BEFORE INSERT ON study_records
            FOR EACH ROW EXECUTE FUNCTION remember_chapter();
        CREATE TRIGGER session_chapter BEFORE INSERT ON study_sessions
            FOR EACH ROW EXECUTE FUNCTION remember_chapter();
        CREATE TRIGGER node_chapter BEFORE INSERT ON route_nodes
            FOR EACH ROW EXECUTE FUNCTION remember_chapter();
        CREATE TRIGGER note_chapter BEFORE INSERT ON node_notes
            FOR EACH ROW EXECUTE FUNCTION remember_chapter();
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE study_records,study_sessions,node_notes,route_nodes,browsing_events,s1_rollout IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM study_records WHERE history_material IS NOT NULL)
              OR EXISTS(SELECT FROM study_sessions WHERE history_material IS NOT NULL)
              OR EXISTS(SELECT FROM node_notes WHERE history_material IS NOT NULL OR record_id IS NOT NULL)
              OR EXISTS(SELECT FROM route_nodes WHERE history_basis IN ('original','added'))
              OR EXISTS(SELECT FROM browsing_events WHERE goal_id IS NOT NULL OR origin<>'unknown')
            THEN RAISE EXCEPTION 'Keep 0029 for compatibility reads. Do not discard history.';
            END IF;
        END $$;
        UPDATE s1_rollout SET features=array_remove(features,'s5_history'),generation=generation+1
            WHERE 's5_history'=ANY(features);
        DROP TRIGGER record_chapter ON study_records;
        DROP TRIGGER session_chapter ON study_sessions;
        DROP TRIGGER node_chapter ON route_nodes;
        DROP TRIGGER note_chapter ON node_notes;
        DROP FUNCTION remember_chapter(),history_chapter(bigint,text,bigint);
        ALTER TABLE browsing_events DROP COLUMN goal_id,DROP COLUMN origin;
        ALTER TABLE node_notes DROP COLUMN record_id,DROP COLUMN history_material;
        ALTER TABLE route_nodes DROP COLUMN history_ordinal,DROP COLUMN history_basis,DROP COLUMN history_material;
        ALTER TABLE study_records DROP COLUMN history_material;
        ALTER TABLE study_sessions DROP COLUMN history_material;
    """)
