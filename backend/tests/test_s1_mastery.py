"""S1-03. Run only with disposable PostgreSQL learners and local test clients."""

import conftest
import pytest
import test_calendar_m6 as calendar
import test_library_switch as switch
import test_privacy
import test_study
from sqlalchemy import text
from test_goal_lifecycle import KNOW, assess, confirm, preview
from test_journals import extract, journal
from test_library import book, chapter, private
from test_study import (
    API,
    RECORDS,
    data,
    error,
    finish,
    fragment,
    headers,
    login,
    post,
    seed_d04,
    start,
    transition,
    workspace,
)

from app.s1 import configure

personal = test_privacy.personal
monthly = test_study.monthly
other_learner = conftest.temporary_learner
V2 = "/api/v2/knowledge"
FILES = "/topics/py.files"


def enroll(admin, user, *, write=True):
    with admin.begin() as db:
        configure(db, user.id, write=write)


def status(admin, user):
    with admin.connect() as db:
        return db.execute(
            text("""
                SELECT level,needs_review,version,updated_at,review_requested
                FROM knowledge_status WHERE user_id=:uid AND topic_code='py.files'
            """),
            {"uid": user.id},
        ).one()


def card(client, prefix=V2):
    return data(client.get(prefix + FILES))


def test_s1_legacy_monthly_route_can_open_later_step_without_grading_prerequisites(
    client, monthly, temporary_learner, admin
):
    task = monthly["py.rename"]
    error(post(client, test_study.SESSIONS, {"task_id": task}), 409, "STATE_CONFLICT")
    with admin.begin() as db:
        db.execute(
            text("""
                UPDATE tasks SET reason='学习依据有冲突，请先复核。统一表头练习。'
                WHERE user_id=:uid AND public_id=:id
            """),
            {"uid": temporary_learner.id, "id": task},
        )
    enroll(admin, temporary_learner)
    choice = next(t for t in workspace(client)["tasks"] if t["task_id"] == task)
    assert choice["reason"] == "统一表头练习。"
    session = start(client, task)
    assert session["task_id"] == task and session["material"]["item_id"] == "rename"
    paused = transition(client, session, "pause")
    running = transition(client, paused, "resume")
    transition(client, running, "abandon")
    assert not card(client)["marked"]
    assert not workspace(client)["record_count"]
    with admin.begin() as db:
        # Simulate a stale material version without changing another user's catalog.
        db.execute(
            text("""
                UPDATE route_nodes SET material_version=material_version+1
                WHERE user_id=:uid AND topic_code='py.rename'
            """),
            {"uid": temporary_learner.id},
        )
    error(post(client, test_study.SESSIONS, {"task_id": task}), 409, "STATE_CONFLICT")


def test_s1_one_locked_shared_entry_tracks_active_goals_without_rescheduling(
    client, personal, admin
):
    first, a = confirm(client)
    second, b = confirm(client, title="另一份门店练习")
    shared = a[0]["task_id"]
    assert shared == b[0]["task_id"]
    enroll(admin, personal)
    cal = calendar.save(client, calendar.following(client), weekly_min=180)
    calendar.confirm(client, calendar.preview(client, cal))
    cal = calendar.following(client)
    item = next(t for t in cal["current"]["items"] if t["task_id"] == shared)
    calendar.confirm(client, calendar.propose(client, cal, lock_changes=[calendar.lock(item)]))
    initial = calendar.following(client)
    before = next(t for t in initial["current"]["items"] if t["task_id"] == shared)
    assert before["locked"] and not before["completed"]
    goal_ids = [path.rsplit("/", 1)[1] for path in (first, second)]

    def mark(index, checked):
        url = f"/api/v2/goals/{goal_ids[index]}/route"
        route = data(client.get(url))
        node = next(n for n in route["nodes"] if n["task_id"] == shared)
        data(
            post(
                client,
                f"{url}/nodes/{node['node_id']}/mark",
                {"route_version": route["route_version"], "checked": checked},
            )
        )

    def verify(expected):
        cal = calendar.following(client)
        assert cal["current"]["id"] == initial["current"]["id"]
        active = [i for i in cal["current"]["items"] if i["task_id"] == shared]
        assert active == [{**before, "completed": all(expected)}]
        assert cal["active_tasks"] == initial["active_tasks"] - int(all(expected))
        proposed = calendar.preview(client, cal)
        assert [i["completed"] for i in proposed["items"] if i["task_id"] == shared] == [
            all(expected)
        ]
        items = card(client)["tasks"]
        assert {t["goal_id"]: t["state"] == "completed" for t in items} == dict(
            zip(goal_ids, expected, strict=True)
        )
        page = data(client.get(test_study.WORKSPACE))
        assert {g["id"]: g["completed_count"] for g in page["goals"]} == dict(
            zip(goal_ids, expected, strict=True)
        )
        assert page["study"]["record_count"] == 0

    mark(0, True)
    verify([True, False])
    mark(1, True)
    verify([True, True])
    mark(1, False)
    verify([True, False])
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT state FROM tasks WHERE user_id=:uid AND public_id=:id"),
                {"uid": personal.id, "id": shared},
            )
            == "pending"
        )


