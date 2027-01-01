"""Explicit, per-learner compatibility cohort. No automatic production enablement."""

from alembic import op

revision = "0021_s1_rollout"
down_revision = "0020_retry_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE s1_rollout (
            user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            write_gate boolean NOT NULL DEFAULT false,
            features text[] NOT NULL DEFAULT '{}',
            generation bigint NOT NULL DEFAULT 1 CHECK(generation > 0)
        );
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT FROM s1_rollout) THEN
            RAISE EXCEPTION 'Restore compatibility reads instead of removing an active cohort';
          END IF;
        END $$;
        DROP TABLE s1_rollout;
    """)
