"""Personal resources, reviewed publications, chapter history and course changes."""

from alembic import op

revision = "0011_library"
down_revision = "0010_calendar"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE resources
            ADD COLUMN owner_id bigint REFERENCES users ON DELETE CASCADE,
            ADD COLUMN version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            ADD COLUMN library_managed boolean NOT NULL DEFAULT false,
            ADD COLUMN source text,
            ADD COLUMN author text,
            ADD COLUMN audience text,
            ADD COLUMN difficulty smallint CHECK (difficulty BETWEEN 1 AND 5),
            ADD COLUMN minutes integer CHECK (minutes > 0),
            ADD UNIQUE (owner_id, code),
            ADD CHECK (owner_id IS NULL OR library_managed),
            ALTER COLUMN url DROP NOT NULL,
            ALTER COLUMN language DROP NOT NULL,
            ALTER COLUMN cost DROP NOT NULL,
            ALTER COLUMN currency DROP NOT NULL,
            ALTER COLUMN checked_on DROP NOT NULL;
        CREATE INDEX library_owner ON resources(owner_id, status);

        ALTER TABLE resource_items
            DROP CONSTRAINT resource_items_resource_code_position_key,
            DROP CONSTRAINT resource_items_resource_code_fkey,
            ADD CONSTRAINT resource_items_resource_code_fkey FOREIGN KEY (resource_code) REFERENCES resources ON DELETE CASCADE,
            ADD COLUMN active boolean NOT NULL DEFAULT true,
            ADD COLUMN location text,
            ADD COLUMN unmapped jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(unmapped)='array'),
            ALTER COLUMN minutes DROP NOT NULL,
            ALTER COLUMN url DROP NOT NULL;
        CREATE UNIQUE INDEX library_active_chapter ON resource_items(resource_code,position)
            WHERE active;
        CREATE INDEX library_chapters ON resource_items(resource_code);
        ALTER TABLE item_topics DROP CONSTRAINT item_topics_item_code_fkey,
            ADD CONSTRAINT item_topics_item_code_fkey FOREIGN KEY (item_code) REFERENCES resource_items ON DELETE CASCADE;

        CREATE TABLE goal_resources (
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            resource_code text NOT NULL,
            PRIMARY KEY(user_id, goal_id, resource_code),
            FOREIGN KEY(user_id, goal_id) REFERENCES goals(user_id, id) ON DELETE CASCADE,
            FOREIGN KEY(user_id, resource_code) REFERENCES resources(owner_id, code) ON DELETE CASCADE
        );
        CREATE INDEX library_links ON goal_resources(user_id,resource_code);
        CREATE TABLE library_positions (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            item_code text NOT NULL REFERENCES resource_items ON DELETE CASCADE,
            position text NOT NULL,
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, item_code)
        );
        CREATE TABLE library_versions (
            resource_code text NOT NULL REFERENCES resources ON DELETE CASCADE,
            version bigint NOT NULL,
            snapshot jsonb NOT NULL,
            saved_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (resource_code, version)
        );
        CREATE TABLE library_changes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal >= 0),
            old_resource text REFERENCES resources ON DELETE SET NULL,
            new_resource text REFERENCES resources ON DELETE SET NULL,
            start_item_code text REFERENCES resource_items ON DELETE SET NULL,
            reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY(user_id, goal_id) REFERENCES goals(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX library_changes_goal ON library_changes(user_id,goal_id,created_at);
        CREATE TABLE material_reviews (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            submitted_by bigint REFERENCES users ON DELETE SET NULL,
            decided_by bigint REFERENCES users ON DELETE SET NULL,
            operation text NOT NULL CHECK (operation IN ('create','update','withdraw')),
            target_id text REFERENCES resources,
            base_version bigint,
            items jsonb NOT NULL CHECK (jsonb_typeof(items)='array'),
            state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','published','rejected')),
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            reason text,
            published_codes text[] NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now(),
            decided_at timestamptz,
            CHECK ((operation='create' AND target_id IS NULL AND base_version IS NULL)
                OR (operation<>'create' AND target_id IS NOT NULL AND base_version IS NOT NULL))
        );
        CREATE INDEX material_reviews_queue ON material_reviews(state,created_at);
    """)


def downgrade() -> None:
    # Older versions cannot isolate privately owned rows or represent historical chapters.
    op.execute("""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM resources WHERE library_managed OR owner_id IS NOT NULL
                       OR version<>1 OR url IS NULL OR language IS NULL OR cost IS NULL
                       OR currency IS NULL OR checked_on IS NULL OR author IS NOT NULL
                       OR source IS NOT NULL OR audience IS NOT NULL OR difficulty IS NOT NULL
                       OR minutes IS NOT NULL)
                OR EXISTS (SELECT FROM resource_items WHERE NOT active OR location IS NOT NULL
                           OR minutes IS NULL OR url IS NULL OR unmapped<>'[]'::jsonb)
                OR EXISTS (SELECT FROM library_positions) OR EXISTS (SELECT FROM library_versions)
                OR EXISTS (SELECT FROM goal_resources) OR EXISTS (SELECT FROM library_changes)
                OR EXISTS (SELECT FROM material_reviews)
            THEN
                RAISE EXCEPTION 'Library data exists. Downgrade would lose material or ownership history.';
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='skillpath_app') THEN
                REVOKE INSERT(code,owner_id,library_managed,title,kind,url,source,author,language,cost,
                    currency,audience,difficulty,minutes,checked_on,status),
                    DELETE,UPDATE(title,kind,url,source,author,language,cost,currency,audience,
                    difficulty,minutes,checked_on,status,library_managed,version)
                    ON resources FROM skillpath_app;
                REVOKE INSERT(code,resource_code,title,position,minutes,device,url,location,unmapped),
                    UPDATE(active,position) ON resource_items FROM skillpath_app;
                REVOKE INSERT ON item_topics FROM skillpath_app;
                REVOKE UPDATE(primary_resource_code) ON stages FROM skillpath_app;
                REVOKE UPDATE(item_code,topic_code,completion_rule,reason,device,estimated_min) ON tasks FROM skillpath_app;
                REVOKE UPDATE(item_code,completion_rule) ON study_sessions FROM skillpath_app;
                REVOKE UPDATE(item_code) ON study_records FROM skillpath_app;
            END IF;
        END $guard$;
        DROP TABLE material_reviews,library_changes,library_versions,library_positions,goal_resources;
        ALTER TABLE item_topics DROP CONSTRAINT item_topics_item_code_fkey,
            ADD CONSTRAINT item_topics_item_code_fkey FOREIGN KEY (item_code) REFERENCES resource_items;
        DROP INDEX library_active_chapter, library_chapters;
        ALTER TABLE resource_items DROP CONSTRAINT resource_items_resource_code_fkey,
            ADD CONSTRAINT resource_items_resource_code_fkey FOREIGN KEY (resource_code) REFERENCES resources,
            ADD UNIQUE (resource_code,position),
            DROP COLUMN active, DROP COLUMN location, DROP COLUMN unmapped,
            ALTER COLUMN minutes SET NOT NULL, ALTER COLUMN url SET NOT NULL;
        ALTER TABLE resources DROP COLUMN owner_id, DROP COLUMN version, DROP COLUMN library_managed,
            DROP COLUMN source, DROP COLUMN author, DROP COLUMN audience,
            DROP COLUMN difficulty, DROP COLUMN minutes,
            ALTER COLUMN url SET NOT NULL, ALTER COLUMN language SET NOT NULL,
            ALTER COLUMN cost SET NOT NULL, ALTER COLUMN currency SET NOT NULL,
            ALTER COLUMN checked_on SET NOT NULL;
    """)
