"""F49 uses the application role, temporary learners and a synthetic in-process adapter."""

from uuid import uuid4

import conftest
import pytest
import test_services as suite
from sqlalchemy import text
from test_study import API, data, error, headers, login

from app.profile import DurationAdvice, discard_profile_reviews, effective_preferences
from app.service_candidates import Reply

offline = suite.offline
ready = suite.ready
other = conftest.client
other_learner = conftest.temporary_learner
PROFILE = API + "/me/profile"
SUGGESTIONS = API + "/me/profile-suggestions"
PREVIEW = API + "/service-profile-preview"
REQUEST = {"purpose": "profile_review", "confirmed": True}
SUMMARY = {"sample_count": 3, "median_sec": 1800, "lower_min": 10, "upper_min": 35}
ADVICE = DurationAdvice(session_min=30, basis="median")


def samples(admin, uid, durations=(600, 1800, 2100)):
    with admin.begin() as db:
        task = db.scalar(
            text("""
            INSERT INTO tasks(user_id,title,estimated_min,state)
            VALUES(:uid,'仅供本机的练习标题',30,'pending') RETURNING id
        """),
            {"uid": uid},
        )
        for index, seconds in enumerate([*durations, 45, 90, 0]):
            db.execute(
                text("""
                INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,
                    duration_mode,note,origin_key,deleted_at)
                VALUES(:uid,:task,now(),current_date,:seconds,:mode,'不发送的个人笔记',:origin,
                       CASE WHEN :deleted THEN now() END)
            """),
                {
                    "uid": uid,
                    "task": task,
                    "seconds": seconds,
                    "origin": uuid4().hex,
                    "mode": "estimated" if index == len(durations) else "measured",
                    "deleted": index == len(durations) + 1,
                },
            )


def save(client, **manual):
    old = client.get(PROFILE)
    tag = {"If-Match": old.headers["etag"]} if "etag" in old.headers else {"If-None-Match": "*"}
    return data(
        client.put(PROFILE, json=manual, headers=tag), 200 if "etag" in old.headers else 201
    )


def preview_request(client):
    return client.get(PREVIEW, headers={"If-Match": suite.consent_etag(client)})


def submit(client, *, status=202):
    preview = preview_request(client)
    assert data(preview) == SUMMARY
    return data(
        client.post(suite.JOBS, json=REQUEST, headers=headers(etag=preview.headers["etag"])), status
    )


def adapter(draft, before_post):
    assert draft.purpose == "profile_review" and draft.content == ""
    assert draft.payload() == SUMMARY
    before_post()
    return Reply(ADVICE, 92, 12)


def decide(client, jid, decision="accept"):
    url = f"{suite.JOBS}/{jid}"
    job = client.get(url)
    return client.post(
        url + "/decisions",
        headers=headers(etag=job.headers["etag"]),
        json={"version": data(job)["version"], "decision": decision},
    )


@pytest.fixture
def granted(client, admin, temporary_learner, ready):
    samples(admin, temporary_learner.id)
    suite.allow(client, "profile_review")
    return temporary_learner.id


def test_profile_preview_and_submission_require_distinct_current_tags(
    client, granted, other, temporary_learner, ready
):
    old_consent = suite.consent_etag(client)
    old_preview = preview_request(client).headers["etag"]
    target = suite.reauthorize_elsewhere(client, other, temporary_learner, ["profile_review"])
    error(client.get(PREVIEW), 428, "PRECONDITION_REQUIRED")
    error(client.get(PREVIEW, headers={"If-Match": old_consent}), 412, "VERSION_MISMATCH")
    error(client.post(suite.JOBS, json=REQUEST, headers=headers()), 428, "PRECONDITION_REQUIRED")
    for wrong in (old_preview, suite.consent_etag(client)):
        error(
            client.post(suite.JOBS, json=REQUEST, headers=headers(etag=wrong)),
            412,
            "VERSION_MISMATCH",
        )
    assert not data(client.get(suite.HISTORY))["items"] and not ready(config=target)
    preview = preview_request(client)
    assert data(preview) == SUMMARY and preview.headers["etag"] != old_preview
    command = headers(etag=preview.headers["etag"])
    job = data(client.post(suite.JOBS, json=REQUEST, headers=command), 202)
    assert data(client.post(suite.JOBS, json=REQUEST, headers=command), 202) == job
    assert ready(adapter, config=target) and not ready(config=target)
    assert data(client.get(suite.HISTORY))["usage"]["calls"] == 1


