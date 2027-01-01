"""S4-01..03, synthetic learners, disposable PostgreSQL, no external requests."""

import conftest
import pytest
from sqlalchemy import text
from test_goals import data, headers, login
from test_library import book, chapter, private
from test_library_switch import compare, confirm
from test_s1_history import add
from test_s1_routes import V2, pending, save

from app.s1 import configure

other = conftest.temporary_learner


@pytest.fixture
def pilot(admin, client, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    login(client, temporary_learner.login())
    return temporary_learner


def setup_route(client, **opts):
    gid = pending(client)
    plan = save(client, gid, **opts)
    assert len(plan["nodes"]) == 8
    return gid, plan["nodes"][1]


def node_url(goal, step):
    return f"{V2}/{goal}/route/nodes/{step['node_id']}"


def options(client, goal, step):
    return data(client.get(node_url(goal, step) + "/options"))


def scope(goal, step, item):
    return {
        "goal_id": goal,
        "stage": step["stage"],
        "lesson_node_id": step["node_id"],
        "route_version": 1,
        "preferred_item_id": item["item_id"],
        "preferred_version": item["material_version"],
    }


def test_owned_book_is_opt_in_only_with_same_language_and_media_rules(pilot, client, other, admin):
    with admin.begin() as db:
        configure(db, other.id, write=True)
    login(client, other.login())
    foreign = private(client, book())
    login(client, pilot.login())
    own = private(client, book())
    video = private(client, {**book(), "kind": "video"})
    costs = []
    for cost in [None, 25]:
        sample = book()
        sample["metadata"]["cost"] = cost
        costs.append(private(client, sample))
    preview = private(client, {**book(), "url": "https://example.org/unchecked"})
    assert preview["status"] == "preview"
    gid, node = setup_route(
        client, language="zh-CN", free_only=True, excluded_media_types=["video"]
    )
    assert node["gap"] and not node["material"] and node["task_id"] is None
    current = options(client, gid, node)
    assert [x["resource_id"] for x in current["items"]] == [own["id"]]
    assert "未经平台审核" in current["items"][0]["review"]
    path = node_url(gid, node)
    body = {"route_version": 1, "input_revision": current["input_revision"]}
    for doc in [foreign, video, *costs, preview]:
        res = client.post(
            path + "/material", json={**body, "item_id": doc["items"][0]["id"]}, headers=headers()
        )
        assert res.status_code == 422
    inserted = data(
        client.post(
            path + "/material", json={**body, "item_id": own["items"][0]["id"]}, headers=headers()
        )
    )
    assert inserted["material"]["resource_id"] == own["id"]
    selection = {"goal_id": gid, "stage": 1}
    assert compare(client, foreign, selection).status_code == 404
    for doc in [video, *costs, {"id": "pandas-api"}]:
        assert compare(client, doc, selection).status_code == 422
    login(client, other.login())
    assert client.get(path + "/options").status_code == 404


def test_private_stage_selection_does_not_opt_in_other_steps_or_bypass_hard_filters(pilot, client):
    owned = private(
        client,
        book(
            chapter("选择工作簿", "py.files"),
            chapter("读取明细", "py.read"),
            chapter("统一表头", "py.rename"),
        ),
    )
    gid = pending(client)
    for path in [f"/api/v1/goals/{gid}/route-previews", f"{V2}/{gid}/route-previews"]:
        attempt = client.post(
            path,
            json={"goal_version": 1, "selected_resources": {"1": owned["id"]}, "language": "en"},
        )
        assert attempt.status_code == 422
    route = save(client, gid, language="zh-CN", selected_resources={"1": owned["id"]})
    assert all(n["material"]["resource_id"] == owned["id"] for n in route["nodes"][:2])
    assert route["nodes"][3]["gap"] and not route["nodes"][3]["task_id"]
    assert [x["resource_id"] for x in options(client, gid, route["nodes"][3])["items"]] == [
        owned["id"]
    ]


def test_soft_language_timing_and_distinct_reading_purposes(pilot, client):
    gid, step = setup_route(client, preferred_language="zh-CN", session_min=12)
    route = data(client.get(f"{V2}/{gid}/route"))
    first = options(client, gid, route["nodes"][0])
    assert len(first["items"]) == 1 and first["current"] == "glob"
    assert first["items"][0]["url"].endswith("#pathlib.Path.glob")
    choices = options(client, gid, step)
    by_use = {x["use"]: x for x in choices["items"]}
    assert len(choices["items"]) == 2 and set(by_use) == {"follow", "lookup"}
    assert by_use["follow"]["item_id"] == "io"
    assert by_use["follow"]["minutes"] == 15 and "pd.read_excel(" in by_use["follow"]["cue"]
    assert by_use["lookup"]["item_id"] == "read-excel"
    assert by_use["lookup"]["minutes"] == 12 and "Examples" in by_use["lookup"]["cue"]
    assert by_use["lookup"]["url"].endswith("/api/pandas.read_excel.html")
    assert by_use["follow"]["url"].endswith("/02_read_write.html")
    for item in by_use.values():
        assert item["language"] == "en" and item["source"] == "pandas.pydata.org"
        assert item["review"] == "已审核发布" and item["checked_on"] and float(item["cost"]) == 0
        assert item["guidance"] and "中文" in "".join(item["notes"])
    assert "多 3 分钟" in "".join(by_use["follow"]["notes"])
    assert data(client.get(f"{V2}/{gid}/route")) == route


def test_old_and_new_material_apis_reject_unreviewed_or_retired_chapters(pilot, client, admin):
    gid, step = setup_route(client)
    original = options(client, gid, step)
    alternate = next(x for x in original["items"] if x["item_id"] != original["current"])
    doc = {"id": alternate["resource_id"]}
    selection = scope(gid, step, alternate)
    assert (
        compare(
            client, doc, {**selection, "preferred_version": alternate["material_version"] + 1}
        ).status_code
        == 409
    )
    ready = data(compare(client, doc, selection))
    try:
        with admin.begin() as db:
            db.execute(
                text("UPDATE resources SET library_managed=true WHERE code=:code"),
                {"code": doc["id"]},
            )
        assert all(i["resource_id"] != doc["id"] for i in options(client, gid, step)["items"])
        assert compare(client, doc, selection).status_code == 422
        with admin.begin() as db:
            db.execute(
                text(
                    "UPDATE resources SET status='withdrawn',library_managed=false WHERE code=:code"
                ),
                {"code": doc["id"]},
            )
        assert confirm(client, doc, selection, ready).status_code in {404, 422}
        assert compare(client, doc, {"goal_id": gid, "stage": 1}).status_code == 404
        assert all(
            i["resource_id"] != doc["id"]
            for i in data(client.get(node_url(gid, step) + "/materials"))["items"]
        )
        assert not options(client, gid, step)["history"]
    finally:
        with admin.begin() as db:
            db.execute(
                text(
                    "UPDATE resources SET status='published',library_managed=false WHERE code=:code"
                ),
                {"code": doc["id"]},
            )


def reserve(db, uid, task):
    db.execute(
        text("""
        WITH p AS (
            INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                    strategy,available_min,cap_min,scheduled_min)
            VALUES(:uid,DATE_TRUNC('week',current_date)::date+7,1,1,'sample','current','initial',60,48,12)
            RETURNING id,week_start)
        INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                                minutes,completed,locked,change,reason)
        SELECT :uid,p.id,t.id,t.title,ARRAY['月报学习'],p.week_start,720,12,false,true,'added','练习'
          FROM p,tasks t WHERE t.user_id=:uid AND t.public_id=:task
    """),
        {"uid": uid, "task": task},
    )


def test_switch_previews_calendar_and_preserves_node_and_note(pilot, client, admin):
    gid, step = setup_route(client, media_types=["reference"])
    before = step["material"]
    add(client, gid, step["node_id"], "先核对月份")
    with admin.begin() as db:
        reserve(db, pilot.id, step["task_id"])
    choices = options(client, gid, step)
    assert choices["current"] == "read-excel"
    use = next(i for i in choices["items"] if i["item_id"] == "io")
    doc = {"id": "pandas-start"}
    selection = scope(gid, step, use)
    lesson = f"{V2}/{gid}/lesson"
    old = data(client.get(lesson))
    preview = data(compare(client, doc, selection))
    assert preview["suggested_start"] == "io"
    impact = next(x for x in preview["requirements"] if x["topic_id"] == "py.read")
    assert "12 分钟（已锁定）" in impact["calendar"][0]
    assert "超过原安排的 12 分钟" in impact["schedule_warnings"]["io"]
    # Discard one preview, re-open the same stage. No write on either read.
    assert data(client.get(lesson)) == old and options(client, gid, step) == choices
    again = data(compare(client, doc, selection))
    assert again == preview
    saved = data(confirm(client, doc, selection, again), 201)
    assert saved["resource_id"] == "pandas-start"
    actual = data(client.get(lesson))
    assert actual["resume"]["material"]["item_id"] == "io"
    assert actual["resume"] == {**old["resume"], "material": actual["resume"]["material"]}
    assert actual["notes"] == old["notes"]
    assert actual["nodes"][1]["node_id"] == step["node_id"]
    assert actual["nodes"][1]["material"]["item_id"] == "io" and actual["nodes"][1]["bookmarked"]
    assert actual["nodes"][0] == old["nodes"][0]
    assert actual["route_version"] == 2
    history = options(client, gid, step)["history"]
    assert (
        len(history) == 1
        and before["title"] in history[0]["reason"]
        and use["title"] in history[0]["reason"]
    )
    assert "https:" not in str(history)
    assert confirm(client, doc, selection, preview).status_code == 409
    with admin.connect() as db:
        assert db.execute(
            text("SELECT minutes,locked FROM plan_entries WHERE user_id=:uid"), {"uid": pilot.id}
        ).one() == (12, True)
    with admin.begin() as db:
        configure(db, pilot.id, write=False)
    assert client.get(node_url(gid, step) + "/options").status_code == 409
    assert compare(client, doc, selection).status_code == 409
    assert data(client.get(f"{V2}/{gid}/route"))["nodes"][1]["material"]["item_id"] == "io"
