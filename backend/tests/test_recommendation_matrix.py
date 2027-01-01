"""R01–R20. Replay annotated synthetic inputs against the local rule APIs, without AI.

The JSON describes the goals, catalog, allowed answers and gaps independently of the
ranking code. Only D07's disposable database is used, including for publication changes.
"""

import json
import secrets
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import Learner
from d07_fixture import isolated_database
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_library import book, chapter, private
from test_study import API, RECOMMENDATIONS, data, error, fragment, login, post, start, workspace

from app.config import Settings
from app.main import create_app
from app.seed import create_learner

SOURCE = Path(__file__).resolve().parents[2] / "data/test/recommendation-matrix.json"
MATRIX = json.loads(SOURCE.read_text(encoding="utf-8"))
CASES = [(pair["goal"], case) for pair in MATRIX["pairs"] for case in pair["cases"]]
GOALS = f"{API}/goals"
SWITCH = f"{API}/library/recommendations"


def seed_matrix(db):
    db.execute(
        text("""
        INSERT INTO topics(code,name,description,minutes,difficulty,domain_id)
        VALUES (:code,:name,:name,12,2,'python')
    """),
        [{"code": code, "name": name} for code, name in MATRIX["topics"].items()],
    )
    db.execute(
        text("INSERT INTO topic_edges(from_code,to_code,kind) VALUES (:a,:b,'required')"),
        [{"a": a, "b": b} for a, b in MATRIX["required_edges"]],
    )
    for resource in MATRIX["materials"]:
        db.execute(
            text("""
            INSERT INTO resources(code,title,kind,language,cost,currency,difficulty,
                                  source,status,library_managed,checked_on,minutes)
            VALUES (:id,:title,:kind,:language,:cost,'CNY',:difficulty,
                    '本地合成目录','published',true,:checked,:minutes)
        """),
            {
                **resource,
                "language": resource.get("language", "zh-CN"),
                "cost": resource.get("cost", 0),
                "difficulty": resource.get("difficulty", 2),
                "checked": MATRIX["checked_on"] if resource.get("verified", True) else None,
                "minutes": sum(i.get("minutes", 12) for i in resource["items"]),
            },
        )
        for n, item in enumerate(resource["items"], 1):
            title = MATRIX["topics"].get(item["topic"], item["topic"])
            values = {
                "id": resource["id"],
                "item": f"{resource['id']}.{n}",
                "topic": item["topic"],
                "title": title,
                "n": n,
                "location": f"第 {n} 节",
                "minutes": item.get("minutes", 12),
                "device": item.get("device", "any"),
                "coverage": item.get("coverage", "practice"),
                "guidance": f"用示例说明{title}。"
                if item.get("coverage") == "concept"
                else f"独立完成{title}并核对结果。",
            }
            db.execute(
                text("""
                INSERT INTO resource_items(code,resource_code,title,position,location,minutes,device)
                VALUES (:item,:id,:title,:n,:location,:minutes,:device)
            """),
                values,
            )
            db.execute(
                text("""
                INSERT INTO item_topics(item_code,topic_code,coverage,guidance)
                VALUES (:item,:topic,:coverage,:guidance)
            """),
                values,
            )


@pytest.fixture(scope="module")
def sandbox():
    with isolated_database() as settings:
        engine = settings.engine(admin=True)
        try:
            with engine.begin() as db:
                seed_matrix(db)
            yield settings, engine
        finally:
            engine.dispose()


def sign_in(client, engine):
    name, password = "mx_" + uuid4().hex[:12], secrets.token_urlsafe(24)
    with engine.begin() as db:
        uid = create_learner(db, name, password)
    login(client, Learner(uid, name, password))


@pytest.fixture
def matrix_client(sandbox, monkeypatch):
    settings, engine = sandbox
    monkeypatch.setattr(Settings, "goal_provider", lambda self: None)
    with TestClient(create_app(settings), base_url=settings.origin) as client:
        client.headers.update({"Origin": settings.origin, "X-SkillPath-Client": "web"})
        sign_in(client, engine)
        yield client


