"""Local discovery, pending scopes and explicit confirmation on a disposable database."""

import pytest
import test_study as study
from sqlalchemy import text
from test_goals import GOAL, GOALS, PREVIEWS, check_error, data, headers, login
from test_library import book, chapter, private
from test_privacy import move

from app.s1 import configure

INTENT = "/api/v2/discovery/intent"
DISCOVERY = "/api/v2/me/discovery"
V2 = "/api/v2/goals"
MONTHLY = "excel-monthly"
PREFIX = "合并 Excel 月报，"
KNOWN = ["py.files", "py.read", "py.dict"]
STEPS = [*KNOWN, "py.rename", "py.select", "py.concat", "py.check", "py.export"]


@pytest.fixture
def pilot(admin, client, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    login(client, temporary_learner.login())
    return temporary_learner.id


def snapshot(admin, uid):
    tables = (
        "goals",
        "route_heads",
        "route_nodes",
        "stages",
        "tasks",
        "task_goals",
        "study_records",
        "study_sessions",
        "weekly_plans",
        "plan_entries",
        "goal_resumes",
        "node_notes",
        "browsing_events",
        "edit_drafts",
        "discovery_state",
    )
    with admin.connect() as db:
        return {
            t: db.scalar(text(f"SELECT count(*) FROM {t} WHERE user_id=:uid"), {"uid": uid})
            for t in tables
        }


def topics(preview):
    return [s["topic_id"] for stage in preview["plan"]["stages"] for s in stage["steps"]]


def create(client, **values):
    return data(client.post(GOALS, json=values, headers=headers()), 201)["id"]


def proposal(client, goal, **options):
    body = {"goal_version": 1, **options}
    shown = data(client.post(f"{V2}/{goal}/route-previews", json=body))
    return {**body, "input_revision": shown["input_revision"]}


def commit(client, goal, body, key=None):
    return client.post(f"{V2}/{goal}/routes", json=body, headers=key or headers())


def test_one_local_interpretation_and_no_writes(client, admin, pilot):
    intents = {
        "append": [
            "用 Python 自动合并 Excel 月报",
            "把每家每一笔往下追加",
            PREFIX + "不是门店汇总，只把每家每一笔往下追加",
        ],
        "clarify": [
            "合并两张表",
            "合并两个 Excel 表",
            PREFIX + "先按工号匹配，再按门店汇总",
            PREFIX + "追加明细，还要按姓名补列",
            PREFIX + "不是追加明细",
        ],
        "match": [
            "用 Python 合并 Excel 月报，按员工编号把工资补入花名册",
            PREFIX + "按客户编号补一列地址，行数保持不变",
            PREFIX + "横向补列，原来有几行就保留几行",
            PREFIX + "不是追加明细，是按姓名补列",
            "按学号匹配成绩",
            "按编号匹配两张表",
            PREFIX + "按订单号合并",
        ],
        "group": [
            PREFIX + "按门店汇总销售额，每店一行",
            PREFIX + "工号和姓名都有，每店一行",
            PREFIX + "按地区分组求和",
            PREFIX + "每个网点一行",
            PREFIX + "按城市统计销售额",
            PREFIX + "只保留各店的销售额小计",
            PREFIX + "只显示每个门店的合计",
            PREFIX + "按分公司加总",
            PREFIX + "不按工号匹配，我只要每个门店一行",
        ],
        "files": ["批量去掉文件名里的编号", "批量删除文件名前的序号"],
        "rename": [
            "金额少了 50 元",
            "列名问题",
            PREFIX + "为什么只算出 200 元？",
            "两份表的表头不统一",
            "已有脚本，修改列名",
        ],
        "python": ["我想学 Python", "  Python  ", "想学 Python，不知道能干什么"],
        "preset": ["了解 Python 基础"],
        "unknown": [
            "烘焙",
            "用 Java 合并 Excel 月报",
            "不想合并 Excel 月报",
            "少了 500 克面粉",
            "只有 2000 字",
        ],
    }
    before = snapshot(admin, pilot)
    assert not any(before.values())
    for kind, phrases in intents.items():
        for phrase in phrases:
            intent = data(client.post(INTENT, json={"text": phrase}))
            assert intent["text"] == phrase and intent["kind"] == kind, (phrase, intent)
            code = {"append": MONTHLY, "files": "file-organize", "preset": "python-basics"}.get(
                kind
            )
            assert intent["template_id"] == code and intent["focus_only"] == (kind == "rename")
            assert intent["related_template_id"] is None
            shown = data(client.post(PREVIEWS, json={"description": phrase}))
            assert shown["goal"]["template_id"] == code, phrase
            if kind == "rename":
                assert topics(shown) == intent["target_topic_ids"] == ["py.rename"]
            elif kind == "append":
                assert topics(shown) == STEPS
            elif not code:
                assert shown["plan"] is None and shown["input_revision"] is None
                assert shown["goal"]["title"] == phrase.strip()
    assert snapshot(admin, pilot) == before


def test_group_does_not_offer_unpublished_sales_course(client, admin, pilot):
    phrase = PREFIX + "按门店汇总销售额，每店一行"
    result = data(client.post(INTENT, json={"text": phrase}))
    assert result["kind"] == "group" and result["text"] == phrase
    assert result["template_id"] is result["related_template_id"] is None
    assert not result["available"]
    assert data(client.post(PREVIEWS, json={"description": phrase}))["plan"] is None
    assert not any(snapshot(admin, pilot).values())
    # The catalog initially has no approved sales pack. Supply eligible personal
    # chapters to this synthetic owner only, without changing the shared catalog.
    shape = data(client.post(PREVIEWS, json={"template_id": "sales-analysis"}))
    private(
        client, book(*(chapter("销售练习" + str(i), code) for i, code in enumerate(topics(shape))))
    )
    related = data(client.post(INTENT, json={"text": phrase}))
    assert related["related_template_id"] == "sales-analysis" and related["template_id"] is None
    assert not any(snapshot(admin, pilot).values())


def test_monthly_default_beginner_skip_restore_and_chapter_estimates(client, admin, pilot):
    body = {"title": "按月追加表格", "template_id": MONTHLY}
    default = data(client.post(PREVIEWS, json=body))
    beginner = data(client.post(PREVIEWS, json={**body, "experience": "第一次运行 Python"}))
    skip = data(client.post(PREVIEWS, json={**body, "known_topic_ids": KNOWN}))
    restore = data(client.post(PREVIEWS, json={**body, "known_topic_ids": []}))
    assert topics(beginner) == topics(default) == topics(restore) == STEPS
    assert beginner["goal"]["experience"] == "第一次运行 Python"
    assert topics(skip) == STEPS[3:]
    assert len(default["plan"]["stages"]) == len(skip["plan"]["stages"]) == 4
    assert default["input_revision"] == restore["input_revision"] != skip["input_revision"]
    with admin.connect() as db:
        for stage in default["plan"]["stages"]:
            for step in stage["steps"]:
                assert step["reason"] and step["completion_rule"]
                assert step["minutes"] == db.scalar(
                    text("SELECT minutes FROM resource_items WHERE code=:item"),
                    {"item": step["material"]["item_id"]},
                )
    assert not any(snapshot(admin, pilot).values())


def test_course_skill_and_explicit_troubleshooting_are_distinct(client, pilot):
    for kind in ("course", "skill"):
        body = dict(kind=kind, title="了解 Python 基础", template_id="python-basics")
        shown = data(client.post(PREVIEWS, json=body))
        goal = create(client, **body)
        body_to_commit = proposal(client, goal)
        check_error(commit(client, goal, body_to_commit), 409, "MATERIAL_GAP")
        route = data(commit(client, goal, {**body_to_commit, "accept_gaps": True}), 201)
        assert (
            topics(shown)
            == [n["topic_id"] for n in route["nodes"]]
            == ["py.run", "py.values", "py.text", "py.lists", "py.branch", "py.loop"]
        )
        assert [n["stage"] for n in route["nodes"]] == [1, 1, 2, 2, 3, 3]
        assert data(client.get(f"{GOALS}/{goal}"))["kind"] == kind
    manual = dict(title="统一表头", template_id=None, target_topic_ids=["py.rename"], kind="skill")
    full = data(client.post(PREVIEWS, json=manual))
    assert set(topics(full)) == set(STEPS[:4]) and topics(full)[-1] == "py.rename"
    local = {**manual, "focus_only": True}
    assert topics(data(client.post(PREVIEWS, json=local))) == ["py.rename"]
    goal = create(client, **local)
    check_error(
        client.post(f"{V2}/{goal}/route-previews", json={"goal_version": 1, "focus_only": False}),
        409,
        "PLAN_STALE",
    )
    result = data(commit(client, goal, proposal(client, goal)), 201)
    assert result["total"] == 1 and not result["dependencies"]
    assert result["nodes"][0]["topic_id"] == "py.rename" and not result["nodes"][0]["gap"]
    for bad in [{"target_topic_ids": ["py.check"]}, {"known_topic_ids": ["py.read"]}]:
        check_error(client.post(PREVIEWS, json={**local, **bad}), 422, "INVALID_REFERENCE")


def test_legacy_matching_and_feature_boundaries(client, admin, temporary_learner):
    uid = temporary_learner.id
    login(client, temporary_learner.login())
    text_in = PREFIX + "按员工编号把工资补入花名册"
    check_error(client.post(INTENT, json={"text": text_in}), 404, "NOT_FOUND")
    assert (
        data(client.post(PREVIEWS, json={"description": text_in}))["goal"]["template_id"] == MONTHLY
    )
    manual = {"title": "按自己的节奏", "template_id": None}
    check_error(client.post(GOALS, json=manual, headers=headers()), 422, "VALIDATION_FAILED")
    target = {**manual, "target_topic_ids": ["py.rename"]}
    check_error(client.post(PREVIEWS, json=target), 422, "VALIDATION_FAILED")
    check_error(client.post(PREVIEWS, json={**target, "focus_only": True}), 409, "FEATURE_DISABLED")
    old_goal = create(client, **GOAL)
    old_url = f"{GOALS}/{old_goal}/route-previews"
    before = data(client.post(old_url, json={"goal_version": 1}))
    assert "focus_only" not in before["goal"]["options"]
    with admin.begin() as db:
        configure(db, uid, write=True, features=["route_gaps"])
    check_error(client.post(INTENT, json={"text": text_in}), 409, "FEATURE_DISABLED")
    check_error(client.post(GOALS, json=manual, headers=headers()), 422, "VALIDATION_FAILED")
    with admin.begin() as db:
        configure(db, uid, write=True)
    assert data(client.post(INTENT, json={"text": text_in}))["kind"] == "match"
    assert topics(data(client.post(old_url, json={"goal_version": 1}))) == topics(before)
    explicit = {"title": "合并 Excel 月报", "template_id": None}
    assert data(client.post(PREVIEWS, json=explicit))["plan"] is None
    retained = create(client, **explicit)
    assert data(client.get(f"{GOALS}/{retained}"))["template_id"] is None
    assert data(client.post(PREVIEWS, json={"description": text_in}))["plan"] is None
    # Confirmation through the legacy endpoint still writes the shared stable graph.
    preview = data(client.post(old_url, json={"goal_version": 1}))
    data(
        client.post(
            f"{GOALS}/{old_goal}/routes",
            json={"input_revision": preview["input_revision"]},
            headers=headers(),
        ),
        201,
    )
    assert data(client.get(f"{V2}/{old_goal}/route"))["total"] == 8


@pytest.mark.parametrize(
    "scope",
    [
        {"template_id": MONTHLY, "known_topic_ids": KNOWN},
        {"target_topic_ids": ["py.rename"], "focus_only": True},
    ],
)
def test_save_without_scope_then_choose_once(client, admin, pilot, temporary_learner, scope):
    phrase = "只先记下想法"
    draft = data(
        client.put(
            DISCOVERY,
            headers=headers(),
            json={"version": 0, "favorites": ["case-match"], "draft": {"text": phrase}},
        )
    )
    creation_key = headers()
    body = {"title": phrase, "template_id": None, "discovery_version": draft["version"]}
    check_error(
        client.post(GOALS, json={**body, "discovery_version": 0}, headers=headers()),
        409,
        "SOURCE_CHANGED",
    )
    assert data(client.get(DISCOVERY))["draft"] == {"text": phrase}
    first = data(client.post(GOALS, json=body, headers=creation_key), 201)
    assert first["state"] == "pending" and not first["has_route"] and not first["criteria"]
    same = client.post(GOALS, json=body, headers=creation_key)
    assert data(same, 201) == first and same.headers["Idempotency-Replayed"] == "true"
    check_error(client.post(GOALS, json=body, headers=headers()), 409, "SOURCE_CHANGED")
    current = data(client.get(DISCOVERY))
    assert current["favorites"] == ["case-match"] and current["draft"] is None
    assert current["version"] == draft["version"] + 1
    login(client, temporary_learner.login())
    goal = first["id"]
    assert data(client.get(f"{GOALS}/{goal}")) == first
    for invalid in ({}, {"template_id": MONTHLY, "target_topic_ids": ["py.rename"]}):
        check_error(
            client.post(f"{V2}/{goal}/route-previews", json={"goal_version": 1, **invalid}),
            422,
            "INVALID_REFERENCE",
        )
    delivery = proposal(client, goal, **scope)
    other = {"template_id": "python-basics"} if "template_id" in scope else {"template_id": MONTHLY}
    check_error(
        commit(
            client,
            goal,
            {**proposal(client, goal, **other), "input_revision": delivery["input_revision"]},
        ),
        409,
        "PLAN_STALE",
    )
    assert data(client.get(f"{GOALS}/{goal}")) == first
    assert {key: n for key, n in snapshot(admin, pilot).items() if n} == {
        "goals": 1,
        "discovery_state": 1,
    }
    key = headers()
    route = data(commit(client, goal, delivery, key), 201)
    replay = commit(client, goal, delivery, key)
    assert replay.headers["Idempotency-Replayed"] == "true" and data(replay, 201) == route
    check_error(commit(client, goal, delivery), 409, "PLAN_STALE")
    expected = STEPS[3:] if "template_id" in scope else ["py.rename"]
    assert [node["topic_id"] for node in route["nodes"]] == expected
    assert not any(node["scheduled"] for node in route["nodes"])
    saved = data(client.get(f"{GOALS}/{goal}"))
    assert saved["state"] == "active" and saved["template_id"] == scope.get("template_id")
    assert saved["title"] == phrase and saved["options"]["target_topic_ids"] == scope.get(
        "target_topic_ids", []
    )
    counts = snapshot(admin, pilot)
    assert counts["goals"] == counts["route_heads"] == 1
    assert counts["route_nodes"] == counts["tasks"] == len(expected)
    assert not (counts["study_records"] or counts["plan_entries"] or counts["weekly_plans"])


@pytest.mark.parametrize("action", ["archive", "complete"])
def test_no_scope_exit_restore_with_unrelated_timer(client, admin, pilot, action):
    other = create(client, **GOAL)
    route = data(commit(client, other, proposal(client, other)), 201)
    session = study.start(client, route["nodes"][0]["task_id"])
    goal = create(client, title="先放一放", template_id=None)
    url = f"{GOALS}/{goal}"
    body = proposal(client, goal, template_id=MONTHLY)
    before = snapshot(admin, pilot)
    assert data(client.get(url))["state"] == "pending"
    reply = data(
        client.post(url + "/transitions", json={"action": action, "version": 1}, headers=headers())
    )
    assert not reply["affected_tasks"] and not reply["goal"]["has_route"]
    check_error(commit(client, goal, body), 409, "PLAN_STALE")
    when = data(client.get(url + "/progress"))["achieved_at"]
    if action == "complete":
        assert when
        data(
            client.post(
                url + "/transitions", json={"action": "archive", "version": 2}, headers=headers()
            )
        )
    else:
        assert when is None
    item = move(client, "goal", goal)
    check_error(commit(client, goal, body), 404, "NOT_FOUND")
    data(
        client.post(
            f"/api/v1/recycle-bin/goal/{goal}/decisions",
            json={"decision": "restore", "version": item["version"]},
            headers=headers(),
        )
    )
    assert data(client.get(url + "/progress"))["achieved_at"] == when
    assert data(client.get(url))["state"] == "archived"
    assert snapshot(admin, pilot) == before
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT state FROM study_sessions WHERE user_id=:uid"), {"uid": pilot})
            == "running"
        )
    study.transition(client, session, "abandon")


