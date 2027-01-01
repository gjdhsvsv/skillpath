"""Retire a cancelled request's public receipt when the authorization changes."""

from alembic import op

revision = "0020_retry_receipts"
down_revision = "0019_plan_trace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Reuse the deduplication row, without granting the app UPDATE(id) on
    # completed jobs or billing entries. Same-authority retries keep their ID.
    # Use flat predicates so pg_dump/restore preserves pg_get_triggerdef verbatim.
    op.execute("""
        CREATE FUNCTION renew_retry_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.id := gen_random_uuid();
            RETURN NEW;
        END;
        $$;
        REVOKE EXECUTE ON FUNCTION renew_retry_receipt() FROM PUBLIC;
        CREATE TRIGGER renew_goal_receipt BEFORE UPDATE ON ai_calls
        FOR EACH ROW WHEN (
            OLD.purpose='goal_parse' AND OLD.state='cancelled' AND NEW.state='reserved'
            AND (OLD.auth_rev IS DISTINCT FROM NEW.auth_rev
              OR OLD.service_epoch IS DISTINCT FROM NEW.service_epoch
              OR OLD.base_url IS DISTINCT FROM NEW.base_url
              OR OLD.model IS DISTINCT FROM NEW.model)
        ) EXECUTE FUNCTION renew_retry_receipt();
        CREATE TRIGGER renew_draft_receipt BEFORE UPDATE ON service_drafts
        FOR EACH ROW WHEN (
            OLD.status IN ('failed','stale','cancelled') AND NEW.status='queued'
            AND (OLD.auth_rev IS DISTINCT FROM NEW.auth_rev
              OR OLD.service_epoch IS DISTINCT FROM NEW.service_epoch
              OR OLD.target IS DISTINCT FROM NEW.target
              OR OLD.context_tag IS DISTINCT FROM NEW.context_tag)
        ) EXECUTE FUNCTION renew_retry_receipt();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER renew_draft_receipt ON service_drafts;
        DROP TRIGGER renew_goal_receipt ON ai_calls;
        DROP FUNCTION renew_retry_receipt();
    """)
