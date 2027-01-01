"""Only queue source identifiers. Keep suggestions with the owner's difficulty."""

from alembic import op

revision = "0007_reviews"
down_revision = "0006_study"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN allow_difficulty_review boolean NOT NULL DEFAULT false,
            ADD COLUMN review_target text,
            ADD COLUMN goal_rev bigint NOT NULL DEFAULT 1,
            ADD COLUMN review_rev bigint NOT NULL DEFAULT 1;
        UPDATE users SET goal_rev=auth_rev,review_rev=auth_rev;
        ALTER TABLE difficulties ADD COLUMN suggestion jsonb, ADD COLUMN chosen_action text,
            ADD UNIQUE(user_id,id);
        CREATE TABLE review_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL,
            source_id uuid NOT NULL,
            source_version bigint NOT NULL CHECK(source_version>0),
            auth_rev bigint NOT NULL,
            target text NOT NULL,
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            status text NOT NULL DEFAULT 'queued'
                CHECK(status IN ('queued','running','succeeded','needs_review','cancelled','stale','failed')),
            decision text CHECK(decision IN ('accept','reject')),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz,
            finished_at timestamptz,
            UNIQUE(user_id,source_id,source_version),
            FOREIGN KEY (user_id,source_id) REFERENCES difficulties(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX review_waiting ON review_jobs(created_at) WHERE status IN ('queued','running');
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE review_jobs;
        ALTER TABLE difficulties DROP COLUMN suggestion, DROP COLUMN chosen_action,
            DROP CONSTRAINT difficulties_user_id_id_key;
        ALTER TABLE users DROP COLUMN review_target, DROP COLUMN allow_difficulty_review,
            DROP COLUMN goal_rev, DROP COLUMN review_rev;
    """)