@pytest.mark.parametrize("write", [False, True])
def test_s1_history_only_and_unchanged_starting_points(client, personal, admin, write):
    error(client.get(V2 + FILES), 404, "NOT_FOUND")
    prior = data(assess(client, "applied", 0, review_requested=True), 201)
    assert prior["level"] == "applied" and prior["review_requested"]
    before = status(admin, personal)
    enroll(admin, personal, write=write)
    error(assess(client, "struggling", prior["progress_version"]), 409, "CLIENT_UPGRADE_REQUIRED")
    assert status(admin, personal) == before
    for prefix in (KNOW, V2):
        item = card(client, prefix)
        graph = data(client.get(prefix + "/graph"))
        node = next(n for n in graph["nodes"] if n["id"] == "py.files")
        for value in (node, item):
            assert (
                not {"level", "needs_review", "review_requested", "progress_version"} & value.keys()
            )
            assert not value["marked"]
        assert item["history"]["status"]["level"] == "applied"
        assert item["history"]["evidence"] == prior["evidence"]

    # Only the historical grade changes. Neither the default plan nor a user's
    # explicitly chosen start may change, even with an old conflict flag.
    def plans():
        return [preview(client, known_topic_ids=known)["plan"] for known in ([], ["py.files"])]

    original = plans()
    with admin.begin() as db:
        db.execute(
            text("""
                UPDATE knowledge_status SET level='struggling',needs_review=true
                 WHERE user_id=:uid AND topic_code='py.files'
            """),
            {"uid": personal.id},
        )
    assert plans() == original
    assert original[0] != original[1]
    assert card(client)["history"]["status"]["level"] == "struggling"
    assert client.get(API + "/recycle-bin").json()["meta"]["review_topics"] == 0


def test_s1_conflicting_history_allows_course_switch_and_practice_only_from_owned_material(
    client, temporary_learner, other_learner, admin
):
    def manual():
        return private(
            client,
            book(
                chapter("文件路径", "py.files"),
                chapter("读取工作簿", "py.read"),
                chapter("汇总核对", "py.check"),
            ),
        )

    login(client, other_learner)
    foreign = manual()
    login(client, temporary_learner)
    goal, steps = confirm(client, kind="course", required_level="understood")
    own = manual()
    selection = {"goal_id": goal.rsplit("/", 1)[1], "stage": 1}
    # One disputed judgment and one reusable judgment made before enrollment.
    data(assess(client, "applied", 0), 201)
    finish(
        client,
        start(client, steps[0]["task_id"]),
        "unfinished",
        duration_sec=60,
        feeling="有些困难",
    )
    data(
        post(
            client,
            KNOW + "/topics/py.read/assessments",
            {"level": "understood", "progress_version": 0, "reason": "会选工作表"},
        ),
        201,
    )
    before = status(admin, temporary_learner)
    assert before.needs_review and before.level == "applied"
    old = data(switch.compare(client, own, selection))
    assert {i["topic_id"] for i in old["familiar"]} == {"py.read"}

    enroll(admin, temporary_learner)
    path = goal.replace("/v1/", "/v2/") + "/route"
    original = data(client.get(path))
    history = card(client)["history"]
    error(switch.compare(client, foreign, selection), 404, "NOT_FOUND")
    shown = data(switch.compare(client, own, selection))
    assert not shown["familiar"] and not shown["blocked"]
    assert {r["topic_id"] for r in shown["requirements"] if not r["known"]} == {
        "py.files",
        "py.read",
    }
    assert all("掌握" not in i["reason"] and i["code"] != foreign["id"] for i in shown["items"])
    error(switch.confirm(client, foreign, selection, shown), 404, "NOT_FOUND")
    assert data(client.get(path)) == original
    changed = data(switch.confirm(client, own, selection, shown), 201)
    assert changed["resource_id"] == own["id"]
    switched = data(client.get(path))
    assert [n["node_id"] for n in switched["nodes"]] == [n["node_id"] for n in original["nodes"]]
    assert [n["material"]["item_id"] for n in switched["nodes"]] == [
        i["id"] for i in own["items"][:2]
    ]

    def add(doc):
        return post(
            client,
            goal + "/tasks",
            {
                "action": "add",
                "version": switched["goal_version"],
                "topic_id": "py.check",
                "item_id": doc["items"][2]["id"],
            },
        )

    error(add(foreign), 422, "INVALID_REFERENCE")
    assert data(client.get(path)) == switched
    data(add(own))
    updated = data(client.get(path))
    assert updated["total"] == 3 and updated["completed"] == 0
    added = updated["nodes"][-1]
    assert added["topic_id"] == "py.check" and added["material"]["item_id"] == own["items"][2]["id"]
    assert card(client)["history"] == history and status(admin, temporary_learner) == before
    assert workspace(client)["record_count"] == 1