@contextmanager
def unavailable(engine, code):
    if not code:
        yield
        return

    def set_status(status):
        with engine.begin() as db:
            assert (
                db.execute(
                    text("""
                UPDATE resources SET status=:status,version=version+1
                WHERE code=:code AND code LIKE 'mx.%' AND owner_id IS NULL
            """),
                    {"code": code, "status": status},
                ).rowcount
                == 1
            )

    set_status("withdrawn")
    try:
        yield
    finally:
        set_status("published")


def create_goal(client, **fields):
    body = {"title": "合成练习", "kind": "skill", "criteria": "按给定样例核对结果", **fields}
    return data(post(client, GOALS, body), 201)


def preview(client, goal, **options):
    return data(
        post(
            client,
            f"{GOALS}/{goal['id']}/route-previews",
            {"goal_version": goal["version"], **options},
        )
    )


def check_plan(client, goal, case):
    proposal = preview(client, goal)
    plan = proposal["plan"]
    stages = plan["stages"]
    result = data(post(client, RECOMMENDATIONS, {"scene": "stage", "goal_id": goal["id"]}))
    assert result["items"] == [{k: v for k, v in stage.items() if k != "steps"} for stage in stages]
    assert result["gaps"] == plan["gaps"]
    steps = [step for stage in stages for step in stage["steps"]]
    assert sorted(s["topic_id"] for s in steps) == sorted(case["required"])
    missing = case.get("missing", [])
    assert [s["topic_id"] for s in steps if s["material"] is None] == missing
    assert len(plan["gaps"]) == len(missing)
    for topic in missing:
        assert any(MATRIX["topics"][topic] in gap for gap in plan["gaps"])
    picks = [p for stage in stages for p in [stage["primary"], *stage["alternatives"]] if p]
    materials = [s["material"] for s in steps if s["material"]]
    seen = {m["resource_id"] for m in materials + picks}
    assert seen.isdisjoint(case["forbid"])
    assert seen <= set(case["accept"])
    assert all(m["location"] and m["url"] is None for m in materials)
    assert all(s["completion_rule"] and s["minutes"] > 0 for s in steps)
    if "primary" in case:
        assert stages[0]["primary"]["resource_id"] == case["primary"]
    if "alternative" in case:
        unpinned = preview(client, goal, selected_resources={})
        assert unpinned["plan"]["stages"][0]["primary"]["resource_id"] == case["alternative"]
    response = post(
        client, f"{GOALS}/{goal['id']}/routes", {"input_revision": proposal["input_revision"]}
    )
    if missing:
        error(response, 409, "MATERIAL_GAP")
        assert not workspace(client)["tasks"]
        return
    saved = data(response, 201)
    assert all(s["primary"] for s in stages)
    assert [s["material"] for group in saved["stages"] for s in group["steps"]] == [
        s["material"] for s in steps
    ]


def support(client, task_id, category):
    session = start(client, task_id)
    difficulty = data(
        post(client, f"{API}/difficulties", {"category": category, "session_id": session["id"]}),
        201,
    )
    return data(client.get(f"{API}/library/support", params={"difficulty_id": difficulty["id"]}))[
        "items"
    ]


def check_switch(client, goal_id, case, tasks):
    selection = {"goal_id": goal_id, "stage": 1}
    recommendations = data(post(client, SWITCH, selection))
    resources = [card["code"] for card in recommendations["items"]]
    assert resources[0] == case["primary"]
    assert set(resources) == set(case["accept"])
    response = post(client, f"{API}/resources/{case['switch']}/replacement-previews", selection)
    if case["switch"] in case["forbid"]:
        error(response, 422, "INVALID_REFERENCE")
    else:
        assert data(response)["suggested_start"]
    assert {
        item["resource_id"] for item in support(client, tasks[0]["task_id"], "knowledge")
    } == set(case["accept"])