def test_profile_requires_distinct_consent_and_three_own_samples(
    client, ready, admin, temporary_learner, other_learner
):
    samples(admin, temporary_learner.id, (600, 1800))
    samples(admin, other_learner.id)
    suite.allow(client)
    error(client.get(PREVIEW), 403, "CONSENT_REQUIRED")
    error(client.post(suite.JOBS, headers=headers(), json=REQUEST), 403, "CONSENT_REQUIRED")
    consent = suite.allow(client, "profile_review")
    item = next(p for p in consent["extensions"] if p["purpose"] == "profile_review")
    assert item["allowed"] and item["category"] == "profile_statistics"
    error(preview_request(client), 409, "INSUFFICIENT_SAMPLES")
    error(client.post(suite.JOBS, headers=headers(), json=REQUEST), 409, "INSUFFICIENT_SAMPLES")
    save(client, disabled_inferences=["session_min"])
    error(preview_request(client), 409, "STATE_CONFLICT")
    assert not ready()


def test_profile_preview_is_server_owned_scoped_and_versioned(
    client, granted, admin, other, other_learner, ready
):
    save(client, major="不发送的专业", foundation="不发送的基础", session_min=17)
    preview = preview_request(client)
    assert data(preview) == SUMMARY
    previous = preview.headers["etag"]
    for fields in (
        {"confirmed": 1},
        {"confirmed": False},
        {"text": "自报时长"},
        {"public_review": False},
        {"item_codes": []},
        {"statistics": SUMMARY},
        {"sample_count": 20},
        {"user_id": other_learner.id},
    ):
        assert (
            client.post(
                suite.JOBS, json=REQUEST | fields, headers=headers(etag=previous)
            ).status_code
            == 422
        )
    error(client.post(suite.JOBS, json=REQUEST, headers=headers()), 428, "PRECONDITION_REQUIRED")
    save(client, session_min=11)
    error(
        client.post(suite.JOBS, json=REQUEST, headers=headers(etag=previous)),
        412,
        "VERSION_MISMATCH",
    )
    preview = preview_request(client)
    tag = preview.headers["etag"]
    login(other, other_learner)
    samples(admin, other_learner.id)
    suite.allow(other, "profile_review")
    assert data(preview_request(other)) == SUMMARY
    error(other.post(suite.JOBS, json=REQUEST, headers=headers(etag=tag)), 412, "VERSION_MISMATCH")
    key = headers(etag=tag)
    job = data(client.post(suite.JOBS, json=REQUEST, headers=key), 202)
    assert data(client.post(suite.JOBS, json=REQUEST, headers=key), 202) == job
    assert submit(client)["id"] == job["id"]
    assert other.get(f"{suite.JOBS}/{job['id']}").status_code == 404
    with admin.connect() as db:
        assert db.scalar(
            text("""
            SELECT source_text IS NULL AND candidate IS NULL AND cardinality(item_codes)=0
              FROM service_drafts WHERE user_id=:uid AND id=:jid
        """),
            {"uid": granted, "jid": job["id"]},
        )
    assert ready(adapter) and not ready()
    assert submit(client, status=200)["id"] == job["id"]
    assert data(client.get(suite.HISTORY))["usage"]["calls"] == 1
    assert data(client.get(SUGGESTIONS)) == []


@pytest.mark.parametrize("last_decision", ["delete", "reject", "disable"])
def test_profile_confirmation_applies_once_and_cannot_restore_removed_preferences(
    client, granted, ready, admin, last_decision
):
    save(client, session_min=17, long_term_goal="只保存在档案")
    jid = submit(client)["id"]
    assert ready(adapter)
    url = f"{suite.JOBS}/{jid}"
    job = client.get(url)
    candidate = data(job)
    assert candidate["result"] == {**ADVICE.model_dump(), "statistics": SUMMARY}
    assert data(client.get(SUGGESTIONS)) == []
    tag = headers(etag=job.headers["etag"])
    body = {"decision": "accept", "version": candidate["version"]}
    path = url + "/decisions"
    error(client.post(path, json=body, headers=headers(etag='"old"')), 412, "VERSION_MISMATCH")
    accepted = data(client.post(path, json=body, headers=tag))
    assert accepted["decision"] == "accept" and accepted["result"] is None
    assert data(client.post(path, json=body, headers=tag)) == accepted
    (item,) = data(client.get(SUGGESTIONS))
    assert item["source"] == "model" and item["state"] == "accepted"
    assert item["proposed_value"] == 30 and item["basis"]["count"] == 3
    assert item["basis"]["median_sec"] == 1800
    assert data(client.get(PROFILE))["effective"]["session_min"] == 17
    with admin.connect() as db:
        assert effective_preferences(db, granted)["session_min"] == 17
    cleared = save(client)
    assert (
        cleared["effective"] == {"session_min": 30} and cleared["sources"]["session_min"] == "model"
    )
    edit = f"{SUGGESTIONS}/{item['id']}/decisions"
    data(
        client.post(
            edit,
            headers=headers(),
            json={"decision": "edit", "value": 22, "version": item["version"]},
        )
    )
    edited = data(client.get(PROFILE))
    assert (
        edited["effective"] == {"session_min": 22} and edited["sources"]["session_min"] == "edited"
    )
    if last_decision == "disable":
        save(client, disabled_inferences=["session_min"])
        error(preview_request(client), 409, "STATE_CONFLICT")
        save(client)
    else:
        data(
            client.post(
                edit,
                headers=headers(),
                json={"decision": last_decision, "version": item["version"] + 1},
            )
        )
    assert data(client.post(path, json=body, headers=tag)) == accepted
    assert submit(client, status=200) == accepted and not ready()
    assert "session_min" not in data(client.get(PROFILE))["effective"]
    assert data(client.get(SUGGESTIONS, params={"state": "accepted"})) == []
    if last_decision == "delete":
        assert data(client.get(SUGGESTIONS)) == []
    with admin.connect() as db:
        assert db.scalar(
            text(
                "SELECT candidate IS NULL AND source_text IS NULL FROM service_drafts WHERE id=:jid"
            ),
            {"jid": jid},
        )


