"""Bind current consent and usage to one explicitly configured model endpoint."""

from alembic import op

revision = "0004_tongji"
down_revision = "0003_goal_analysis"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN goal_target text;
        ALTER TABLE ai_calls
            ALTER COLUMN model DROP DEFAULT,
            ALTER COLUMN template_version DROP DEFAULT,
            ADD COLUMN base_url text,
            ADD COLUMN response_model text,
            ADD COLUMN reasoning_present boolean,
            ADD COLUMN reasoning_tokens bigint CHECK (reasoning_tokens >= 0);
        -- Old calls retain their original model. Prior permission cannot move to a new service.
        UPDATE users SET allow_goal_parse=false, auth_rev=auth_rev+1 WHERE allow_goal_parse;
        UPDATE edit_drafts SET candidate=NULL WHERE candidate IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE users SET allow_goal_parse=false,auth_rev=auth_rev+1 WHERE allow_goal_parse;
        UPDATE edit_drafts SET candidate=NULL WHERE candidate IS NOT NULL;
        ALTER TABLE users DROP COLUMN goal_target;
        ALTER TABLE ai_calls
            ALTER COLUMN model SET DEFAULT 'qwen3.5-flash',
            ALTER COLUMN template_version SET DEFAULT 'goal-1',
            DROP COLUMN base_url, DROP COLUMN response_model,
            DROP COLUMN reasoning_present, DROP COLUMN reasoning_tokens;
    """)