def test_s1_feedback_and_deleted_source_do_not_regrade_but_task_review_survives(
    client, personal, admin
):
    _, steps = confirm(client)
    source = finish(client, start(client, steps[0]["task_id"]), "completed", duration_sec=600)
    ref = source["id"]
    data(assess(client, "applied", 0, evidence_refs=[ref]), 201)
    before = status(admin, personal)
    assert not before.needs_review
    # Existing evidence points to a main session. A different manual activity
    # is used to exercise 0015's record_topics INSERT independently.
    manual = data(
        post(
            client,
            RECORDS,
            {
                "local_day": source["local_day"],
                "title": "另查工作簿",
                "origin_key": "other-work",
                "feeling": "有些困难",
            },
        ),
        201,
    )
    enroll(admin, personal)
    with admin.begin() as db:
        db.execute(
            text("""
                INSERT INTO record_topics(user_id,record_id,topic_code)
                SELECT user_id,id,'py.files' FROM study_records
                 WHERE user_id=:uid AND public_id=:id
            """),
            {"uid": personal.id, "id": manual["id"]},
        )
    assert status(admin, personal) == before
    url = f"{RECORDS}/{ref}"
    tag = client.get(url).headers["etag"]
    data(client.patch(url, json={"feeling": "有些困难"}, headers=headers(etag=tag)))
    assert status(admin, personal) == before
    assert card(client)["history"]["evidence"][0]["evidence_refs"] == [ref]
    moved = test_privacy.move(client, "record", ref)
    assert card(client)["history"]["evidence"][0]["evidence_refs"] == []
    assert status(admin, personal) == before
    meta = client.get(API + "/recycle-bin").json()["meta"]
    assert meta["review_tasks"] == 1 and meta["review_topics"] == 0
    data(
        post(
            client,
            f"{API}/recycle-bin/record/{ref}/decisions",
            {"decision": "restore", "version": moved["version"]},
        )
    )
    assert client.get(API + "/recycle-bin").json()["meta"]["review_tasks"] == 0
    assert card(client)["history"]["evidence"][0]["evidence_refs"] == [ref]
    assert status(admin, personal) == before


def test_s1_review_links_only_open_goals_still_awaiting_a_decision(client, personal, admin):
    first, source = confirm(client, title="销售信息")
    second, other = confirm(client, title="另一份门店练习")
    task = source[0]["task_id"]
    assert task == other[0]["task_id"]
    record = finish(client, start(client, task), "completed", duration_sec=600)
    enroll(admin, personal)
    moved = test_privacy.move(client, "record", record["id"])

    def pending():
        meta = client.get(API + "/recycle-bin").json()["meta"]
        assert meta["review_tasks"] == 1 and len(meta["pending_tasks"]) == 1
        return meta["pending_tasks"][0]

    entry = pending()
    assert entry["id"] == task and entry["goal_count"] == 2
    a, b = entry["review_goals"]
    assert (a["id"], a["title"]) == (first.rsplit("/", 1)[1], "销售信息")
    assert (b["id"], b["title"]) == (second.rsplit("/", 1)[1], "另一份门店练习")
    assert a["node_id"] != b["node_id"]
    error(
        post(
            client,
            f"{API}/me/task-reviews/{task}/decisions",
            {"decision": "keep_completed", "version": entry["version"]},
        ),
        409,
        "CLIENT_UPGRADE_REQUIRED",
    )
    url = f"/api/v2/goals/{a['id']}/route"
    route = data(client.get(url))
    data(
        post(
            client,
            f"{url}/nodes/{a['node_id']}/mark",
            {"route_version": route["route_version"], "checked": False},
        )
    )
    assert pending()["review_goals"] == [b]
    data(
        post(
            client,
            f"{API}/recycle-bin/record/{record['id']}/decisions",
            {"decision": "restore", "version": moved["version"]},
        )
    )
    assert client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"] == []
    assert {t["goal_id"]: t["state"] == "completed" for t in card(client)["tasks"]} == {
        a["id"]: False,
        b["id"]: True,
    }


