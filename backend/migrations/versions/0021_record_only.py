"""Preserve historical outcomes while allowing an explicitly ungraded activity."""

from alembic import op

revision = "0021_record_only"
down_revision = "0021_s1_rollout"


def upgrade() -> None:
    # Keep the historical import default for unchanged v1 fixture/import SQL.
    # Every web entry point binds result explicitly, including NULL in v2.
    # The route migration adds the owner/goal/node FK once route_nodes exists.
    op.execute("""
        ALTER TABLE study_records
            ALTER COLUMN result DROP NOT NULL,
            DROP CONSTRAINT study_remaining,
            ADD CONSTRAINT study_remaining CHECK (
                remaining_min IS NULL OR
                (remaining_min > 0 AND result IS NOT DISTINCT FROM 'partial')
            ),
            ADD COLUMN route_goal_id bigint,
            ADD COLUMN route_node_id uuid,
            ADD CONSTRAINT record_node_pair CHECK (
                (route_goal_id IS NULL) = (route_node_id IS NULL)
            );
        CREATE INDEX record_node ON study_records(user_id, route_goal_id, route_node_id)
            WHERE route_node_id IS NOT NULL;
    """)


def downgrade() -> None:
    # Do not turn an activity into a completion to accommodate an older schema.
    op.execute("""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM study_records WHERE result IS NULL OR route_node_id IS NOT NULL)
            THEN RAISE EXCEPTION 'New activity data exists. Keep the compatible reader.';
            END IF;
        END $guard$;
        ALTER TABLE study_records
            DROP COLUMN route_goal_id, DROP COLUMN route_node_id,
            DROP CONSTRAINT study_remaining,
            ADD CONSTRAINT study_remaining CHECK (
                remaining_min IS NULL OR (remaining_min > 0 AND result='partial')
            ),
            ALTER COLUMN result SET DEFAULT 'completed',
            ALTER COLUMN result SET NOT NULL;
    """)
