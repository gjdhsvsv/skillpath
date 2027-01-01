"""Per-purpose gates, short-lived private analysis drafts and a priced call ledger."""

from alembic import op

revision = "0013_services"
down_revision = "0012_journals"


def upgrade() -> None:
    op.execute("""
        -- The deployment opt-ins still default to off. These additional gates can only restrict them.
        CREATE TABLE service_settings (
            singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            enabled boolean NOT NULL DEFAULT true,
            monthly_tokens integer NOT NULL DEFAULT 20000000 CHECK(monthly_tokens BETWEEN 0 AND 20000000),
            input_price numeric(12,6) CHECK(input_price >= 0),
            output_price numeric(12,6) CHECK(output_price >= 0),
            price_target text,
            rotation_pending boolean NOT NULL DEFAULT false,
            rotation_mark text,
            CHECK ((input_price IS NULL) = (output_price IS NULL)),
            CHECK (NOT rotation_pending OR NOT enabled)
        );
        INSERT INTO service_settings DEFAULT VALUES;
        CREATE TABLE service_purposes (
            purpose text PRIMARY KEY,
            enabled boolean NOT NULL DEFAULT true,
            epoch bigint NOT NULL DEFAULT 1 CHECK(epoch>0),
            template_version text NOT NULL
        );
        INSERT INTO service_purposes(purpose,template_version) VALUES
            ('goal_parse','goal-2'),('difficulty_review','difficulty-1'),
            ('journal_extract','journal-1'),('resource_mapping','mapping-1'),
            ('resource_recommendation','recommendation-1');
        CREATE TABLE service_permissions (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            purpose text NOT NULL REFERENCES service_purposes,
            target text,
            revision bigint NOT NULL CHECK(revision>0),
            PRIMARY KEY (user_id,purpose),
            CHECK (purpose IN ('journal_extract','resource_mapping','resource_recommendation'))
        );
        ALTER TABLE review_jobs ADD COLUMN service_epoch bigint NOT NULL DEFAULT 1;
        ALTER TABLE ai_calls ADD COLUMN input_price numeric(12,6) CHECK(input_price>=0),
            ADD COLUMN output_price numeric(12,6) CHECK(output_price>=0),
            ADD COLUMN reconciled_at timestamptz,
            ADD COLUMN service_epoch bigint NOT NULL DEFAULT 1;
        CREATE INDEX ai_calls_month ON ai_calls(created_at);
        CREATE INDEX ai_calls_personal ON ai_calls(user_id,created_at DESC,id DESC);
        CREATE TABLE service_drafts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            purpose text NOT NULL REFERENCES service_purposes,
            source_tag text NOT NULL,
            source_text text CHECK(length(source_text) BETWEEN 1 AND 3000),
            item_codes text[] NOT NULL DEFAULT '{}',
            context_tag text NOT NULL,
            public_review boolean NOT NULL DEFAULT false,
            target text NOT NULL,
            auth_rev bigint NOT NULL,
            service_epoch bigint NOT NULL DEFAULT 1 CHECK(service_epoch>0),
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            status text NOT NULL DEFAULT 'queued'
              CHECK(status IN ('queued','running','succeeded','needs_review','cancelled','stale','failed')),
            error_code text,
            candidate jsonb,
            decision text CHECK(decision IN ('accept','reject')),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL DEFAULT clock_timestamp()+interval '24 hours',
            started_at timestamptz,
            finished_at timestamptz,
            UNIQUE(user_id,purpose,source_tag),
            CHECK (purpose IN ('journal_extract','resource_mapping','resource_recommendation')),
            CHECK (NOT public_review OR purpose='resource_mapping'),
            CHECK (source_text IS NULL OR status IN ('queued','running')),
            CHECK (candidate IS NULL OR status='succeeded')
        );
        CREATE INDEX service_waiting ON service_drafts(created_at,id)
            WHERE status IN ('queued','running');
        CREATE INDEX service_expiry ON service_drafts(expires_at)
            WHERE source_text IS NOT NULL OR candidate IS NOT NULL;
        CREATE TABLE service_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_id bigint REFERENCES users ON DELETE SET NULL,
            action text NOT NULL CHECK(action IN
                ('settings','activation','rotation_start','rotation_finish','settlement','mapping_review')),
            detail jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
    """)


def downgrade() -> None:
    op.execute("""
        -- Do not silently remove a live worker's fences or release an unresolved reservation.
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM ai_calls WHERE state IN ('reserved','running','uncertain')
                        OR input_price IS NOT NULL OR reconciled_at IS NOT NULL)
                OR EXISTS (SELECT FROM service_drafts)
                OR EXISTS (SELECT FROM service_events)
                OR EXISTS (SELECT FROM service_permissions WHERE target IS NOT NULL)
                OR EXISTS (SELECT FROM review_jobs WHERE status IN ('queued','running'))
                OR EXISTS (SELECT FROM service_settings WHERE rotation_pending OR version<>1)
            THEN
                RAISE EXCEPTION 'Preserve AI service data and resolve pending work before downgrading';
            END IF;
        END $guard$;
        -- Leave pre-existing grants, usage and personal drafts intact.
        DROP TABLE service_events, service_drafts, service_permissions, service_purposes, service_settings;
        DROP INDEX ai_calls_month, ai_calls_personal;
        ALTER TABLE review_jobs DROP COLUMN service_epoch;
        -- Retain historical calls and token totals in the previous schema.
        ALTER TABLE ai_calls DROP COLUMN input_price, DROP COLUMN output_price,
            DROP COLUMN reconciled_at, DROP COLUMN service_epoch;
    """)
