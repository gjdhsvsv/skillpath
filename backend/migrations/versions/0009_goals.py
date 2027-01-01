"""Goal lifecycle, reusable learning evidence and the public topic catalog."""

from alembic import op

revision = "0009_goals"
down_revision = "0008_accounts"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE learning_domains (
            code text PRIMARY KEY, title text NOT NULL, active boolean NOT NULL DEFAULT true
        );
        INSERT INTO learning_domains(code,title) VALUES ('python','Python');
        ALTER TABLE topics
            ADD COLUMN domain_id text NOT NULL DEFAULT 'python' REFERENCES learning_domains,
            ADD COLUMN active boolean NOT NULL DEFAULT true,
            ADD COLUMN merged_into text REFERENCES topics,
            ADD CONSTRAINT topic_merge CHECK (merged_into IS NULL OR (NOT active AND merged_into<>code));
        ALTER TABLE topic_edges DROP CONSTRAINT topic_edges_pkey,
            ADD PRIMARY KEY (from_code,to_code,kind),
            ADD CONSTRAINT edge_type CHECK (kind IN ('required','contains','shared','related'));
        CREATE TABLE catalog_revision (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            group_minimum integer CHECK (group_minimum>=5),
            version bigint NOT NULL DEFAULT 1
        );
        INSERT INTO catalog_revision DEFAULT VALUES;
        ALTER TABLE goals DROP CONSTRAINT goals_importance_check;
        ALTER TABLE goals RENAME COLUMN importance TO priority;
        UPDATE goals SET priority=1+2*priority;
        ALTER TABLE goals ALTER COLUMN priority SET DEFAULT 3,
            ADD CONSTRAINT priority_range CHECK (priority BETWEEN 1 AND 5),
            ADD COLUMN kind text NOT NULL DEFAULT 'project' CHECK (kind IN ('course','skill','project')),
            ADD COLUMN domain_id text NOT NULL DEFAULT 'python' REFERENCES learning_domains,
            ADD COLUMN experience text NOT NULL DEFAULT '',
            ADD COLUMN achieved_at timestamptz,
            ADD COLUMN state_before_trash text,
            ADD COLUMN deleted_at timestamptz,
            ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
            ADD CONSTRAINT goal_lifecycle CHECK
                (state IN ('pending','active','paused','completed','archived','trashed')),
            ADD CONSTRAINT trash_time CHECK ((state='trashed')=(deleted_at IS NOT NULL));
        ALTER TABLE task_goals ADD COLUMN skipped boolean NOT NULL DEFAULT false,
            ADD COLUMN removed boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT removed_is_skipped CHECK (NOT removed OR skipped);
        CREATE INDEX goals_by_owner_state ON goals(user_id,state);
        CREATE INDEX tasks_by_goal ON task_goals(user_id,goal_id,ordinal);
        CREATE TABLE knowledge_status (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            topic_code text NOT NULL REFERENCES topics,
            level text NOT NULL CHECK (level IN ('unknown','learning','struggling','understood','applied')),
            needs_review boolean NOT NULL DEFAULT false,
            review_requested boolean NOT NULL DEFAULT false,
            version bigint NOT NULL DEFAULT 1,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id,topic_code)
        );
        CREATE TABLE knowledge_evidence (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            topic_code text NOT NULL REFERENCES topics,
            level text NOT NULL CHECK (level IN ('unknown','learning','struggling','understood','applied')),
            reason text NOT NULL, evidence_refs uuid[] NOT NULL DEFAULT '{}',
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX evidence_by_topic ON knowledge_evidence(user_id,topic_code,created_at);
    """)


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM goals WHERE kind<>'project' OR state NOT IN ('active','pending')
                       OR experience<>'' OR priority IN (2,4) OR domain_id<>'python'
                       OR route_options->'target_topic_ids' <> '[]'::jsonb)
                OR EXISTS (SELECT FROM knowledge_status)
                OR EXISTS (SELECT FROM knowledge_evidence)
                OR EXISTS (SELECT FROM task_goals WHERE skipped)
                OR EXISTS (SELECT FROM learning_domains WHERE code<>'python')
                OR EXISTS (SELECT FROM topics WHERE NOT active)
                OR EXISTS (SELECT FROM topic_edges WHERE kind<>'required') THEN
                RAISE EXCEPTION 'M6 data would be lost. Restore a verified pre-upgrade backup instead.';
            END IF;
        END $$;
        DROP TABLE knowledge_evidence, knowledge_status;
        DROP INDEX tasks_by_goal;
        DROP INDEX goals_by_owner_state;
        ALTER TABLE task_goals DROP COLUMN removed, DROP COLUMN skipped;
        ALTER TABLE goals DROP CONSTRAINT priority_range,
            DROP COLUMN kind, DROP COLUMN domain_id, DROP COLUMN experience,
            DROP COLUMN achieved_at, DROP COLUMN state_before_trash, DROP COLUMN deleted_at,
            DROP COLUMN created_at, DROP COLUMN updated_at, DROP CONSTRAINT goal_lifecycle;
        UPDATE goals SET priority=(priority-1)/2;
        ALTER TABLE goals RENAME COLUMN priority TO importance;
        ALTER TABLE goals ALTER COLUMN importance SET DEFAULT 1,
            ADD CONSTRAINT goals_importance_check CHECK (importance BETWEEN 0 AND 2);
        ALTER TABLE topic_edges DROP CONSTRAINT topic_edges_pkey, DROP CONSTRAINT edge_type,
            ADD PRIMARY KEY (from_code,to_code);
        ALTER TABLE topics DROP COLUMN merged_into, DROP COLUMN active, DROP COLUMN domain_id;
        DROP TABLE learning_domains, catalog_revision;
    """)
