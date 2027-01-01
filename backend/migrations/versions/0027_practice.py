"""Private practice entries use the same ownership, trash and erasure journal as notes."""

from alembic import op

revision = "0027_practice"
down_revision = "0026_discovery"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE node_notes DROP CONSTRAINT node_notes_kind_check,
          ADD COLUMN exercise_code text,
          ADD COLUMN edition bigint,
          ADD CONSTRAINT node_notes_kind_check CHECK (
            (kind IN ('note','bookmark') AND exercise_code IS NULL AND edition IS NULL)
            OR (kind IN ('exercise','solution','correction','method')
                AND exercise_code IS NOT NULL AND exercise_code IN ('01','02','03','04','step')
                AND ((kind='exercise' AND edition IS NULL) OR
                     (kind<>'exercise' AND edition IS NOT NULL AND edition>0)))
          );
        CREATE UNIQUE INDEX node_exercise ON node_notes(user_id,node_id,exercise_code)
            WHERE kind='exercise' AND deleted_at IS NULL;
        CREATE UNIQUE INDEX node_edition ON node_notes(user_id,node_id,exercise_code,edition)
            WHERE edition IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE node_notes,s1_rollout IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
          IF EXISTS (SELECT FROM node_notes WHERE exercise_code IS NOT NULL) THEN
            RAISE EXCEPTION 'Keep 0027 for compatibility reads. Disable writes without dropping practice history.';
          END IF;
        END $$;
        -- Empty histories can roll back. Do not leave a capability enabled on
        -- a schema unable to store it, even after a later re-upgrade.
        UPDATE s1_rollout SET features=array_remove(features,'s4_learning'),generation=generation+1
          WHERE 's4_learning'=ANY(features);
        DROP INDEX node_exercise,node_edition;
        ALTER TABLE node_notes DROP CONSTRAINT node_notes_kind_check,
          DROP COLUMN exercise_code, DROP COLUMN edition,
          ADD CONSTRAINT node_notes_kind_check CHECK(kind IN ('note','bookmark'));
    """)