def test_other_account_cannot_claim_unplanned_scope_or_restore(
    client, admin, pilot, temporary_learner, learners
):
    goal = create(client, title="仅本人计划", template_id=None)
    url = f"{GOALS}/{goal}"
    body = proposal(client, goal, template_id=MONTHLY)
    before = snapshot(admin, pilot)
    login(client, learners[0].login())
    check_error(
        client.post(
            f"{V2}/{goal}/route-previews", json={"goal_version": 1, "template_id": MONTHLY}
        ),
        404,
        "NOT_FOUND",
    )
    check_error(commit(client, goal, body), 404, "NOT_FOUND")
    check_error(
        client.post(
            url + "/transitions", json={"version": 1, "action": "complete"}, headers=headers()
        ),
        404,
        "NOT_FOUND",
    )
    login(client, temporary_learner.login())
    assert data(client.get(url))["version"] == 1
    data(
        client.post(
            url + "/transitions", json={"version": 1, "action": "archive"}, headers=headers()
        )
    )
    item = move(client, "goal", goal)
    login(client, learners[0].login())
    refused = client.post(
        f"/api/v1/recycle-bin/goal/{goal}/decisions",
        json={"decision": "restore", "version": item["version"]},
        headers=headers(),
    )
    assert refused.status_code == 404 and "仅本人计划" not in refused.text
    login(client, temporary_learner.login())
    check_error(client.get(url), 404, "NOT_FOUND")
    assert snapshot(admin, pilot) == before


