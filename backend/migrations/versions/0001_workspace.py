"""M1 accounts, private learning facts and the Python starter catalog."""

from alembic import op

revision = "0001_workspace"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE users (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            public_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            username text NOT NULL CHECK (length(username) BETWEEN 1 AND 64),
            password_hash text NOT NULL,
            role text NOT NULL DEFAULT 'learner' CHECK (role IN ('learner', 'admin')),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled', 'closing')),
            session_epoch integer NOT NULL DEFAULT 1,
            timezone text NOT NULL DEFAULT 'Asia/Shanghai'
        );
        CREATE UNIQUE INDEX users_username ON users (lower(username));

        CREATE TABLE login_sessions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL REFERENCES users,
            token_hash text NOT NULL UNIQUE,
            epoch integer NOT NULL,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz
        );
        CREATE INDEX login_sessions_user_expiry ON login_sessions (user_id, expires_at);
        CREATE INDEX login_sessions_expiry ON login_sessions (expires_at);

        CREATE TABLE goals (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            public_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users,
            title text NOT NULL,
            criteria text NOT NULL,
            state text NOT NULL DEFAULT 'active',
            UNIQUE (user_id, id)
        );
        CREATE TABLE tasks (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL REFERENCES users,
            title text NOT NULL,
            estimated_min integer NOT NULL CHECK (estimated_min > 0),
            state text NOT NULL CHECK (state IN ('pending', 'completed')),
            completed_at timestamptz,
            CHECK ((state = 'completed') = (completed_at IS NOT NULL)),
            UNIQUE (user_id, id)
        );
        CREATE TABLE task_goals (
            user_id bigint NOT NULL,
            task_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal > 0),
            PRIMARY KEY (user_id, task_id, goal_id),
            FOREIGN KEY (user_id, task_id) REFERENCES tasks (user_id, id),
            FOREIGN KEY (user_id, goal_id) REFERENCES goals (user_id, id)
        );
        CREATE TABLE task_links (
            user_id bigint NOT NULL,
            before_id bigint NOT NULL,
            after_id bigint NOT NULL,
            PRIMARY KEY (user_id, before_id, after_id),
            FOREIGN KEY (user_id, before_id) REFERENCES tasks (user_id, id),
            FOREIGN KEY (user_id, after_id) REFERENCES tasks (user_id, id),
            CHECK (before_id <> after_id)
        );
        CREATE TABLE study_records (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL,
            task_id bigint NOT NULL,
            occurred_at timestamptz NOT NULL,
            local_day date NOT NULL,
            duration_sec integer NOT NULL CHECK (duration_sec >= 0),
            origin_key text NOT NULL,
            UNIQUE (user_id, origin_key),
            FOREIGN KEY (user_id, task_id) REFERENCES tasks (user_id, id)
        );

        CREATE TABLE seed_imports (
            package text PRIMARY KEY,
            version text NOT NULL,
            digest text NOT NULL,
            imported_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE topics (
            code text PRIMARY KEY,
            name text NOT NULL,
            description text NOT NULL,
            minutes integer NOT NULL CHECK (minutes > 0),
            difficulty smallint NOT NULL CHECK (difficulty BETWEEN 1 AND 5)
        );
        CREATE TABLE topic_edges (
            from_code text NOT NULL REFERENCES topics,
            to_code text NOT NULL REFERENCES topics,
            kind text NOT NULL,
            PRIMARY KEY (from_code, to_code),
            CHECK (from_code <> to_code)
        );
        CREATE TABLE resources (
            code text PRIMARY KEY,
            title text NOT NULL,
            kind text NOT NULL,
            url text NOT NULL,
            language text NOT NULL,
            cost numeric(12,2) NOT NULL CHECK (cost >= 0),
            currency text NOT NULL,
            checked_on date NOT NULL,
            status text NOT NULL CHECK (status IN ('preview', 'published', 'withdrawn'))
        );
        CREATE TABLE resource_items (
            code text PRIMARY KEY,
            resource_code text NOT NULL REFERENCES resources,
            title text NOT NULL,
            position integer NOT NULL CHECK (position > 0),
            minutes integer NOT NULL CHECK (minutes > 0),
            device text NOT NULL,
            url text NOT NULL,
            UNIQUE (resource_code, position)
        );
        CREATE TABLE item_topics (
            item_code text NOT NULL REFERENCES resource_items,
            topic_code text NOT NULL REFERENCES topics,
            coverage text NOT NULL,
            guidance text NOT NULL,
            PRIMARY KEY (item_code, topic_code)
        );
        CREATE TABLE goal_templates (
            code text PRIMARY KEY,
            title text NOT NULL,
            criteria text NOT NULL,
            stages jsonb NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE goal_templates, item_topics, resource_items, resources, topic_edges, topics,
                   seed_imports, study_records, task_links, task_goals, tasks, goals,
                   login_sessions, users
    """)
