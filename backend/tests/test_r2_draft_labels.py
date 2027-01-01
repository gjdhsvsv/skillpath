"""Old goal drafts keep private display names separate from their source bodies."""

import test_s3_discovery as discovery
from sqlalchemy import text
from test_goals import CONTENT, DRAFT, DRAFTS, GOALS, check_error, data, from_draft, headers
from test_s3_discovery import counts, enroll
from test_study import login

ONE = DRAFTS + "/goal/one"
ALIAS = ONE + "/alias"
PRIVATE = "本人自定昵称"
pilot = discovery.pilot
other_account = discovery.other_account


def labels(client):
    return data(client.get(DRAFTS, params={"with_labels": True}))


def rename(client, tag, name=PRIVATE, path=ALIAS):
    return client.patch(path, json={"alias": name}, headers=headers(match=tag))


def test_clearing_name_does_not_revive_an_old_write_token(client, pilot):
    data(client.put(ONE, json=DRAFT, headers=headers(create=True)), 201)
    initial = labels(client)[0]["label"]
    args = {"json": {"alias": PRIVATE}, "headers": headers(match=initial["etag"])}
    first = data(client.patch(ALIAS, **args))
    cleared = data(rename(client, first["etag"], ""))
    assert cleared["alias"] is initial["alias"] is None
    assert cleared["etag"] != initial["etag"]
    check_error(rename(client, initial["etag"]), 412, "VERSION_MISMATCH")
    check_error(client.patch(ALIAS, **args), 409, "SOURCE_CHANGED")
    second = data(rename(client, cleared["etag"]))
    assert second["alias"] == first["alias"] and second["etag"] != first["etag"]
    check_error(rename(client, first["etag"], ""), 412, "VERSION_MISMATCH")
    assert labels(client)[0]["label"] == second


def test_label_alone_keeps_order_etag_source_and_legacy_wire(client, admin, pilot):
    first = client.put(ONE, json=DRAFT, headers=headers(create=True))
    original = data(first, 201)
    before = counts(admin, pilot.id)
    brief = data(client.get(DRAFTS))[0]
    assert set(brief) == {"kind", "key", "base_version", "saved_at"}
    entry = labels(client)[0]
    assert entry["label"]["alias"] is None and len(entry["label"]["code"]) == 8
    tag = entry["label"]["etag"]
    assert tag != first.headers["etag"]
    args = {"json": {"alias": " " + PRIVATE + " "}, "headers": headers(match=tag)}
    reply = client.patch(ALIAS, **args)
    label = data(reply)
    assert label["alias"] == PRIVATE and label["etag"] != tag
    assert label["code"] == entry["label"]["code"] and reply.headers["etag"] == label["etag"]
    replay = client.patch(ALIAS, **args)
    assert replay.headers["Idempotency-Replayed"] == "true" and data(replay) == label
    assert labels(client) == [dict(brief, label=label)] and data(client.get(DRAFTS)) == [brief]
    assert (
        data(client.get(ONE)) == original
        and client.get(ONE).headers["etag"] == first.headers["etag"]
    )
    assert counts(admin, pilot.id) == before
    assert CONTENT["description"] not in str(labels(client)) and CONTENT["title"] not in str(
        labels(client)
    )
    # A legacy, already-open editor saves only the actual body.
    changed = {"content": dict(CONTENT, title="实际目标")}
    updated = data(client.put(ONE, json=changed, headers=headers(match=first.headers["etag"])))
    assert updated["content"]["title"] == "实际目标" and PRIVATE not in str(updated)
    assert labels(client)[0]["label"]["alias"] == PRIVATE
    check_error(rename(client, label["etag"], "旧窗口"), 412, "VERSION_MISMATCH")
    assert data(rename(client, labels(client)[0]["label"]["etag"], "  "))["alias"] is None
    goal = data(client.post(GOALS, json=from_draft(updated), headers=headers()), 201)
    assert PRIVATE not in str(goal) and labels(client) == []
    assert client.patch(ALIAS, **args).status_code == 404


def test_owner_scoped_label_permissions_stop_and_discard(client, admin, pilot, other_account):
    created = client.put(ONE, json=DRAFT, headers=headers(create=True))
    assert created.status_code == 201
    tag = labels(client)[0]["label"]["etag"]
    for bad in ("x" * 41, "break\nline", "a\x00b"):
        assert rename(client, tag, bad).status_code == 422
    check_error(rename(client, None), 428, "PRECONDITION_REQUIRED")
    old = data(rename(client, tag))
    check_error(rename(client, tag, "stale"), 412, "VERSION_MISMATCH")
    enroll(admin, other_account)
    login(client, other_account)
    assert labels(client) == []
    check_error(rename(client, old["etag"]), 404, "NOT_FOUND")
    assert client.put(ONE, json=DRAFT, headers=headers(create=True)).status_code == 201
    check_error(rename(client, old["etag"]), 412, "VERSION_MISMATCH")
    assert labels(client)[0]["label"]["alias"] is None
    login(client, pilot)
    enroll(admin, pilot, False)
    assert labels(client)[0]["label"]["alias"] == PRIVATE
    check_error(rename(client, old["etag"]), 409, "FEATURE_DISABLED")
    enroll(admin, pilot)
    check_error(rename(client, old["etag"], "旧权限"), 412, "VERSION_MISMATCH")
    assert client.delete(ONE, headers=headers(match=created.headers["etag"])).status_code == 204
    assert labels(client) == []
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM edit_drafts WHERE draft_alias=:alias"),
                {"alias": PRIVATE},
            )
            == 0
        )
        assert not db.scalar(
            text("SELECT count(*) FROM request_keys WHERE user_id=:uid AND result_ref LIKE :alias"),
            {"uid": pilot.id, "alias": "%" + PRIVATE + "%"},
        )
