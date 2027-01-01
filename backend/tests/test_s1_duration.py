"""NEW-14 / X-06. Isolated sessions and an offline service adapter only."""

import pytest
import test_services as suite
import test_services_profile as review
import test_study as study
from sqlalchemy import text
from test_accounts import add_task
from test_services_profile import PROFILE, SUGGESTIONS, SUMMARY, preview_request
from test_study import data, error, headers, post

from app.s1 import configure

offline = suite.offline
ready = suite.ready
monthly = study.monthly
at = study.at


@pytest.mark.parametrize("result", ["completed", "partial", "unfinished", None])
def test_s1_duration_depends_on_timing_not_result(client, admin, temporary_learner, ready, result):
    uid = temporary_learner.id
    with admin.begin() as db:
        task = add_task(db, uid)
        for seconds in (600, 1800, 2100):
            db.execute(
                text("""
                    INSERT INTO study_records(user_id,task_id,occurred_at,local_day,
                                              duration_sec,duration_mode,origin_key,result)
                    VALUES(:uid,:task,now(),current_date,:seconds,'measured',:origin,:result)
                """),
                dict(uid=uid, task=task, seconds=seconds, origin=f"timer-{seconds}", result=result),
            )

    def stats():
        return data(client.get(PROFILE))["statistics"]

    if result is not None:
        assert stats()["sample_count"] == (3 if result == "completed" else 0)
    with admin.begin() as db:
        configure(db, uid, write=True)
    current = stats()
    assert (current["record_count"], current["total_sec"]) == (3, 4500)
    assert (current["sample_count"], current["median_sec"]) == (3, 1800)
    item = data(client.post(SUGGESTIONS, headers=headers()), 201)
    assert item["basis"]["count"] == 3 and item["proposed_value"] == 30
    assert "已完成" not in item["basis"]["description"]
    assert not data(client.get(PROFILE))["effective"]
    # Local statistics do not grant consent or start an external review.
    suite.allow(client)
    error(client.get(review.PREVIEW), 403, "CONSENT_REQUIRED")
    suite.allow(client, "profile_review")
    assert data(preview_request(client)) == SUMMARY
    with admin.begin() as db:
        configure(db, uid, write=False)
    assert stats() == current
    assert data(preview_request(client)) == SUMMARY
    assert not ready()
    data(
        post(
            client,
            f"{SUGGESTIONS}/{item['id']}/decisions",
            {"decision": "accept", "version": item["version"]},
        )
    )
    assert data(client.get(PROFILE))["effective"] == {"session_min": 30}


def test_s1_record_only_timer_and_exclusions(client, admin, temporary_learner, ready, monthly, at):
    uid = temporary_learner.id
    with admin.begin() as db:
        configure(db, uid, write=True)
    suite.allow(client, "profile_review")
    # One genuine timer and one corrected session. Neither needs a result.
    for start, end, mode in [
        ("09:00", "09:10", {"duration_mode": "measured"}),
        ("10:00", "10:29", {"duration_mode": "corrected", "duration_sec": 1800}),
    ]:
        at("2020-12-31 " + start)
        session = study.start(client, monthly["py.files"])
        at("2020-12-31 " + end)
        saved = data(
            post(
                client,
                f"/api/v2/study-sessions/{session['id']}/finish",
                {"intent": "record_only", "version": session["version"], **mode},
            ),
            201,
        )
        assert saved["result"] is None
    # Also insert a zero, an estimate, a removed session and a duration over a day.
    review.samples(admin, uid, (86401,))
    for key, seconds in [("unmeasured", None), ("manual", 600)]:
        data(
            post(
                client,
                "/api/v2/activities",
                {
                    "intent": "record_only",
                    "origin_key": key,
                    "local_day": "2020-12-31",
                    "duration_sec": seconds,
                },
            ),
            201,
        )
    stats = data(client.get(PROFILE))["statistics"]
    assert (stats["record_count"], stats["unknown_count"]) == (7, 1)
    assert (stats["sample_count"], stats["median_sec"]) == (2, 600)
    assert stats["first_day"] == stats["last_day"] == "2020-12-31"
    error(preview_request(client), 409, "INSUFFICIENT_SAMPLES")
    review.save(client, disabled_inferences=["session_min"])
    error(preview_request(client), 409, "STATE_CONFLICT")
    error(client.post(SUGGESTIONS, headers=headers()), 409, "STATE_CONFLICT")
    assert not ready()
