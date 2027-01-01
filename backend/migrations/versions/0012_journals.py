"""Personal notes, offline activities, obstacle follow-up and evidence of work."""

from alembic import op

revision = "0012_journals"
down_revision = "0011_library"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE working_drafts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('journal','note','calendar','outcome')),
            draft_key text NOT NULL CHECK (length(draft_key) BETWEEN 1 AND 80),
            content jsonb NOT NULL CHECK (jsonb_typeof(content)='object'),
            base_version bigint CHECK (base_version >= 0),
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (user_id,kind,draft_key)
        );
        CREATE INDEX working_draft_list ON working_drafts(user_id,kind,saved_at DESC,id DESC);

        ALTER TABLE study_records
            ALTER COLUMN task_id DROP NOT NULL, ALTER COLUMN duration_sec DROP NOT NULL,
            ADD COLUMN source text NOT NULL DEFAULT 'session'
                CHECK (source IN ('session','manual','journal')),
            ADD COLUMN deleted_at timestamptz,
            ADD COLUMN origin_tag text,
            ADD CONSTRAINT record_owner_key UNIQUE (user_id,id),
            ADD CONSTRAINT record_owner FOREIGN KEY (user_id) REFERENCES users ON DELETE CASCADE,
            ADD CONSTRAINT record_source CHECK (
                (source='session' AND task_id IS NOT NULL AND duration_sec IS NOT NULL)
                OR (source<>'session' AND session_id IS NULL AND recommendation_id IS NULL
                    AND title IS NOT NULL AND origin_tag IS NOT NULL)
            );
        CREATE INDEX record_recent ON study_records(user_id,occurred_at DESC,id DESC)
            WHERE deleted_at IS NULL;
        CREATE TABLE record_goals (
            user_id bigint NOT NULL, record_id bigint NOT NULL, goal_id bigint NOT NULL,
            PRIMARY KEY (user_id,record_id,goal_id),
            FOREIGN KEY (user_id,record_id) REFERENCES study_records(user_id,id) ON DELETE CASCADE,
            FOREIGN KEY (user_id,goal_id) REFERENCES goals(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX record_by_goal ON record_goals(user_id,goal_id,record_id);
        CREATE TABLE record_topics (
            user_id bigint NOT NULL, record_id bigint NOT NULL, topic_code text REFERENCES topics,
            PRIMARY KEY (user_id,record_id,topic_code),
            FOREIGN KEY (user_id,record_id) REFERENCES study_records(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX record_by_topic ON record_topics(user_id,topic_code);

        -- Keep the goals as they were at settlement. A later pause or route edit
        -- must not change which goals benefited from an earlier activity.
        INSERT INTO record_goals
            SELECT r.user_id,r.id,l.goal_id FROM study_records r
            JOIN task_goals l ON (l.user_id,l.task_id)=(r.user_id,r.task_id);
        INSERT INTO record_topics
            SELECT r.user_id,r.id,t.topic_code FROM study_records r
            JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
            WHERE t.topic_code IS NOT NULL;
        CREATE FUNCTION capture_record_links() RETURNS trigger LANGUAGE plpgsql AS $links$
        BEGIN
            INSERT INTO record_goals
                SELECT NEW.user_id,NEW.id,l.goal_id FROM task_goals l
                JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
                WHERE l.user_id=NEW.user_id AND l.task_id=NEW.task_id
                  AND g.state='active' AND NOT l.skipped;
            INSERT INTO record_topics
                SELECT NEW.user_id,NEW.id,topic_code FROM tasks
                WHERE user_id=NEW.user_id AND id=NEW.task_id AND topic_code IS NOT NULL;
            RETURN NEW;
        END $links$;
        CREATE TRIGGER record_links AFTER INSERT ON study_records
            FOR EACH ROW WHEN (NEW.task_id IS NOT NULL) EXECUTE FUNCTION capture_record_links();

        CREATE TABLE journals (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('journal','note','summary')),
            title text CHECK (length(title) BETWEEN 1 AND 200),
            body text NOT NULL CHECK (length(body) BETWEEN 1 AND 20000),
            local_day date NOT NULL,
            source text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','generated')),
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            extraction_id uuid, extraction jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            deleted_at timestamptz,
            UNIQUE (user_id,id),
            CHECK ((extraction_id IS NULL)=(extraction IS NULL))
        );
        CREATE INDEX journal_list ON journals(user_id,local_day DESC,id DESC)
            WHERE deleted_at IS NULL;
        CREATE TABLE journal_records (
            user_id bigint NOT NULL, journal_id uuid NOT NULL, record_id bigint NOT NULL,
            PRIMARY KEY (user_id,journal_id,record_id),
            FOREIGN KEY (user_id,journal_id) REFERENCES journals(user_id,id) ON DELETE CASCADE,
            FOREIGN KEY (user_id,record_id) REFERENCES study_records(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX journal_by_record ON journal_records(user_id,record_id);
        CREATE TABLE journal_decisions (
            user_id bigint NOT NULL, journal_id uuid NOT NULL, source_version bigint NOT NULL,
            extraction_id uuid NOT NULL, item_id uuid NOT NULL,
            decision text NOT NULL CHECK (decision IN ('link','create','ignore')),
            decision_tag text NOT NULL, record_id bigint,
            PRIMARY KEY (user_id,journal_id,extraction_id,item_id),
            FOREIGN KEY (user_id,journal_id) REFERENCES journals(user_id,id) ON DELETE CASCADE,
            FOREIGN KEY (user_id,record_id) REFERENCES study_records(user_id,id)
                ON DELETE SET NULL (record_id)
        );
        CREATE TABLE outcomes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            goal_id bigint,
            kind text NOT NULL CHECK (kind IN ('exam','project','milestone')),
            title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
            description text CHECK (length(description) BETWEEN 1 AND 20000),
            url text CHECK (length(url) BETWEEN 1 AND 2048),
            origin text NOT NULL CHECK (origin IN ('self','reference')),
            topic_ids text[] NOT NULL DEFAULT '{}',
            local_day date NOT NULL, archived boolean NOT NULL DEFAULT false,
            version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            deleted_at timestamptz,
            CHECK (description IS NOT NULL OR url IS NOT NULL),
            CHECK (origin<>'reference' OR url IS NOT NULL),
            UNIQUE (user_id,id),
            FOREIGN KEY (user_id,goal_id) REFERENCES goals(user_id,id) ON DELETE SET NULL (goal_id)
        );
        CREATE INDEX outcome_list ON outcomes(user_id,local_day DESC,created_at DESC)
            WHERE deleted_at IS NULL;

        ALTER TABLE difficulties
            ALTER COLUMN task_id DROP NOT NULL, ALTER COLUMN session_id DROP NOT NULL,
            DROP CONSTRAINT difficulties_category_check,
            ADD COLUMN categories text[] NOT NULL DEFAULT '{}',
            ADD COLUMN topic_code text REFERENCES topics,
            ADD COLUMN item_code text REFERENCES resource_items,
            ADD COLUMN advice_rejected boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT difficulty_categories CHECK (
                category IN ('knowledge','practice','prerequisite','resource','time',
                             'environment','condition','motivation','other')
                AND categories <@ ARRAY['knowledge','practice','prerequisite','resource','time',
                                          'environment','condition','motivation','other']),
            ADD CONSTRAINT difficulty_source CHECK (
                (session_id IS NOT NULL AND task_id IS NOT NULL) OR record_id IS NOT NULL),
            ADD CONSTRAINT difficulty_record FOREIGN KEY (user_id,record_id)
                REFERENCES study_records(user_id,id) ON DELETE CASCADE;
        CREATE INDEX difficulty_by_record ON difficulties(user_id,record_id);
        CREATE TABLE difficulty_actions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL, difficulty_id uuid NOT NULL,
            action text, result text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK (action IS NOT NULL OR result IS NOT NULL),
            FOREIGN KEY (user_id,difficulty_id) REFERENCES difficulties(user_id,id) ON DELETE CASCADE
        );
        CREATE INDEX difficulty_history ON difficulty_actions(user_id,difficulty_id,id);
    """)


def downgrade() -> None:
    # Old code cannot represent independent records, drafts or multi-cause reports.
    # Abort the whole transaction before changing any table or resurrecting deleted facts.
    op.execute("""
        LOCK TABLE working_drafts,journals,journal_records,journal_decisions,outcomes,
            difficulties,difficulty_actions,study_records,record_goals,record_topics,
            tasks,task_goals IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM working_drafts) OR EXISTS (SELECT FROM journals)
               OR EXISTS (SELECT FROM outcomes) OR EXISTS (SELECT FROM difficulty_actions)
               OR EXISTS (SELECT FROM study_records WHERE source<>'session' OR deleted_at IS NOT NULL)
               OR EXISTS (SELECT FROM difficulties WHERE session_id IS NULL
                   OR category NOT IN ('knowledge','environment') OR cardinality(categories)>1
                   OR topic_code IS NOT NULL OR item_code IS NOT NULL OR advice_rejected)
               OR EXISTS (SELECT FROM study_records r JOIN tasks t
                    ON (t.user_id,t.id)=(r.user_id,r.task_id)
                    LEFT JOIN record_topics rt ON (rt.user_id,rt.record_id)=(r.user_id,r.id)
                    WHERE t.topic_code IS DISTINCT FROM rt.topic_code)
               OR EXISTS (
                   (SELECT user_id,record_id,goal_id FROM record_goals
                    EXCEPT SELECT r.user_id,r.id,l.goal_id FROM study_records r JOIN task_goals l
                        ON (l.user_id,l.task_id)=(r.user_id,r.task_id))
                   UNION ALL
                   (SELECT r.user_id,r.id,l.goal_id FROM study_records r JOIN task_goals l
                        ON (l.user_id,l.task_id)=(r.user_id,r.task_id)
                    EXCEPT SELECT user_id,record_id,goal_id FROM record_goals)
               )
            THEN
                RAISE EXCEPTION '0012 contains data not representable in 0011. Preserve it before downgrade.';
            END IF;
        END $guard$;
        DROP TABLE difficulty_actions;
        DROP INDEX difficulty_by_record;
        ALTER TABLE difficulties
            DROP CONSTRAINT difficulty_source, DROP CONSTRAINT difficulty_record,
            DROP CONSTRAINT difficulty_categories, DROP COLUMN categories,
            DROP COLUMN topic_code, DROP COLUMN item_code, DROP COLUMN advice_rejected,
            ALTER COLUMN task_id SET NOT NULL, ALTER COLUMN session_id SET NOT NULL,
            ADD CONSTRAINT difficulties_category_check CHECK (category IN ('knowledge','environment'));
        DROP TRIGGER record_links ON study_records;
        DROP FUNCTION capture_record_links();
        DROP TABLE journal_decisions, journal_records, journals, outcomes,
                   record_topics, record_goals, working_drafts;
        DROP INDEX record_recent;
        ALTER TABLE study_records
            DROP CONSTRAINT record_source, DROP CONSTRAINT record_owner_key,
            DROP CONSTRAINT record_owner, DROP COLUMN source, DROP COLUMN deleted_at,
            DROP COLUMN origin_tag, ALTER COLUMN task_id SET NOT NULL,
            ALTER COLUMN duration_sec SET NOT NULL;
    """)