def test_s1_unmapped_legacy_task_can_still_be_reviewed(client, admin, temporary_learner):
    seed_d04(client, admin, temporary_learner)
    with admin.begin() as db:
        db.execute(
            text("UPDATE tasks SET needs_review=true WHERE user_id=:uid AND state='completed'"),
            {"uid": temporary_learner.id},
        )
    old = client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"]
    assert old and "review_goals" not in old[0]
    enroll(admin, temporary_learner)
    pending = client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"]
    assert old == pending
    task = pending[0]
    reply = post(
        client,
        f"{API}/me/task-reviews/{task['id']}/decisions",
        {"decision": "keep_completed", "version": task["version"]},
    )
    assert reply.status_code == 204
    assert task["id"] not in {
        t["id"] for t in client.get(API + "/recycle-bin").json()["meta"]["pending_tasks"]
    }


def test_s1_revisit_is_private_removable_and_never_schedules(
    client, personal, admin, other_learner
):
    enroll(admin, personal)
    path = V2 + FILES + "/revisit"
    key = headers()
    initial = calendar.calendar(client)
    assert not card(client)["marked"]
    marked = data(client.put(path, json={"marked": True}, headers=key))
    assert marked["marked"] and marked["marked_at"]
    assert data(client.put(path, json={"marked": True}, headers=key)) == marked
    assert data(client.put(path, json={"marked": True}, headers=headers())) == marked
    error(client.put(path, json={"marked": False}, headers=key), 409, "IDEMPOTENCY_MISMATCH")
    assert calendar.calendar(client) == initial
    assert not workspace(client)["tasks"]
    assert card(client)["history"] == {"status": None, "evidence": []}
    enroll(admin, other_learner)
    login(client, other_learner)
    assert not card(client)["marked"]
    login(client, personal)
    enroll(admin, personal, write=False)
    assert card(client)["marked_at"] == marked["marked_at"]
    error(client.put(path, json={"marked": False}, headers=headers()), 409, "FEATURE_DISABLED")
    enroll(admin, personal)
    assert not data(client.put(path, json={"marked": False}, headers=headers()))["marked"]
    assert not data(client.put(path, json={"marked": True}, headers=key))["marked"]
    with admin.connect() as db:
        for table in ("s1_topic_marks", "knowledge_status", "knowledge_evidence", "review_jobs"):
            assert not db.scalar(
                text(f"SELECT 1 FROM {table} WHERE user_id=:uid"), {"uid": personal.id}
            )


def test_s1_journal_keeps_original_without_ability_hints_even_on_old_extraction(
    client, admin, personal
):
    words = (
        "今天看了半小时 Pandas 教程，又花四十分钟合并两张表，还是不知道怎么处理重复列名。"
        "昨天学的列表推导式今天能自己写了。"
    )
    original = journal(client, workspace(client)["week_start"], words)
    old = data(extract(client, original))
    assert old["ability_hints"]
    enroll(admin, personal)
    after = data(extract(client, original))
    assert not after["ability_hints"] and after["items"] == old["items"]
    assert [a["duration_sec"] for a in after["items"]] == [1800, 2400]
    assert data(client.get(f"{API}/journals/{original['id']}"))["body"] == words
    assert workspace(client)["record_count"] == 0


def test_s1_difficulty_and_advice_do_not_automatically_schedule(
    client, temporary_learner, admin, monkeypatch
):
    goals = seed_d04(client, admin, temporary_learner)
    paused = transition(client, start(client, goals["筛选数据"]), "pause")
    enroll(admin, temporary_learner)
    monkeypatch.setattr(client.app.state, "review_enabled", True)
    monkeypatch.setattr("app.difficulties.enqueue", lambda *a, **kw: pytest.fail("auto analysis"))
    body = {
        "session_id": paused["id"],
        "category": "knowledge",
        "description": "筛选条件想再看",
        "review_auth_rev": 1,
    }
    issue = data(post(client, API + "/difficulties", body), 201)
    assert not issue["job_id"]
    with admin.begin() as db:
        db.execute(
            text("UPDATE difficulties SET chosen_action='看例子' WHERE user_id=:uid AND id=:did"),
            {"uid": temporary_learner.id, "did": issue["id"]},
        )
    assert not any(a["recommendation_id"] for a in workspace(client)["tasks"])
    assert not any(a["recommendation_id"] for a in fragment(client)["items"])
    cal = calendar.calendar(client)
    assert not any(item["recommendation_id"] for item in calendar.preview(client, cal)["items"])
    explicit = {"recommendation_id": issue["id"]}
    chosen = calendar.propose(client, cal, adjustments=[explicit])
    assert sum(item["recommendation_id"] == issue["id"] for item in chosen["items"]) == 1
    assert calendar.calendar(client)["current"] == cal["current"]