@pytest.mark.parametrize("order", ["exit", "confirm", "race"])
def test_exit_and_first_route_use_same_goal_version(client, admin, pilot, order):
    goal = create(client, title="下月的表格", template_id=None)
    delivery = proposal(client, goal, template_id=MONTHLY)
    url = f"{GOALS}/{goal}"

    def confirm():
        return commit(client, goal, delivery)

    def complete():
        return client.post(
            url + "/transitions", json={"action": "complete", "version": 1}, headers=headers()
        )

    if order == "race":
        accepted, stale = study.race(complete, confirm)
    elif order == "exit":
        accepted, stale = complete(), confirm()
        assert accepted.status_code == 200
    else:
        accepted, stale = confirm(), complete()
        assert accepted.status_code == 201
    check_error(stale, 409, "PLAN_STALE")
    assert accepted.status_code in (200, 201)
    planned = accepted.status_code == 201
    saved = data(client.get(url))
    assert saved["version"] == 2 and saved["state"] == ("active" if planned else "completed")
    assert saved["has_route"] == planned and saved["template_id"] == (MONTHLY if planned else None)
    counts = snapshot(admin, pilot)
    assert counts["route_heads"] == int(planned)
    assert counts["tasks"] == counts["route_nodes"] == (8 if planned else 0)
    assert not any(counts[k] for k in ("study_records", "plan_entries", "weekly_plans"))
