"""Editable goal drafts, confirmation and the stages of the monthly-report prototype."""

from alembic import op

revision = "0002_goals"
down_revision = "0001_workspace"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE edit_drafts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind='goal'),
            draft_key text NOT NULL CHECK (length(draft_key) BETWEEN 1 AND 80),
            content jsonb NOT NULL,
            saved_at timestamptz NOT NULL DEFAULT now(),
            version bigint NOT NULL DEFAULT 1,
            UNIQUE (user_id, kind, draft_key)
        );
        CREATE INDEX draft_listing ON edit_drafts (user_id, saved_at DESC, id DESC);

        CREATE TABLE request_keys (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            operation text NOT NULL,
            request_id uuid NOT NULL,
            input_tag text NOT NULL,
            result_ref text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, operation, request_id)
        );

        ALTER TABLE goals
            ADD COLUMN version bigint NOT NULL DEFAULT 1,
            ADD COLUMN deadline date,
            ADD COLUMN template_code text REFERENCES goal_templates,
            ADD COLUMN route_options jsonb NOT NULL DEFAULT '{}',
            ADD COLUMN input_revision bigint;
        CREATE TABLE stages (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL,
            goal_id bigint NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal > 0),
            title text NOT NULL,
            milestone text NOT NULL,
            primary_resource_code text REFERENCES resources,
            UNIQUE (user_id, goal_id, id),
            UNIQUE (user_id, goal_id, ordinal),
            FOREIGN KEY (user_id, goal_id) REFERENCES goals (user_id, id) ON DELETE CASCADE
        );

        ALTER TABLE tasks
            ADD COLUMN public_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            ADD COLUMN topic_code text REFERENCES topics,
            ADD COLUMN item_code text REFERENCES resource_items,
            ADD COLUMN device text,
            ADD COLUMN completion_rule text,
            ADD COLUMN reason text;
        ALTER TABLE task_goals
            ADD COLUMN stage_id bigint,
            ADD FOREIGN KEY (user_id, goal_id, stage_id) REFERENCES stages (user_id, goal_id, id);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE task_goals DROP COLUMN stage_id;
        ALTER TABLE tasks DROP COLUMN public_id, DROP COLUMN topic_code, DROP COLUMN item_code,
                          DROP COLUMN device, DROP COLUMN completion_rule, DROP COLUMN reason;
        DROP TABLE stages, request_keys, edit_drafts;
        ALTER TABLE goals DROP COLUMN version, DROP COLUMN deadline, DROP COLUMN template_code,
                          DROP COLUMN route_options, DROP COLUMN input_revision;
    """)
