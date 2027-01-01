"""Keep the original timestamp when a learner updates an existing step note."""

from alembic import op

revision = "0025_memo_updated_at"
down_revision = "0024_learning_history"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE node_notes ADD COLUMN updated_at timestamptz;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE node_notes IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM node_notes WHERE updated_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Keep note edit history. Disable lesson writes instead.';
            END IF;
        END $guard$;
        ALTER TABLE node_notes DROP COLUMN updated_at;
    """)
