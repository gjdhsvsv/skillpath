"""Record windows and inherited positions for temporary learners in the test database."""

from datetime import date, timedelta

import pytest
import test_study as study
from sqlalchemy import text
from test_study import (
    API,
    RECORDS,
    SESSIONS,
    STATS,
    data,
    finish,
    headers,
    post,
    start,
    transition,
    workspace,
)

at = study.at
d04 = study.d04
monthly = study.monthly


def edit(client, record, **changes):
    return data(
        client.patch(
            f"{RECORDS}/{record['id']}", json=changes, headers=headers(etag=record["etag"])
        )
    )


def progress(client, session):
    current = data(client.get(f"{SESSIONS}/{session['id']}"))
    return current["position"], current["version"]


def test_recent_records_recover_last_weeks_session_without_a_date_filter(client, monthly, at):
    monday = date.fromisoformat(workspace(client)["week_start"])
    at(f"{monday - timedelta(days=1)} 23:59")
    previous = start(client, monthly["py.files"])
    finish(client, previous, "partial", duration_sec=60)
    at(f"{monday} 00:01")
    current = finish(client, start(client, monthly["py.files"]), "partial", duration_sec=30)

    recent = data(client.get(RECORDS))["items"]
    assert [r["session_id"] for r in recent] == [current["session_id"], previous["id"]]
    assert data(client.get(RECORDS, params={"limit": 1}))["items"] == [current]
    assert data(client.get(STATS))["duration_sec"] == 30


def test_week_and_custom_ranges_share_exclusive_end_day(client, monthly, at):
    monday = date.fromisoformat(workspace(client)["week_start"])
    sunday = (monday + timedelta(days=6)).isoformat()
    next_week = (monday + timedelta(days=7)).isoformat()
    for offset, seconds in [(-1, 10), (0, 20), (6, 30), (7, 40)]:
        at(f"{monday + timedelta(days=offset)} 00:00")
        finish(client, start(client, monthly["py.files"]), "partial", duration_sec=seconds)

    def check(params, expected):
        items = data(client.get(RECORDS, params=params))["items"]
        stats = data(client.get(STATS, params=params))
        assert [r["duration_sec"] for r in items] == expected
        assert [d["day"] for d in stats["days"]] == [r["local_day"] for r in reversed(items)]
        assert (stats["record_count"], stats["duration_sec"]) == (len(expected), sum(expected))
        return stats

    week = check({"start_day": monday.isoformat(), "end_day": next_week}, [30, 20])
    assert data(client.get(STATS)) == week
    assert (week["start_day"], week["end_day"]) == (monday.isoformat(), next_week)
    home = workspace(client)
    assert (home["record_count"], home["duration_sec"]) == (2, 50)
    check({"start_day": sunday, "end_day": next_week}, [30])
    check({"start_day": next_week}, [40])
    check({"end_day": sunday}, [20])
    for path in (STATS, RECORDS):
        assert client.get(path, params={"start_day": sunday, "end_day": sunday}).status_code == 422


def test_only_latest_record_updates_inherited_running_and_paused_positions(client, d04, at):
    at("2026-12-22 19:00")
    task = d04["筛选数据"]
    # Both records have the same timestamp and empty position. The larger id wins.
    old = finish(client, start(client, task), "partial", duration_sec=120)
    latest = finish(client, start(client, task), "partial", duration_sec=60)
    running = start(client, task)
    version = running["version"]
    edit(client, old, position="旧记录")
    latest = edit(client, latest, duration_sec=80)
    assert progress(client, running) == (None, version)

    path = f"{RECORDS}/{latest['id']}"
    request = {"json": {"position": "金额列"}, "headers": headers(etag=latest["etag"])}
    latest = data(client.patch(path, **request))
    assert data(client.patch(path, **request)) == latest
    assert progress(client, running) == ("金额列", version + 1)
    assert workspace(client)["tasks"][0]["position"] == "金额列"
    stale = post(
        client, f"{SESSIONS}/{running['id']}/transitions", {"version": version, "action": "pause"}
    )
    assert stale.status_code in (409, 412)
    current = data(client.get(f"{SESSIONS}/{running['id']}"))
    paused = transition(client, current, "pause")
    latest = edit(client, latest, position="金额列")
    assert progress(client, paused) == ("金额列", paused["version"])
    edit(client, latest, position=None)
    assert progress(client, paused) == (None, paused["version"] + 1)


@pytest.mark.parametrize("return_to_original", [False, True])
def test_manual_position_wins_even_when_it_matches_the_old_record(client, d04, return_to_original):
    task = d04["筛选数据"]
    record = finish(client, start(client, task), "partial", duration_sec=90, position="第一列")
    session = transition(client, start(client, task), "position", position="第二列")
    if return_to_original:
        session = transition(client, session, "position", position="第一列")
    edit(client, record, position="更正位置")
    assert progress(client, session) == (session["position"], session["version"])


def test_different_position_is_preserved_even_without_edit_flag(
    client, d04, admin, temporary_learner
):
    task = d04["筛选数据"]
    record = finish(client, start(client, task), "partial", duration_sec=90, position="第一列")
    session = start(client, task)
    # Simulate an older session that pre-dates the edit flag.
    with admin.begin() as db:
        db.execute(
            text("""UPDATE study_sessions SET position='第二列'
                    WHERE user_id=:uid AND id=:sid AND NOT position_edited"""),
            {"uid": temporary_learner.id, "sid": session["id"]},
        )
    edit(client, record, position="更正位置")
    assert progress(client, session) == ("第二列", session["version"])


def test_review_and_main_attempt_inherit_only_their_own_record(client, d04):
    task = d04["筛选数据"]
    main = finish(client, start(client, task), "partial", duration_sec=90, position="表头")
    issue = data(
        post(client, f"{API}/difficulties", {"record_id": main["id"], "category": "knowledge"}), 201
    )
    body = {"recommendation_id": issue["id"]}
    first = data(post(client, SESSIONS, body), 201)
    review = finish(client, first, "partial", duration_sec=60, position="表头")
    paused = transition(client, start(client, task), "pause")
    active = data(post(client, SESSIONS, body), 201)

    edit(client, main, position="筛选行")
    assert progress(client, paused) == ("筛选行", paused["version"] + 1)
    assert progress(client, active) == ("表头", active["version"])
    edit(client, review, position="核对列名")
    assert progress(client, active) == ("核对列名", active["version"] + 1)
    assert progress(client, paused) == ("筛选行", paused["version"] + 1)
