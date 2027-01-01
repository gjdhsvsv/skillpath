"""Allow one additional opt-in use of the existing private draft queue."""

from alembic import op

revision = "0017_profile_review"
down_revision = "0016_privacy_fixes"


def _purposes(*, include_profile: bool) -> None:
    allowed = "'journal_extract','resource_mapping','resource_recommendation'"
    if include_profile:
        allowed += ",'profile_review'"
    for table in ("service_permissions", "service_drafts"):
        op.execute(f"""
            ALTER TABLE {table} DROP CONSTRAINT {table}_purpose_check,
                ADD CONSTRAINT {table}_purpose_check CHECK (purpose IN ({allowed}))
        """)


def upgrade() -> None:
    _purposes(include_profile=True)
    op.execute("""
        INSERT INTO service_purposes(purpose,template_version)
        VALUES ('profile_review','profile-1')
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE service_purposes,service_permissions,service_drafts,ai_calls IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM service_drafts WHERE purpose='profile_review')
               OR EXISTS (SELECT FROM ai_calls WHERE purpose='profile_review')
               OR EXISTS (SELECT FROM service_permissions WHERE purpose='profile_review' AND target IS NOT NULL)
               OR EXISTS (SELECT FROM service_purposes WHERE purpose='profile_review'
                           AND (NOT enabled OR epoch<>1 OR template_version<>'profile-1'))
            THEN
                RAISE EXCEPTION 'Profile review has active settings, permissions or history';
            END IF;
        END $guard$;
        DELETE FROM service_permissions WHERE purpose='profile_review' AND target IS NULL;
        DELETE FROM service_purposes WHERE purpose='profile_review';
    """)
    _purposes(include_profile=False)