def check_continuity(client, goal_id, case):
    selection = {"goal_id": goal_id, "stage": 1}
    recommendations = data(post(client, SWITCH, selection))
    withdrawn = bool(case.get("withdraw_after"))
    assert recommendations["current"]["code"] == case["primary"]
    assert recommendations["current"]["status"] == ("withdrawn" if withdrawn else "published")
    assert {card["code"] for card in recommendations["items"]} == (
        set(case["accept"]) - {case.get("withdraw_after")}
    )
    path = f"{API}/resources/{case['alternative']}"
    compare = data(post(client, f"{path}/replacement-previews", selection))
    assert compare["suggested_start"] == "mx.better.1"
    assert compare["gaps"] == [MATRIX["topics"][t] for t in case["after_gaps"]]
    assert bool(compare["blocked"]) == withdrawn
    if withdrawn:
        assert compare["uncovered"][0]["supplement"] is None
        error(
            post(
                client,
                f"{path}/replacements",
                {
                    **selection,
                    "start_item_id": compare["suggested_start"],
                    "input_revision": compare["input_revision"],
                },
            ),
            409,
            "STATE_CONFLICT",
        )
    saved = data(client.get(f"{GOALS}/{goal_id}/route"))
    for step in saved["stages"][0]["steps"]:
        if withdrawn:
            assert step["material"] is None and "不可用" in step["reason"]
        else:
            assert step["material"]["resource_id"] == case["primary"]
    assert bool(workspace(client)["tasks"]) != withdrawn


def test_matrix_pairs_are_complete():
    assert [c["id"] for _, c in CASES] == [f"R{i:02}" for i in range(1, 21)]
    for n, pair in enumerate(MATRIX["pairs"], 1):
        assert pair["profile"].startswith(f"P{n:02}")
        first, second = pair["cases"]
        # Assert that the paired inputs (not their expected answers) vary along one axis.
        axes = (
            "hard",
            "soft",
            "confirmed",
            "targets",
            "fragment",
            "difficulty",
            "withdraw_before",
            "withdraw_after",
        )
        assert sum(first.get(k) != second.get(k) for k in axes) == 1


@pytest.mark.parametrize("base,case", CASES, ids=[c["id"] for _, c in CASES])
def test_rule_matrix(matrix_client, sandbox, base, case):
    client = matrix_client
    _, engine = sandbox
    fields = {**base, **case["hard"], **case["soft"]}
    if "targets" in case:
        fields["target_topic_ids"] = case["targets"]
    for topic in case.get("confirmed", []):
        data(
            post(
                client,
                f"{API}/knowledge/topics/{topic}/assessments",
                {"level": "applied", "progress_version": 0, "reason": "已独立完成对应练习"},
            ),
            201,
        )
    with unavailable(engine, case.get("withdraw_before")):
        goal = create_goal(client, **fields)
        check_plan(client, goal, case)
        if case.get("missing"):
            return
        tasks = workspace(client)["tasks"]
        assert tasks and all(
            goal["id"] in t["goal_ids"] and t["material"]["resource_id"] in case["accept"]
            for t in tasks
        )
        if "ready" in case:
            assert [t["topic_id"] for t in tasks] == case["ready"]
        if "fragment" in case:
            result = fragment(client, goal_id=goal["id"], **case["fragment"])
            assert not result["gaps"]
            assert sorted(i["topic_id"] for i in result["items"]) == sorted(case["immediate"])
            for item in result["items"]:
                assert item["device"] in ("any", case["fragment"]["device"])
                assert item["estimated_min"] <= case["fragment"]["available_min"]
                assert item["scope_kind"] == "task"
        if "difficulty" in case:
            items = support(client, tasks[0]["task_id"], case["difficulty"])
            assert {i["resource_id"] for i in items} == {"mx.explain", "mx.exercise"}
            assert items[0]["resource_id"] == case["support"]
        if "switch" in case:
            check_switch(client, goal["id"], case, tasks)
        if "alternative" in case:
            with unavailable(engine, case.get("withdraw_after")):
                check_continuity(client, goal["id"], case)


def ranked(client, goal, **options):
    stage = preview(client, goal, **options)["plan"]["stages"][0]
    return [pick["resource_id"] for pick in [stage["primary"], *stage["alternatives"]] if pick]


def test_excluded_video_cannot_replace_a_missing_supplement(matrix_client, sandbox):
    client = matrix_client
    goal = create_goal(
        client,
        target_topic_ids=["mx.start", "mx.read"],
        language="zh-CN",
        media_types=["video"],
        excluded_media_types=["video"],
        selected_resources={"1": "mx.zh"},
    )
    proposal = preview(client, goal)
    steps = proposal["plan"]["stages"][0]["steps"]
    assert [s["material"]["resource_id"] for s in steps] == ["mx.zh", "mx.book"]
    data(
        post(
            client, f"{GOALS}/{goal['id']}/routes", {"input_revision": proposal["input_revision"]}
        ),
        201,
    )
    choice = {"goal_id": goal["id"], "stage": 1}
    with unavailable(sandbox[1], "mx.book"):
        result = data(post(client, f"{API}/resources/mx.zh/replacement-previews", choice))
        assert result["gaps"] == ["理解示例"] and result["blocked"]
        assert result["uncovered"][0]["supplement"] is None
        assert [r["code"] for r in result["items"]] == ["mx.zh"]
        assert [t["topic_id"] for t in workspace(client)["tasks"]] == ["mx.start"]


