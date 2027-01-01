"""Connect an authenticated action to its existing plan version without copying study text."""

from alembic import op

revision = "0019_plan_trace"
down_revision = "0018_privacy_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE account_events
            ADD COLUMN plan_id uuid REFERENCES weekly_plans(id) ON DELETE SET NULL;
        CREATE INDEX account_events_plan ON account_events(plan_id) WHERE plan_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM account_events WHERE plan_id IS NOT NULL) THEN
                RAISE EXCEPTION 'M6 data would be lost: plan audit references';
            END IF;
        END $guard$;
        ALTER TABLE account_events DROP COLUMN plan_id;
    """)
