"""Study attempts, durable progress and difficulties for the monthly practice."""

from alembic import op

revision = "0006_study"
down_revision = "0005_calendar"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE study_sessions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            task_id bigint NOT NULL,
            recommendation_id uuid,
            item_code text REFERENCES resource_items,
            title text NOT NULL,
            completion_rule text NOT NULL,
            scope_kind text NOT NULL CHECK (scope_kind IN ('task','step')),
            stop_at text,
            estimated_min int CHECK (estimated_min > 0),
            position text,
            position_edited boolean NOT NULL DEFAULT false,
            segment_login_id bigint,
            state text NOT NULL CHECK (state IN ('running','paused','abandoned','settled')),
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            started_at timestamptz NOT NULL,
            segment_started_at timestamptz,
            elapsed_sec int NOT NULL DEFAULT 0 CHECK (elapsed_sec >= 0),
            pauses jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(pauses)='array'),
            ended_at timestamptz,
            CHECK ((state='running') = (segment_started_at IS NOT NULL)),
            CHECK ((state IN ('settled','abandoned')) = (ended_at IS NOT NULL)),
            CHECK (ended_at >= started_at),
            CHECK ((scope_kind='step') = (stop_at IS NOT NULL)),
            UNIQUE (user_id,task_id,id),
            FOREIGN KEY (user_id,task_id) REFERENCES tasks(user_id,id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX one_running ON study_sessions(user_id) WHERE state='running';
        CREATE UNIQUE INDEX one_main_attempt ON study_sessions(user_id,task_id)
            WHERE state IN ('running','paused') AND recommendation_id IS NULL;
        CREATE UNIQUE INDEX one_review_attempt ON study_sessions(user_id,recommendation_id)
            WHERE state IN ('running','paused') AND recommendation_id IS NOT NULL;

        ALTER TABLE study_records
            ADD COLUMN public_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            ADD COLUMN session_id uuid UNIQUE,
            ADD COLUMN recommendation_id uuid,
            ADD COLUMN version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            ADD COLUMN title text,
            ADD COLUMN item_code text REFERENCES resource_items,
            ADD COLUMN result text NOT NULL DEFAULT 'completed'
                CHECK (result IN ('completed','partial','unfinished')),
            ADD COLUMN scope_kind text NOT NULL DEFAULT 'task' CHECK (scope_kind IN ('task','step')),
            ADD COLUMN position text,
            ADD COLUMN remaining_min int CONSTRAINT study_remaining
                CHECK (remaining_min IS NULL OR (remaining_min > 0 AND result='partial')),
            ADD COLUMN feeling text,
            ADD COLUMN note text,
            ADD COLUMN duration_mode text NOT NULL DEFAULT 'measured'
                CHECK (duration_mode IN ('measured','estimated','corrected')),
            ADD UNIQUE (user_id,session_id,id),
            ADD FOREIGN KEY (user_id,task_id,session_id)
                REFERENCES study_sessions(user_id,task_id,id) ON DELETE CASCADE;
        CREATE INDEX study_day ON study_records(user_id,local_day);

        CREATE TABLE difficulties (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            task_id bigint NOT NULL,
            session_id uuid NOT NULL,
            record_id bigint,
            category text NOT NULL CHECK (category IN ('knowledge','environment')),
            description text NOT NULL,
            state text NOT NULL DEFAULT 'open' CHECK (state IN ('open','resolved')),
            resolution text,
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            source_version bigint NOT NULL DEFAULT 1 CHECK (source_version > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id,task_id,id),
            FOREIGN KEY (user_id,task_id,session_id)
                REFERENCES study_sessions(user_id,task_id,id) ON DELETE CASCADE,
            FOREIGN KEY (user_id,session_id,record_id)
                REFERENCES study_records(user_id,session_id,id) ON DELETE CASCADE
        );
        CREATE INDEX difficulties_by_session ON difficulties(user_id,session_id);
        ALTER TABLE study_sessions ADD CONSTRAINT review_source
            FOREIGN KEY (user_id,task_id,recommendation_id)
            REFERENCES difficulties(user_id,task_id,id) ON DELETE CASCADE;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE study_sessions DROP CONSTRAINT review_source;
        DROP TABLE difficulties;
        DROP INDEX study_day;
        ALTER TABLE study_records
            DROP COLUMN public_id, DROP COLUMN session_id, DROP COLUMN recommendation_id,
            DROP COLUMN version, DROP COLUMN title, DROP COLUMN item_code, DROP COLUMN result,
            DROP COLUMN scope_kind, DROP COLUMN position, DROP COLUMN remaining_min,
            DROP COLUMN feeling, DROP COLUMN note, DROP COLUMN duration_mode;
        DROP TABLE study_sessions;
    """)
