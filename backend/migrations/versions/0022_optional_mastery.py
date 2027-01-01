"""Keep historical knowledge judgments read-only for S1, without losing task review."""

from alembic import op

revision = "0022_optional_mastery"
down_revision = "0021_record_only"


def _install_review_functions(*, pilot: bool) -> None:
    # These functions are also invoked by maintenance/restore transactions with no
    # HTTP context. Membership, including read-only rollback, lives in the database.
    legacy = (
        "NOT EXISTS (SELECT FROM public.s1_rollout WHERE user_id=NEW.user_id)" if pilot else "true"
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION check_skill_feedback() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public,pg_temp AS $check$
        DECLARE
            feedback text;
        BEGIN
            IF {legacy} THEN
                SELECT feeling INTO feedback FROM study_records
                 WHERE user_id=NEW.user_id AND id=NEW.record_id AND deleted_at IS NULL;
                IF feedback IS NOT NULL THEN
                    UPDATE knowledge_status SET needs_review=true,version=version+1,updated_at=now()
                     WHERE user_id=NEW.user_id AND topic_code=NEW.topic_code AND NOT needs_review
                       AND ((feedback='有些困难' AND level IN ('understood','applied'))
                         OR (feedback IN ('很顺利','基本理解') AND level='struggling'));
                END IF;
            END IF;
            RETURN NEW;
        END $check$;

        CREATE OR REPLACE FUNCTION privacy_review_record() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public,pg_temp AS $review$
        BEGIN
            IF {legacy} THEN
                UPDATE knowledge_status k SET needs_review=true,version=version+1,updated_at=now()
                 WHERE k.user_id=NEW.user_id AND NOT k.needs_review AND EXISTS (
                    SELECT FROM knowledge_evidence e
                     WHERE e.user_id=k.user_id AND e.topic_code=k.topic_code
                       AND NEW.public_id=ANY(e.evidence_refs)
                       AND NOT EXISTS (
                           SELECT FROM study_records r WHERE r.user_id=e.user_id
                             AND r.public_id=ANY(e.evidence_refs) AND r.deleted_at IS NULL));
            END IF;
            -- Keep 0018's independent task protection, including legacy D04
            -- main-session records with no physical study_sessions row.
            IF NEW.source='session' AND NEW.result='completed' AND NEW.recommendation_id IS NULL THEN
                UPDATE tasks SET needs_review=true
                 WHERE user_id=NEW.user_id AND id=NEW.task_id AND state='completed'
                   AND NOT EXISTS (
                       SELECT FROM study_records r WHERE r.user_id=NEW.user_id
                         AND r.task_id=NEW.task_id AND r.source='session' AND r.result='completed'
                         AND r.recommendation_id IS NULL AND r.deleted_at IS NULL);
            END IF;
            RETURN NULL;
        END $review$;
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE s1_topic_marks (
            user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
            topic_code text NOT NULL REFERENCES topics,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (user_id,topic_code)
        );
    """)
    _install_review_functions(pilot=True)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE s1_rollout,s1_topic_marks IN ACCESS EXCLUSIVE MODE;
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM s1_topic_marks) OR EXISTS (SELECT FROM s1_rollout) THEN
                RAISE EXCEPTION 'Keep the S1 compatible reader for enrolled accounts and personal marks.';
            END IF;
        END $guard$;
    """)
    _install_review_functions(pilot=False)
    op.execute("DROP TABLE s1_topic_marks")
