"""Multi-goal decisions, personal evidence and fragments, using isolated learner accounts."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from test_study import (
    API,
    RECORDS,
    SESSIONS,
    data,
    finish,
    fragment,
    headers,
    login,
    post,
    start,
    transition,
    workspace,
)

GOALS = API + "/goals"
KNOW = API + "/knowledge"


def preview(client, **fields):
    body = {
        "kind": "skill",
        "title": "表格小练习",
        "criteria": "独立读入一份表格",
        "target_topic_ids": ["py.read"],
        **fields,
    }
    return data(client.post(API + "/goal-previews", json=body))


def confirm(client, **fields):
    shown = preview(client, **fields)
    assert not shown["plan"]["gaps"]
    body = dict(shown["goal"])
    options = body.pop("options")
    goal = data(post(client, GOALS, {**body, **options}), 201)
    url = f"{GOALS}/{goal['id']}"
    route = data(
        post(client, url + "/routes", {**options, "input_revision": shown["input_revision"]}), 201
    )
    return url, [s for stage in route["stages"] for s in stage["steps"]]


def decide(client, url, action):
    goal = data(client.get(url))
    return data(post(client, url + "/transitions", {"version": goal["version"], "action": action}))[
        "goal"
    ]


def assess(client, level, version, **fields):
    return post(
        client,
        KNOW + "/topics/py.files/assessments",
        {"level": level, "progress_version": version, "reason": "独立写出路径筛选", **fields},
    )


def test_shared_exercise_survives_pause_restore_archive_and_trash(
    client, learners, temporary_learner
):
    first, second = temporary_learner, learners[1]
    login(client, first)
    a, aa = confirm(client, kind="course", title="读表入门")
    b, bb = confirm(client, kind="project", title="门店销售表")
    assert len(aa) == len(bb) == 2
    assert aa[0]["task_id"] == bb[0]["task_id"]
    task = aa[0]["task_id"]
    assert len(workspace(client)["tasks"][0]["goal_ids"]) == 2
    session = start(client, task)
    assert decide(client, a, "pause")["state"] == "paused"
    assert post(client, b + "/transitions", {"action": "pause", "version": 2}).status_code == 409
    session = transition(client, session, "pause", position="表头第 2 行")
    assert decide(client, b, "pause")["state"] == "paused"
    assert not workspace(client)["tasks"]
    assert (
        post(
            client,
            f"{SESSIONS}/{session['id']}/transitions",
            {"version": session["version"], "action": "resume"},
        ).status_code
        == 409
    )
    assert decide(client, b, "resume")["state"] == "active"
    assert workspace(client)["tasks"][0]["position"] == "表头第 2 行"
    session = transition(client, session, "resume")
    mark = finish(client, session, "completed", duration_sec=420)
    assert mark["goal_count"] == 1
    assert decide(client, a, "resume")["state"] == "active"
    assert workspace(client)["duration_sec"] == 420
    assert any(t["task_id"] == task and t["completed"] for t in workspace(client)["today"])
    decision = data(client.get(a + "/progress"))
    assert (decision["completed"], decision["total"]) == (1, 2)
    assert not decision["outcomes"] and not decision["difficulties"]
    assert decide(client, a, "complete")["state"] == "completed"
    assert decide(client, a, "archive")["state"] == "archived"
    assert data(client.get(a + "/progress"))["achieved_at"]
    assert post(client, a + "/transitions", {"version": 6, "action": "resume"}).status_code == 409
    tag = client.get(a).headers["etag"]
    key = headers(etag=tag)
    assert client.delete(a, headers=key).status_code == 204
    assert client.delete(a, headers=key).status_code == 204
    assert client.get(a).status_code == 404
    assert data(client.get(b + "/progress"))["completed"] == 1
    assert workspace(client)["duration_sec"] == 420
    login(client, second)
    assert client.get(b + "/progress").status_code == 404
    assert client.get(f"{API}/tasks/{task}").status_code == 404
    assert client.get(f"{KNOW}/graph?goal_id={b.split('/')[-1]}").status_code == 404
    assert client.patch(b, json={"title": "越权"}, headers=headers(etag=tag)).status_code == 404


def test_goal_edit_replay_and_stale_decision(client, temporary_learner):
    login(client, temporary_learner)
    url, _ = confirm(client)
    tag = client.get(url).headers["etag"]
    change = {"priority": 5, "experience": "学过 C，没用过 Python", "title": "读入月报"}
    key = headers(etag=tag)
    saved = data(client.patch(url, headers=key, json=change))
    assert saved["goal"]["priority"] == 5 and saved["affected_tasks"] == 2
    assert data(client.patch(url, headers=key, json=change)) == saved
    assert client.patch(url, headers=headers(etag=tag), json=change).status_code == 412
    assert post(client, url + "/transitions", {"action": "pause", "version": 2}).status_code == 409
    assert data(client.get(url))["state"] == "active"
    assert client.patch(url, headers=headers(), json={"priority": 0}).status_code == 422
    direct = decide(client, url, "archive")
    assert (
        direct["state"] == "archived" and data(client.get(url + "/progress"))["achieved_at"] is None
    )


def test_evidence_reuse_is_level_sensitive_and_never_inferred_from_a_timer(
    client, learners, temporary_learner
):
    learner, other = temporary_learner, learners[1]
    login(client, learner)
    before = preview(client, experience="学过 C")
    assert len(before["plan"]["stages"][0]["steps"]) == 2
    detail = data(assess(client, "understood", 0), 201)
    assert detail["level"] == "understood" and len(detail["evidence"]) == 1
    course = preview(client, kind="course", required_level="understood")
    assert [t["topic_id"] for t in course["plan"]["stages"][0]["steps"]] == ["py.read"]
    url, route = confirm(client, required_level="applied")
    assert route[0]["topic_id"] == "py.files"
    graph = data(client.get(f"{KNOW}/graph", params={"goal_id": url.split("/")[-1]}))
    assert len(graph["nodes"]) == 2 and graph["edges"] == [
        {"source": "py.files", "target": "py.read", "kind": "required"}
    ]
    assert (
        client.get(KNOW + "/topics/py.dict", params={"goal_id": url.split("/")[-1]}).status_code
        == 404
    )
    task = start(client, route[0]["task_id"])
    record = finish(client, task, "unfinished", duration_sec=60, feeling="有些困难")
    info = data(client.get(KNOW + "/topics/py.files"))
    assert info["needs_review"] and info["level"] == "understood"
    assert info["records"][0]["id"] == record["id"] and info["materials"] and info["tasks"]
    assert assess(client, "applied", 1).status_code == 409
    asserted = data(assess(client, "applied", 2, evidence_refs=[record["id"]]), 201)
    assert asserted["needs_review"] and asserted["level"] == "understood"
    fixed = data(assess(client, "learning", 3, confirm_conflict=True, review_requested=True), 201)
    assert not fixed["needs_review"] and fixed["level"] == "learning" and fixed["review_requested"]
    assert len(fixed["evidence"]) == 3
    task = start(client, route[0]["task_id"])
    finish(client, task, "completed", duration_sec=60)
    assert data(client.get(KNOW + "/topics/py.files"))["level"] == "learning"
    login(client, other)
    hidden = data(client.get(KNOW + "/topics/py.files"))
    assert not hidden["records"] and not hidden["evidence"] and hidden["level"] == "unknown"
    assert assess(client, "applied", 0, evidence_refs=[record["id"]]).status_code == 422


@pytest.mark.parametrize(
    "level,feeling",
    [
        ("understood", "有些困难"),
        ("applied", "有些困难"),
        ("struggling", "很顺利"),
        ("struggling", "基本理解"),
    ],
)
def test_opposite_feedback_before_and_after_assessment(client, temporary_learner, level, feeling):
    login(client, temporary_learner)
    activity = {
        "local_day": workspace(client)["week_start"],
        "title": "独立练习文件路径",
        "topic_ids": ["py.files"],
        "feeling": feeling,
    }
    first = data(post(client, RECORDS, {**activity, "origin_key": "first"}), 201)
    refs = [first["id"]]
    pending = data(assess(client, level, 0, evidence_refs=refs), 201)
    assert pending["needs_review"] and pending["level"] == "unknown"
    (claim,) = pending["evidence"]
    assert claim["level"] == level and claim["evidence_refs"] == refs

    fixed = data(assess(client, level, 1, evidence_refs=refs, confirm_conflict=True), 201)
    assert fixed["level"] == level and not fixed["needs_review"]
    assert claim in fixed["evidence"] and len(fixed["evidence"]) == 2
    second = data(post(client, RECORDS, {**activity, "origin_key": "second"}), 201)
    later = data(client.get(KNOW + "/topics/py.files"))
    assert later["needs_review"] and later["level"] == level and later["progress_version"] == 3
    assert later["evidence"] == fixed["evidence"]
    assert {r["id"] for r in later["records"]} == {first["id"], second["id"]}


def test_corrected_feedback_blocks_skip_until_personal_review(client, temporary_learner):
    login(client, temporary_learner)
    files = KNOW + "/topics/py.files"
    reading = KNOW + "/topics/py.read"
    activity = {
        "local_day": workspace(client)["week_start"],
        "title": "按路径读取表格",
        "topic_ids": ["py.files", "py.read"],
        "origin_key": "linked",
    }
    record = data(post(client, RECORDS, activity), 201)
    path = f"{RECORDS}/{record['id']}"
    refs = [record["id"]]
    high = data(assess(client, "applied", 0, evidence_refs=refs, review_requested=True), 201)
    low = {"level": "struggling", "reason": "读表仍需帮助", "evidence_refs": refs}
    data(post(client, reading + "/assessments", {**low, "progress_version": 0}), 201)

    def edit(**changes):
        key = headers(etag=client.get(path).headers["etag"])
        return data(client.patch(path, json=changes, headers=key))

    def course_topics():
        plan = preview(client, kind="course", required_level="understood")["plan"]
        return [step["topic_id"] for stage in plan["stages"] for step in stage["steps"]]

    assert not high["needs_review"] and course_topics() == ["py.read"]
    change = {"feeling": "  有些困难  "}
    key = headers(etag=record["etag"])
    assert data(client.patch(path, json=change, headers=key))["feeling"] == "有些困难"
    pending = data(client.get(files))
    assert pending["level"] == "applied" and pending["needs_review"] and pending["review_requested"]
    assert pending["progress_version"] == 2 and pending["evidence"] == high["evidence"]
    assert not data(client.get(reading))["needs_review"]
    assert course_topics() == ["py.files", "py.read"]
    assert assess(client, "applied", 1, confirm_conflict=True).status_code == 409
    assert edit(feeling=None)["feeling"] is None
    edit(**change)
    assert data(client.get(files))["progress_version"] == 2

    fixed = data(assess(client, "applied", 2, evidence_refs=refs, confirm_conflict=True), 201)
    replay = client.patch(path, json=change, headers=key)
    assert replay.status_code == 200 and replay.headers["Idempotency-Replayed"] == "true"
    assert edit(note="补充过程")["feeling"] == "有些困难"
    edit(feeling="有些困难")
    current = data(client.get(files))
    assert current["progress_version"] == fixed["progress_version"] and not current["needs_review"]
    assert course_topics() == ["py.read"]

    edit(feeling="很顺利")
    opposite = data(client.get(reading))
    assert opposite["level"] == "struggling" and opposite["needs_review"]
    assert opposite["progress_version"] == 2 and not data(client.get(files))["needs_review"]
    final = {**low, "progress_version": 2, "confirm_conflict": True}
    data(post(client, reading + "/assessments", final), 201)
    edit(feeling="基本理解")
    reviewed = data(client.get(reading))
    assert reviewed["progress_version"] == 3 and not reviewed["needs_review"]


def test_rejoin_shared_prerequisite_finished_while_skipped(client, temporary_learner):
    login(client, temporary_learner)
    a, steps = confirm(client)
    b, shared = confirm(client)
    assert [t["task_id"] for t in steps] == [t["task_id"] for t in shared]

    def change(action, index):
        version = data(client.get(b))["version"]
        return post(
            client,
            b + "/tasks",
            {"action": action, "version": version, "task_id": steps[index]["task_id"]},
        )

    data(change("skip", 1))
    data(change("skip", 0))
    entry = finish(client, start(client, steps[0]["task_id"]), "completed", duration_sec=420)
    assert entry["goal_count"] == 1
    assert change("restore", 1).status_code == 409
    data(change("restore", 0))
    assert change("remove", 0).status_code == 409
    data(change("restore", 1))
    for route in (a, b):
        progress = data(client.get(route + "/progress"))
        assert (progress["completed"], progress["total"]) == (1, 2)
    study = workspace(client)
    assert (study["record_count"], study["duration_sec"]) == (1, 420)
    assert study["tasks"][0]["task_id"] == steps[1]["task_id"]


def test_route_edits_protect_prerequisites_and_other_goals(client, temporary_learner):
    login(client, temporary_learner)
    a, steps = confirm(client)
    b, _ = confirm(client)

    def edit(action, n=None, **fields):
        current = data(client.get(a))
        body = {"action": action, "version": current["version"], **fields}
        if n is not None:
            body["task_id"] = steps[n]["task_id"]
        return post(client, a + "/tasks", body)

    assert edit("move", 0, ordinal=2).status_code == 409
    assert edit("skip", 0).status_code == 409
    assert edit("remove", 0).status_code == 409
    data(edit("skip", 1))
    assert data(client.get(a + "/progress"))["total"] == 1
    assert data(client.get(b + "/progress"))["total"] == 2
    data(edit("restore", 1))
    data(edit("remove", 1))
    assert len(data(client.get(a + "/route"))["stages"][0]["steps"]) == 1
    data(edit("add", topic_id="py.dict", item_id="dict"))
    data(edit("move", 0, ordinal=3))
    assert data(client.get(a + "/route"))["stages"][0]["steps"][0]["topic_id"] == "py.dict"
    assert edit("add", topic_id="py.check", item_id="statistics").status_code == 409
    assert data(client.get(b + "/route"))["stages"][0]["steps"][0]["topic_id"] == "py.files"


def test_fragment_bounds_and_device(client, temporary_learner):
    login(client, temporary_learner)
    confirm(client, target_topic_ids=["py.dict"])
    for duration in [5, 15, 30, 9, 1, 1440]:
        values = fragment(client, available_min=duration)
        assert all(
            0 < t["estimated_min"] <= duration and t["device"] == "any" for t in values["items"]
        )
        assert bool(values["items"]) != bool(values["gaps"])
    for duration in (0, -1, 1441, True):
        assert (
            post(
                client,
                API + "/recommendations",
                {"scene": "fragment", "device": "phone", "available_min": duration},
            ).status_code
            == 422
        )


def test_public_batch_rejects_cycle_and_keeps_history(client, admin, learners, temporary_learner):
    learner, staff = learners[0], temporary_learner
    url = API + "/admin/knowledge"
    login(client, learner)
    assert client.get(url).status_code == 403
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:id"), {"id": staff.id})
    login(client, staff)
    before = data(client.get(url))
    code = "lab" + uuid4().hex[:8]
    ids = [code + f".t{n}" for n in range(10)]
    batch = {
        "version": before["version"],
        "domains": [{"code": code, "title": "Java 合成试验"}],
        "topics": [
            {
                "code": t,
                "domain_id": code,
                "name": t,
                "description": "实验知识点",
                "difficulty": 2,
                "minutes": 15,
            }
            for t in ids
        ],
        "edges": [
            {"source": ids[n], "target": ids[n + 1], "kind": k}
            for n, k in enumerate(["required", "shared", "related", "contains"])
        ],
    }

    def apply(body):
        preview = data(client.post(url + "/previews", json=body))
        return data(
            post(
                client,
                url + "/decisions",
                {"batch": body, "input_revision": preview["input_revision"]},
            )
        )

    try:
        cycle = {
            **batch,
            "edges": [*batch["edges"], {"source": ids[1], "target": ids[0], "kind": "required"}],
        }
        bad = client.post(url + "/previews", json=cycle)
        assert bad.status_code == 422 and ids[0] in bad.text
        assert data(client.get(url)) == before
        after = apply(batch)
        assert after["version"] == before["version"] + 1
        assert client.post(url + "/previews", json=batch).status_code == 409
        assert len(data(client.get(KNOW + "/graph", params={"domain_id": code}))["edges"]) == 4
        edit = {
            "version": after["version"],
            "topics": [
                {**batch["topics"][9], "active": False},
                {**batch["topics"][8], "difficulty": 4, "minutes": 50},
            ],
            "merges": [{"source": ids[0], "target": ids[6]}],
        }
        after = apply(edit)
        archived = next(t for t in after["topics"] if t["code"] == ids[0])
        assert not archived["active"] and archived["merged_into"] == ids[6]
        assert len(data(client.get(KNOW + "/graph", params={"domain_id": code}))["nodes"]) == 8
    finally:
        with admin.begin() as db:
            db.execute(
                text("DELETE FROM topic_edges WHERE from_code=ANY(:ids) OR to_code=ANY(:ids)"),
                {"ids": ids},
            )
            db.execute(text("DELETE FROM topics WHERE domain_id=:code"), {"code": code})
            db.execute(text("DELETE FROM learning_domains WHERE code=:code"), {"code": code})
