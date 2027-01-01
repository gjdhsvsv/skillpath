"""The prototype has a single, opt-in external purpose. Keep candidates on their draft."""

from alembic import op

revision = "0003_goal_analysis"
down_revision = "0002_goals"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users
            ADD COLUMN ai_enabled boolean NOT NULL DEFAULT false,
            ADD COLUMN allow_goal_parse boolean NOT NULL DEFAULT false,
            ADD COLUMN auth_rev bigint NOT NULL DEFAULT 1;
        ALTER TABLE edit_drafts ADD COLUMN candidate jsonb;
        CREATE TABLE ai_calls (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            source_id uuid NOT NULL,
            source_version bigint NOT NULL,
            auth_rev bigint NOT NULL,
            purpose text NOT NULL DEFAULT 'goal_parse',
            model text NOT NULL DEFAULT 'qwen3.5-flash',
            template_version text NOT NULL DEFAULT 'goal-1',
            reserved_tokens integer NOT NULL CHECK (reserved_tokens > 0),
            input_tokens bigint CHECK (input_tokens >= 0),
            output_tokens bigint CHECK (output_tokens >= 0),
            state text NOT NULL DEFAULT 'reserved' CHECK (
                state IN ('reserved','running','cancelled','uncertain','invalid','stale','succeeded')
            ),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz,
            finished_at timestamptz,
            UNIQUE(user_id,purpose,source_id,source_version)
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE ai_calls;
        ALTER TABLE edit_drafts DROP COLUMN candidate;
        ALTER TABLE users DROP COLUMN ai_enabled, DROP COLUMN allow_goal_parse, DROP COLUMN auth_rev;
    """)
