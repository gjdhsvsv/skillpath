"""Contradictory feedback raises a question without granting or revoking a skill."""

from alembic import op

revision = "0015_evidence"
down_revision = "0014_privacy"


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION check_skill_feedback() RETURNS trigger LANGUAGE plpgsql AS $check$
        DECLARE
            feedback text;
        BEGIN
          SELECT feeling INTO feedback FROM study_records
           WHERE user_id=NEW.user_id AND id=NEW.record_id AND deleted_at IS NULL;
          IF feedback IS NOT NULL THEN
            UPDATE knowledge_status SET needs_review=true,version=version+1,updated_at=now()
             WHERE user_id=NEW.user_id AND topic_code=NEW.topic_code AND NOT needs_review
             AND ((feedback='有些困难' AND level IN ('understood','applied'))
                   OR (feedback IN ('很顺利','基本理解') AND level='struggling'));
          END IF;
          RETURN NEW;
        END $check$;
        CREATE TRIGGER check_skill_feedback AFTER INSERT ON record_topics
            FOR EACH ROW EXECUTE FUNCTION check_skill_feedback();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER check_skill_feedback ON record_topics;
        DROP FUNCTION check_skill_feedback();
    """)
