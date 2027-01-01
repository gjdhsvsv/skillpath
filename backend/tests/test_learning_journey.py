"""M6 journeys across goal decisions, personal evidence and route edits."""

from datetime import datetime
from uuid import uuid4

import pytest
import test_calendar_m6 as calendar
import test_study as study
from sqlalchemy import text
from test_goal_lifecycle import KNOW, assess, confirm, decide, preview
from test_study import API, RECORDS, data, error, finish, headers, login, post, start, workspace

at = study.at
d04 = calendar.d04


def mark_reading(client, record, level, reason):
    topic = KNOW + "/topics/py.read"
    body = {
        "progress_version": data(client.get(topic))["progress_version"],
        "level": level,
        "reason": reason,
        "evidence_refs": [record["id"]],
    }
    return data(post(client, topic + "/assessments", body), 201)


def test_course_evidence_and_early_delivery_leave_independent_practice_open(
    client, temporary_learner
):
    """F07/F12/F35, AC-08. One shared prerequisite, two distinct ways to study reading."""
    login(client, temporary_learner)
    course, lessons = confirm(
        client,
        kind="course",
        title="工作簿入门",
        criteria="解释工作表结构",
        required_level="understood",
        selected_resources={"1": "openpyxl"},
    )
    practice = {"required_level": "applied", "selected_resources": {"1": "pandas-start"}}
    skill, drills = confirm(client, kind="skill", title="独立读表", **practice)
    project, work = confirm(
        client, kind="project", title="交付门店清单", criteria="提交可核对的工作簿", **practice
    )
    shared, lesson = lessons
    assert shared["task_id"] == drills[0]["task_id"] == work[0]["task_id"]
    assert lesson["topic_id"] == drills[1]["topic_id"] == "py.read"
    assert lesson["task_id"] != drills[1]["task_id"] == work[1]["task_id"]

    def progress(path):
        return data(client.get(path + "/progress"))

    # Leave just the project paused during the shared exercise.
    for path in (course, skill, project):
        assert decide(client, path, "pause")["state"] == "paused"
        current = client.get(path)
        title = data(current)["title"] + "（修订）"
        edited = data(
            client.patch(path, json={"title": title}, headers=headers(etag=current.headers["etag"]))
        )
        assert edited["goal"]["title"] == title and edited["goal"]["state"] == "paused"
        if path != project:
            assert decide(client, path, "resume")["state"] == "active"
    first = finish(client, start(client, shared["task_id"]), "completed", duration_sec=300)
    assert set(first["goal_ids"]) == {progress(p)["goal"]["id"] for p in (course, skill)}
    assert decide(client, project, "resume")["state"] == "active"
    reading = finish(client, start(client, lesson["task_id"]), "completed", duration_sec=480)
    assert reading["goal_ids"] == [progress(course)["goal"]["id"]]
    marked = mark_reading(client, reading, "understood", "能解释工作表结构，还没独立编写读表脚本")
    report = {"record_id": reading["id"], "category": "practice", "description": "离开示例不会操作"}
    issue = data(post(client, API + "/difficulties", report), 201)
    done = progress(course)
    assert done["completed"] == done["total"] == 2
    assert done["goal"]["state"] == "active" and done["achieved_at"] is None
    assert [d["id"] for d in done["difficulties"]] == [issue["id"]]
    assert decide(client, course, "complete")["state"] == "completed"
    assert decide(client, course, "archive")["state"] == "archived"
    assert progress(course)["difficulties"] == done["difficulties"]

    submission = {
        "goal_id": progress(project)["goal"]["id"],
        "kind": "project",
        "title": "门店清单",
        "origin": "reference",
        "url": "https://example.org/store-list",
    }
    artifact = data(post(client, API + "/outcomes", submission), 201)
    ready = progress(project)
    assert (ready["completed"], ready["total"], ready["achieved_at"]) == (1, 2, None)
    assert [o["id"] for o in ready["outcomes"]] == [artifact["id"]]

    def complete_with_artifact(path):
        body = {
            "version": progress(path)["goal"]["version"],
            "action": "complete",
            "outcome_ids": [artifact["id"]],
        }
        return post(client, path + "/transitions", body)

    error(complete_with_artifact(skill), 422, "INVALID_REFERENCE")
    assert data(complete_with_artifact(project))["goal"]["state"] == "completed"
    assert decide(client, project, "archive")["state"] == "archived"
    delivered = progress(project)
    assert delivered["achieved_at"] and delivered["completed"] == 1
    assert delivered["outcomes"] == ready["outcomes"]
    pending = progress(skill)
    assert pending["goal"]["state"] == "active" and pending["achieved_at"] is None
    assert (pending["completed"], pending["total"]) == (1, 2)
    assert not pending["outcomes"] and not pending["difficulties"]
    task = pending["tasks"][1]
    assert (task["id"], task["state"], task["level"]) == (
        drills[1]["task_id"],
        "pending",
        "understood",
    )
    home = workspace(client)
    assert [(t["task_id"], t["goal_ids"]) for t in home["tasks"]] == [
        (task["id"], [pending["goal"]["id"]])
    ]
    assert (home["record_count"], home["duration_sec"]) == (2, 780)
    topic = KNOW + "/topics/py.read"
    assert data(client.get(topic))["evidence"] == marked["evidence"]

    # A later independent run supplies different evidence. It still needs a learner decision.
    attempt = finish(client, start(client, task["id"]), "completed", duration_sec=600)
    assert attempt["goal_ids"] == [pending["goal"]["id"]]
    applied = mark_reading(client, attempt, "applied", "换一个工作簿独立读出表头和行数")
    assert applied["level"] == "applied"
    assert {ref for e in applied["evidence"] for ref in e["evidence_refs"]} == {
        reading["id"],
        attempt["id"],
    }
    learned = progress(skill)
    assert learned["completed"] == 2 and learned["achieved_at"] is None
    assert decide(client, skill, "complete")["state"] == "completed"
    assert decide(client, skill, "archive")["state"] == "archived"

    first_path = f"{RECORDS}/{first['id']}"
    assert data(client.get(first_path))["goal_ids"] == first["goal_ids"]
    for path in (course, skill, project):
        archived = client.get(path)
        body = {"version": data(archived)["version"], "action": "resume"}
        error(post(client, path + "/transitions", body), 409, "STATE_CONFLICT")
        assert (
            client.delete(path, headers=headers(etag=archived.headers["etag"])).status_code == 204
        )
        assert client.get(path).status_code == 404
    assert data(client.get(topic))["evidence"] == applied["evidence"]
    assert data(client.get(first_path))["duration_sec"] == 300
    assert workspace(client)["record_count"] == 3


