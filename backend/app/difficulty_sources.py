"""A report may precede settlement of its original study session."""

from uuid import UUID

from sqlalchemy import Connection, text

# A NULL session is not a link between two independent activities. A live
# session with no final record is a valid source in its own right.
_LINK = """
    r_source.user_id=d.user_id
    AND (r_source.id=d.record_id OR r_source.session_id=d.session_id)
"""
VISIBLE_SOURCE = f"""NOT EXISTS (
    SELECT FROM study_records r_source WHERE {_LINK} AND r_source.deleted_at IS NOT NULL
)"""


def invalidate_reviews(db: Connection, uid: int, record: UUID) -> None:
    # The owner is locked by the deletion transaction. Do not lock a running
    # job here: its worker still has to settle the original call. Advancing the
    # source version also fences a reply arriving after an immediate restore.
    # Only invalidate a current, undecided review. An already accepted personal
    # action is not a pending model suggestion. A second pass is a no-op.
    db.execute(
        text(f"""
        UPDATE difficulties d
           SET source_version=d.source_version+1,version=d.version+1,
               suggestion=NULL,updated_at=clock_timestamp()
          FROM study_records r_source
         WHERE d.user_id=:uid AND d.state='open' AND d.category='knowledge'
           AND r_source.public_id=:record AND r_source.deleted_at IS NOT NULL AND {_LINK}
           AND EXISTS (
               SELECT FROM review_jobs j WHERE j.user_id=d.user_id AND j.source_id=d.id
                 AND j.source_version=d.source_version AND j.decision IS NULL
           )
    """),
        {"uid": uid, "record": record},
    )