def test_profile_reject_never_proposes_or_resends(client, granted, ready):
    jid = submit(client)["id"]
    assert ready(adapter)
    discarded = data(decide(client, jid, "reject"))
    assert discarded["decision"] == "reject" and discarded["result"] is None
    assert submit(client, status=200) == discarded and not ready()
    assert data(client.get(SUGGESTIONS)) == [] and not data(client.get(PROFILE))["effective"]


def test_replayed_deletion_before_adoption_clears_old_candidate(client, granted, ready):
    jid = submit(client)["id"]
    assert ready(adapter)
    assert suite.result(client, jid)["result"]
    with client.app.state.engine.begin() as db:
        discard_profile_reviews(db, granted)
        discard_profile_reviews(db, granted)
        assert db.scalar(
            text("SELECT candidate IS NULL AND status='stale' FROM service_drafts WHERE id=:jid"),
            {"jid": jid},
        )
    assert suite.result(client, jid)["result"] is None
    error(decide(client, jid), 409, "SOURCE_CHANGED")
    assert data(client.get(SUGGESTIONS)) == [] and not ready()


@pytest.mark.parametrize("phase", ["connect", "sent", "decision"])
@pytest.mark.parametrize("change", ["samples", "consent", "disabled", "profile"])
def test_profile_changes_fence_send_delivery_and_adoption(
    client, granted, ready, admin, phase, change
):
    jid = submit(client)["id"]
    sent = []

    def invalidate():
        if change == "samples":
            with admin.begin() as db:
                db.execute(
                    text("""
                    UPDATE study_records SET version=version+1,duration_sec=duration_sec+60
                     WHERE user_id=:uid AND duration_sec=1800
                """),
                    {"uid": granted},
                )
        elif change == "consent":
            suite.allow(client, "profile_review", allowed=False)
            suite.allow(client, "profile_review")
        elif change == "disabled":
            save(client, disabled_inferences=["session_min"])
            save(client)
        else:
            save(client, session_min=22)

    def stalled(draft, before_post):
        if phase == "connect":
            invalidate()
        before_post()
        sent.append(1)
        if phase == "sent":
            invalidate()
        return Reply(ADVICE, 92, 12)

    assert ready(stalled) and not ready()
    if phase == "decision":
        assert suite.result(client, jid)["result"]
        invalidate()
    assert suite.result(client, jid)["result"] is None
    assert decide(client, jid).status_code in (403, 409)
    assert data(client.get(SUGGESTIONS)) == []
    assert len(sent) == int(phase != "connect")
    assert data(client.get(suite.HISTORY))["usage"]["accounted_tokens"] == len(sent) * 104


def test_profile_corrupt_candidate_is_never_shown_or_applied(client, granted, ready, admin):
    jid = submit(client)["id"]
    assert ready(adapter)
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE service_drafts SET candidate=jsonb_build_object('basis','median','session_min',42)
             WHERE id=:id AND user_id=:uid
        """),
            {"id": jid, "uid": granted},
        )
    assert suite.result(client, jid)["result"] is None
    error(decide(client, jid), 409, "SOURCE_CHANGED")
    assert data(client.get(SUGGESTIONS)) == []