@pytest.fixture
def c_files(admin):
    """The temporary learner and its evidence are removed before this synthetic topic."""
    domain = "c" + uuid4().hex[:12]
    params = {"domain": domain, "topic": domain + ".files"}
    with admin.begin() as db:
        db.execute(
            text("INSERT INTO learning_domains(code,title) VALUES(:domain,'C 语言')"), params
        )
        db.execute(
            text("""
            INSERT INTO topics(code,domain_id,name,description,difficulty,minutes)
            VALUES(:topic,:domain,'C 文件遍历','列出目录内容',2,15)
        """),
            params,
        )
        db.execute(
            text(
                "INSERT INTO topic_edges(from_code,to_code,kind) VALUES(:topic,'py.files','related')"
            ),
            params,
        )
    try:
        yield params["topic"]
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM topic_edges WHERE from_code=:topic"), params)
            db.execute(text("DELETE FROM topics WHERE code=:topic"), params)
            db.execute(text("DELETE FROM learning_domains WHERE code=:domain"), params)


def test_c_background_python_correction_and_graph_round_trip(client, c_files, temporary_learner):
    """F08/F12/F19, AC-14. Only confirmed Python knowledge can shorten this route."""
    login(client, temporary_learner)
    profile = API + "/me/profile"
    assert not data(client.get(profile))["exists"]
    experience = "学过 C，能遍历目录，没用过 Python"
    course = {"kind": "course", "experience": experience, "required_level": "understood"}
    initial = preview(client, **course)
    prior = {"progress_version": 0, "level": "applied", "reason": "用 C 列出过目录内容"}
    data(post(client, f"{KNOW}/topics/{c_files}/assessments", prior), 201)
    topic = KNOW + "/topics/py.files"
    before = data(client.get(topic))
    assert any(e["source"] == c_files and e["kind"] == "related" for e in before["links"])
    assert before["level"] == "unknown" and not before["evidence"]
    assert preview(client, **course)["plan"] == initial["plan"]
    assert [s["topic_id"] for s in initial["plan"]["stages"][0]["steps"]] == ["py.files", "py.read"]

    learning = data(assess(client, "learning", 0, reason="刚开始看 Python 文件遍历"), 201)
    corrected = data(
        assess(client, "understood", learning["progress_version"], reason="能解释 glob 的筛选规则"),
        201,
    )
    manual = {"foundation": experience, "preferred_language": "en"}
    saved = data(client.put(profile, headers={**headers(), "If-None-Match": "*"}, json=manual), 201)
    assert saved["sources"]["preferred_language"] == "manual"
    defaults = next(d for d in data(client.get(API + "/domains")) if d["id"] == "python")[
        "defaults"
    ]
    assert defaults == manual
    path, steps = confirm(client, **course, preferred_language=defaults["preferred_language"])
    assert [step["topic_id"] for step in steps] == ["py.read"]
    goal = data(client.get(path))
    assert goal["experience"] == experience and goal["options"]["preferred_language"] == "en"
    detail = data(client.get(topic, params={"goal_id": goal["id"]}))
    assert detail["level"] == "understood" and detail["evidence"] == corrected["evidence"]
    assert learning["evidence"][0] in detail["evidence"]
    assert {e["level"] for e in detail["evidence"]} == {"learning", "understood"}

    skill, drills = confirm(
        client,
        title="独立核对列名",
        target_topic_ids=["py.read", "py.dict"],
        required_level="applied",
        preferred_language="zh-CN",
    )
    assert [s["topic_id"] for s in drills] == ["py.files", "py.read", "py.dict"]
    active = data(client.get(skill))
    assert active["options"]["preferred_language"] == "zh-CN"
    assert data(client.get(profile))["effective"] == manual
    move = {
        "action": "move",
        "version": active["version"],
        "task_id": drills[2]["task_id"],
        "ordinal": 2,
    }
    moved = data(post(client, skill + "/tasks", move))
    route = data(client.get(skill + "/route"))
    assert [s["topic_id"] for s in route["stages"][0]["steps"]] == [
        "py.files",
        "py.dict",
        "py.read",
    ]
    scope = {"goal_id": active["id"], "focus_topic_id": "py.files"}
    graph = data(client.get(KNOW + "/graph", params=scope))
    assert graph["focus_topic_id"] == "py.files"
    assert {n["id"] for n in graph["nodes"]} == {"py.files", "py.dict", "py.read"}
    assert data(client.get(topic, params={"goal_id": active["id"]}))["level"] == "understood"
    assert data(client.get(skill + "/route")) == route
    assert data(client.get(skill)) == moved["goal"]
    assert data(client.get(path + "/route"))["stages"][0]["steps"] == steps