def test_owner_only_book_changes_ranking_and_is_not_a_public_fallback(matrix_client, sandbox):
    client = matrix_client
    fields = {"target_topic_ids": ["mx.private"], "media_types": ["book"]}
    owner = create_goal(client, **fields)
    assert ranked(client, owner) == ["mx.a-public"]
    own = private(client, book(chapter("切片练习", "mx.private", minutes=12)))
    assert ranked(client, owner) == [own["id"], "mx.a-public"]
    assert ranked(client, owner, media_types=["video"]) == ["mx.a-public", own["id"]]
    result = preview(client, owner)
    data(
        post(client, f"{GOALS}/{owner['id']}/routes", {"input_revision": result["input_revision"]}),
        201,
    )
    assert workspace(client)["tasks"][0]["material"]["resource_id"] == own["id"]
    sign_in(client, sandbox[1])
    other = create_goal(client, **fields)
    assert ranked(client, other) == ["mx.a-public"]
    assert client.get(f"{API}/resources/{own['id']}").status_code == 404
    forbidden = {"excluded_media_types": ["video"]}
    assert preview(client, other, **forbidden)["plan"]["gaps"]
    error(
        post(
            client,
            f"{GOALS}/{other['id']}/route-previews",
            {
                "goal_version": other["version"],
                **forbidden,
                "selected_resources": {"1": "mx.a-public"},
            },
        ),
        422,
        "INVALID_REFERENCE",
    )


def test_feedback_changes_public_tie_only_with_threshold_and_consent(matrix_client, sandbox):
    client = matrix_client
    _, engine = sandbox
    goal = create_goal(client, target_topic_ids=["mx.vote"])
    normal = ["mx.vote-a", "mx.vote-b"]
    current = create_goal(
        client, target_topic_ids=["mx.vote"], selected_resources={"1": "mx.vote-c"}
    )
    revision = preview(client, current)["input_revision"]
    data(post(client, f"{GOALS}/{current['id']}/routes", {"input_revision": revision}), 201)

    def check_rank(order):
        assert ranked(client, goal) == [*order, "mx.vote-c"]
        choices = data(post(client, SWITCH, {"goal_id": current["id"], "stage": 1}))
        assert [r["code"] for r in choices["items"]] == ["mx.vote-c", *order]

    # Identical materials. Only the second has positive feedback from five distinct readers.
    with engine.begin() as db:
        assert db.scalar(text("SELECT group_minimum FROM catalog_revision")) is None
        for n in range(5):
            db.execute(
                text("""
                WITH learner AS (
                    INSERT INTO users(username,password_hash,allow_group_stats)
                    VALUES (:name,'synthetic-no-login',:consent) RETURNING id
                )
                INSERT INTO study_records(user_id,local_day,origin_key,occurred_at,title,
                    feeling,source,item_code,origin_tag)
                SELECT id,DATE '2026-12-21',:key,'2026-12-21 08:00:00+08','数字格式练习',
                    '基本理解','manual','mx.vote-b.1',:key FROM learner
            """),
                {"name": f"matrix_vote_{n}", "key": uuid4().hex, "consent": True},
            )
    try:
        check_rank(normal)
        with engine.begin() as db:
            db.execute(text("UPDATE catalog_revision SET group_minimum=5"))
        for consent, expected in ((False, normal), (True, normal[::-1]), (False, normal)):
            with engine.begin() as db:
                db.execute(
                    text("UPDATE users SET allow_group_stats=:yes WHERE username='matrix_vote_4'"),
                    {"yes": consent},
                )
            check_rank(expected)
            assert preview(client, goal, excluded_media_types=["book"])["plan"]["gaps"]
    finally:
        with engine.begin() as db:
            db.execute(text("UPDATE catalog_revision SET group_minimum=NULL"))
