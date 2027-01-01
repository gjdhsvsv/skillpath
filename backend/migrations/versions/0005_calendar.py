"""Weekly availability, saved previews and one confirmed plan per learner and week."""

from alembic import op

revision = "0005_calendar"
down_revision = "0004_tongji"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE goals ADD COLUMN importance smallint NOT NULL DEFAULT 1
            CHECK (importance BETWEEN 0 AND 2);

        CREATE TABLE planning_state (
            user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
            sample_day date
        );
        INSERT INTO planning_state(user_id) SELECT id FROM users;

        CREATE TABLE time_rules (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            week_start date NOT NULL CHECK (extract(isodow FROM week_start)=1),
            scope text NOT NULL CHECK (scope IN ('future','once')),
            slots jsonb NOT NULL CHECK (jsonb_typeof(slots)='array'),
            PRIMARY KEY (user_id,week_start,scope)
        );

        CREATE TABLE weekly_plans (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            week_start date NOT NULL CHECK (extract(isodow FROM week_start)=1),
            version_no integer NOT NULL CHECK (version_no>0),
            base_plan_id uuid,
            input_revision bigint NOT NULL CHECK (input_revision>0),
            basis text NOT NULL,
            status text NOT NULL CHECK (status IN ('candidate','current','history','rejected')),
            strategy text NOT NULL CHECK (strategy IN ('initial','local','week')),
            available_min integer NOT NULL CHECK (available_min BETWEEN 0 AND 10080),
            cap_min integer NOT NULL CHECK (cap_min = available_min*4/5),
            scheduled_min integer NOT NULL CHECK (scheduled_min>=0),
            conflicts text[] NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            confirmed_at timestamptz,
            UNIQUE(user_id,id),
            UNIQUE(user_id,week_start,id),
            UNIQUE(user_id,week_start,version_no),
            FOREIGN KEY (user_id,week_start,base_plan_id)
                REFERENCES weekly_plans (user_id,week_start,id)
        );
        CREATE UNIQUE INDEX current_user_week ON weekly_plans(user_id,week_start)
            WHERE status='current';

        CREATE TABLE plan_entries (
            user_id bigint NOT NULL,
            plan_id uuid NOT NULL,
            task_id bigint NOT NULL,
            title text NOT NULL,
            goal_titles text[] NOT NULL,
            day date,
            start_min integer,
            minutes integer NOT NULL CHECK (minutes>0),
            old_day date,
            old_start_min integer,
            completed boolean NOT NULL,
            locked boolean NOT NULL,
            change text NOT NULL CHECK (change IN ('added','retained','moved','unplaced')),
            reason text NOT NULL,
            deadline_impact text,
            PRIMARY KEY (user_id,plan_id,task_id),
            FOREIGN KEY (user_id,plan_id) REFERENCES weekly_plans(user_id,id) ON DELETE CASCADE,
            FOREIGN KEY (user_id,task_id) REFERENCES tasks(user_id,id) ON DELETE CASCADE,
            CHECK ((day IS NULL)=(start_min IS NULL)),
            CHECK ((day IS NULL)=(change='unplaced')),
            CHECK (start_min>=0 AND start_min+minutes<=1440),
            CHECK ((old_day IS NULL)=(old_start_min IS NULL))
        );
        CREATE INDEX planned_task ON plan_entries (user_id,task_id);
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE plan_entries, weekly_plans, time_rules, planning_state;
        ALTER TABLE goals DROP COLUMN importance;
    """)