def test_phone_finishes_scheduled_review_once_across_calendar_and_statistics(client, d04, at):
    """E2E-07. Add the D05 review to an existing week with a 45-minute computer task."""
    at(d04["today"] + "T18:00")
    task = calendar.entry(d04["current"], "筛选数据")
    original = study.transition(client, start(client, task["task_id"]), "pause")
    issue = data(
        post(
            client,
            API + "/difficulties",
            {
                "session_id": original["id"],
                "category": "knowledge",
                "review_auth_rev": 0,
            },
        ),
        201,
    )
    ref = {"recommendation_id": issue["id"]}
    week = calendar.change(
        client, calendar.calendar(client), [*d04["rules"], calendar.slot(6)], "future"
    )
    calendar.confirm(client, calendar.propose(client, week, adjustments=[ref]))

    def booked():
        items = calendar.calendar(client)["current"]["items"]
        return [i for i in items if i["task_id"] == task["task_id"] and i["day"]]

    assert {(i["recommendation_id"], i["minutes"], i["completed"]) for i in booked()} == {
        (None, 45, False),
        (issue["id"], 12, False),
    }
    phone = study.fragment(client, device="phone", available_min=15)["items"]
    assert all(i["device"] == "any" and i["estimated_min"] <= 15 for i in phone)
    [review] = [i for i in phone if i["task_id"] == task["task_id"]]
    assert review["recommendation_id"] == issue["id"] and review["estimated_min"] == 12
    before = data(client.get(study.STATS, params=study.CLOCK_DAYS))
    session = data(
        post(client, study.SESSIONS, {"recommendation_id": review["recommendation_id"]}), 201
    )
    at(d04["today"] + "T18:11")
    record = finish(client, session, "completed", duration_sec=660)
    assert record["recommendation_id"] == issue["id"]
    assert {(i["recommendation_id"], i["completed"]) for i in booked()} == {
        (None, False),
        (issue["id"], True),
    }
    assert all(i["recommendation_id"] != issue["id"] for i in study.fragment(client)["items"])
    assert not calendar.calendar(client)["reviews"]
    assert len(booked()) == 2
    assert start(client, task["task_id"], status=200)["id"] == original["id"]
    after = data(client.get(study.STATS, params=study.CLOCK_DAYS))
    assert after["duration_sec"] - before["duration_sec"] == 660
    assert after["record_count"] - before["record_count"] == 1


