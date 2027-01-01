"""Invitation-only learner accounts, private preferences and the closure clock."""

from alembic import op

revision = "0008_accounts"
down_revision = "0007_reviews"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE invite_codes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            issuer_id bigint REFERENCES users ON DELETE SET NULL,
            code_hash text NOT NULL UNIQUE CHECK(length(code_hash)=64),
            max_uses integer NOT NULL CHECK(max_uses>0),
            used_count integer NOT NULL DEFAULT 0 CHECK(used_count BETWEEN 0 AND max_uses),
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX invitations_by_issuer ON invite_codes(issuer_id,expires_at);
        ALTER TABLE users
            ADD COLUMN invited_by_code uuid REFERENCES invite_codes,
            ADD COLUMN version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            ADD COLUMN closing_at timestamptz CHECK(closing_at IS NULL OR status='closing'),
            ADD COLUMN allow_group_stats boolean NOT NULL DEFAULT false,
            ADD COLUMN group_rev bigint NOT NULL DEFAULT 1 CHECK(group_rev>0);
        CREATE INDEX users_pending_closure ON users(closing_at) WHERE status='closing';
        CREATE TABLE registration_requests (
            request_id uuid PRIMARY KEY,
            user_id bigint NOT NULL UNIQUE REFERENCES users ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE TABLE account_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_id bigint REFERENCES users ON DELETE SET NULL,
            target_id bigint REFERENCES users ON DELETE SET NULL,
            invitation_id uuid REFERENCES invite_codes ON DELETE SET NULL,
            action text NOT NULL,
            trace_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX account_events_target ON account_events(target_id,created_at);
        CREATE TABLE learner_profiles (
            user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            manual jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(manual)='object'),
            disabled_inferences text[] NOT NULL DEFAULT '{}',
            version bigint NOT NULL DEFAULT 1 CHECK(version>0)
        );
        CREATE TABLE profile_suggestions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            preference_key text NOT NULL CHECK(preference_key IN
                ('preferred_language','media_types','free_only','session_min')),
            source text NOT NULL CHECK(source IN ('model','statistics')),
            proposed_value jsonb NOT NULL,
            basis jsonb NOT NULL CHECK(jsonb_typeof(basis)='object'),
            scope text NOT NULL CHECK(length(scope) BETWEEN 1 AND 120),
            state text NOT NULL DEFAULT 'pending'
                CHECK(state IN ('pending','accepted','edited','rejected','superseded')),
            version bigint NOT NULL DEFAULT 1 CHECK(version>0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            decided_at timestamptz
        );
        CREATE INDEX profile_history ON profile_suggestions(user_id,state,created_at);
        CREATE UNIQUE INDEX profile_confirmed ON profile_suggestions(user_id,preference_key)
            WHERE state IN ('accepted','edited');
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE users,invite_codes,learner_profiles,profile_suggestions,account_events
            IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM users WHERE status='closing') THEN
                RAISE EXCEPTION 'Resolve pending account closures before downgrading';
            END IF;
            IF EXISTS (SELECT FROM learner_profiles) OR EXISTS (SELECT FROM profile_suggestions)
                OR EXISTS (SELECT FROM users WHERE allow_group_stats)
                OR EXISTS (SELECT FROM invite_codes) OR EXISTS (SELECT FROM account_events)
            THEN
                RAISE EXCEPTION 'Account decisions or private profiles cannot be represented by 0007';
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='skillpath_app') THEN
                REVOKE INSERT (username,password_hash), UPDATE (password_hash,status,session_epoch)
                    ON users FROM skillpath_app;
                REVOKE INSERT (user_id) ON planning_state FROM skillpath_app;
            END IF;
        END $guard$;
        DROP TABLE profile_suggestions, learner_profiles, account_events, registration_requests;
        ALTER TABLE users DROP COLUMN invited_by_code, DROP COLUMN closing_at,
            DROP COLUMN allow_group_stats, DROP COLUMN group_rev, DROP COLUMN version;
        DROP TABLE invite_codes;
    """)