def test_next_day_finishes_other_goal_then_returns_to_paused_position(
    client, temporary_learner, at, monkeypatch
):
    """F26/F34. Advance both the study and workspace clocks across local midnight."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(local + "+08:00").astimezone(tz)

    monkeypatch.setattr("app.week.datetime", Clock)
    local = "2026-12-22T23:50"
    at(local)
    login(client, temporary_learner)
    assert not workspace(client)["tasks"]
    first, steps = confirm(client, deadline="2026-12-22")
    other, [dictionary] = confirm(client, title="查字典", target_topic_ids=["py.dict"])
    task_id = steps[0]["task_id"]
    session = start(client, task_id)
    local = "2026-12-22T23:55"
    at(local)
    paused = study.transition(client, session, "pause", position="路径筛选第 3 步")
    assert decide(client, first, "pause")["state"] == "paused"

    local = "2026-12-23T08:00"
    at(local)
    morning = workspace(client)
    assert not morning["today"] and not morning["sessions"]
    [next_task] = morning["tasks"]
    assert next_task["task_id"] == dictionary["task_id"] and next_task["reason"]
    # Even after the first goal's deadline only the other goal can suggest new work.
    week = calendar.change(
        client, calendar.calendar(client), [calendar.slot(3, 1140, 1320)], "future"
    )
    assert week["available_min"] == 180
    assert week["active_tasks"] == 1 and not week["reviews"]
    candidate = calendar.propose(client, week)
    [active] = candidate["items"]
    assert active["task_id"] == dictionary["task_id"] and active["day"] == "2026-12-23"
    assert not active["deadline_impact"] and not candidate["conflicts"]
    route = data(client.get(first + "/route"))
    assert [s["task_id"] for stage in route["stages"] for s in stage["steps"]] == [
        s["task_id"] for s in steps
    ]
    practice = start(client, next_task["task_id"])
    local = "2026-12-23T08:07"
    at(local)
    record = finish(client, practice, "completed", duration_sec=420)
    assert record["local_day"] == "2026-12-23"
    assert record["goal_ids"] == [data(client.get(other))["id"]]
    done = workspace(client)
    assert not done["tasks"]
    [today] = done["today"]
    assert today["task_id"] == dictionary["task_id"] and today["completed"]
    assert decide(client, first, "resume")["state"] == "active"
    restored = workspace(client)
    assert restored["today"] == done["today"]
    [attempt] = restored["sessions"]
    assert attempt["id"] == paused["id"] and attempt["position"] == "路径筛选第 3 步"
    assert restored["tasks"][0]["task_id"] == task_id
    assert restored["record_count"] == 1 and restored["duration_sec"] == 420
    reassessed = calendar.propose(client, calendar.calendar(client))
    resumed = next(i for i in reassessed["items"] if i["task_id"] == task_id)
    assert "2026-12-22" in resumed["deadline_impact"]
    assert calendar.calendar(client)["current"] is None
