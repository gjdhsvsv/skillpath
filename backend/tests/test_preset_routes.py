"""Local intent rules and preset routes against the two bootstrapped Python packs."""

import pytest
from d07_fixture import isolated_database
from psycopg.types.json import Jsonb
from sqlalchemy import text
from test_goal_lifecycle import assess
from test_goals import API, DRAFTS, GOALS, PREVIEWS, check_error, data, headers, login
from test_library import book, chapter, private
from test_study import RECORDS, workspace

from app.catalog import Catalog
from app.goal_candidate import match_preset

MONTHLY = "excel-monthly"
EXTRAS = {
    "python-basics": "从零学习 Python",
    "python-fast": "我有编程基础，想快速入门 Python",
    "file-organize": "用 Python 批量整理与重命名文件",
    "sales-analysis": "用 Pandas 分析销售数据",
    "sales-chart": "用柱状图展示门店销售额",
    "html-tables": "从公开网页中提取表格",
    "public-api": "调用公开 API 整理数据",
}
DRAFT = DRAFTS + "/goal/choice"


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("我想用 Python 合并各门店的 Excel 月报，核对销售额", MONTHLY),
        ("学习 Python 基础语法", "python-basics"),
        ("没编程基础，想从零学 Python", "python-basics"),
        ("我没有编程经验，想学 Python", "python-basics"),
        ("用 Python 做数据分析", "sales-analysis"),
        ("用 pandas 分析门店销售数据", "sales-analysis"),
        ("我想统计各店的销售额", "sales-analysis"),
        ("快速上手 Python", "python-fast"),
        ("制作基础可视化图表", "sales-chart"),
        ("把每月销售数据画成折线图", None),
        ("分析销售数据后画饼图", None),
        ("用 Python 的折线展示门店销售额变化", None),
        ("想用饼状图做销售数据可视化", None),
        ("想学 Python", None),
        ("我想学 Java 语法", None),
        ("以前学过 Python，现在想用 Java 批量重命名文件", None),
        ("我会 Python，想用 C++ 分析销售数据", None),
        ("先前用 Python，现在用 JavaScript 调用公开 API", None),
        ("以前学过 Java，现在想用 Python 批量重命名文件。", "file-organize"),
        ("想用 Python 批量重命名 C 盘里的文件", "file-organize"),
        ("我会 Java，想快速上手 Python", "python-fast"),
        ("想学习销售技巧", None),
        ("不想合并 Excel 月报", None),
        ("调用公司内部 API", None),
    ],
)
def test_local_intent_needs_a_clear_task(description, expected):
    assert match_preset(description) == expected


@pytest.fixture
def settings():
    # Catalog changes in the compatibility and retirement cases must not leak
    # into another test, even when the cases run in a different order.
    with isolated_database() as isolated:
        yield isolated


@pytest.fixture
def admin(settings):
    assert settings.database.startswith("skillpath_test_d07_")
    engine = settings.engine(admin=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def learner(client, temporary_learner):
    login(client, temporary_learner.login())
    return temporary_learner.id


def presets(client):
    domains = data(client.get(API + "/domains"))
    assert all(not d["presets"] for d in domains if d["id"] != "python")
    return next(d["presets"] for d in domains if d["id"] == "python")


def test_admin_rejects_cross_domain_prerequisites_before_publication(
    client, temporary_learner, admin
):
    with admin.begin() as db:
        db.execute(
            text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": temporary_learner.id}
        )
    login(client, temporary_learner.login())
    path = API + "/admin/knowledge"
    before = data(client.get(path))
    original = presets(client)
    assert len(original) == 8
    body = {"template_id": "python-basics", "title": "入门练习"}
    goal = data(client.post(GOALS, json=body, headers=headers()), 201)
    preview_url = f"{GOALS}/{goal['id']}/route-previews"
    version = {"goal_version": goal["version"]}
    shown = data(client.post(preview_url, json=version))
    edge = {"source": "java.loop", "target": "py.loop"}
    batch = {
        "version": before["version"],
        "domains": [{"code": "java", "title": "Java"}],
        "topics": [
            {
                "code": "java.loop",
                "name": "Java 循环",
                "description": "遍历数组",
                "domain_id": "java",
                "minutes": 15,
                "difficulty": 2,
            }
        ],
        "edges": [{**edge, "kind": kind} for kind in ("related", "shared")],
    }
    revision = data(client.post(path + "/previews", json=batch))["input_revision"]
    invalid = {**batch, "edges": [*batch["edges"], {**edge, "kind": "required"}]}
    for response in (
        client.post(path + "/previews", json=invalid),
        client.post(
            path + "/decisions",
            json={"batch": invalid, "input_revision": revision},
            headers=headers(),
        ),
    ):
        check_error(response, 422, "INVALID_REFERENCE")
        assert "关系第 3 行" in response.json()["error"]["message"]
    assert data(client.get(path)) == before
    assert presets(client) == original
    published = data(
        client.post(
            path + "/decisions",
            json={"batch": batch, "input_revision": revision},
            headers=headers(),
        )
    )
    assert all(link in published["edges"] for link in batch["edges"])
    assert presets(client) == original
    assert data(client.post(preview_url, json=version)) == shown


def test_presets_match_sentences_and_include_required_topics(client, learner, admin):
    base = Catalog.load()
    extension = base.additions()
    templates = {t.code: t for t in [*base.goals, *extension.goals]}
    unpublished = [resource.code for resource in extension.resources]
    assert len(unpublished) == 5
    with admin.connect() as db:
        statuses = db.scalars(
            text("SELECT status FROM resources WHERE code=ANY(:codes)"), {"codes": unpublished}
        ).all()
    assert statuses == ["preview"] * len(unpublished)
    options = presets(client)
    assert [item["id"] for item in options] == [MONTHLY, *EXTRAS]
    for item in options:
        code = item["id"]
        template = templates[code]
        assert (item["title"], item["criteria"]) == (template.title, template.criteria)
        assert item["topic_ids"] == [t for stage in template.stages for t in stage.topics]
        direct = data(client.post(PREVIEWS, json={"template_id": code}))
        description = EXTRAS.get(code, "用 Python 合并月报")
        sentence = data(client.post(PREVIEWS, json={"description": description}))
        assert direct == sentence
        assert direct["goal"]["template_id"] == code
        assert direct["goal"]["criteria"] == item["criteria"]
        plan = direct["plan"]
        assert bool(plan["gaps"]) == (code != MONTHLY)
        for stage, expected in zip(plan["stages"], template.stages, strict=True):
            assert (stage["title"], stage["milestone"]) == (expected.title, expected.milestone)
            assert [s["topic_id"] for s in stage["steps"]] == expected.topics
            for step in stage["steps"]:
                if step["material"]:
                    assert step["material"]["resource_id"] not in unpublished
    for conflict in (
        "想用折线图展示销售额",
        "分析门店销售数据并绘制饼图",
        "以前学过 Python，现在想用 Java 批量重命名文件",
    ):
        shown = data(client.post(PREVIEWS, json={"description": conflict}))
        assert shown["missing"] and shown["plan"] is None and shown["goal"]["template_id"] is None
        check_error(
            client.post(GOALS, json={"title": conflict}, headers=headers()),
            422,
            "VALIDATION_FAILED",
        )


def test_starting_points_are_scoped_and_cannot_skip_the_final_exercise(client, learner):
    python = next(d for d in data(client.get(API + "/domains")) if d["id"] == "python")
    foundations = ["py.run", "py.values", "py.text", "py.lists", "py.branch", "py.loop"]
    assert {item["id"] for item in python["starting_points"]} == {
        *foundations,
        "py.files",
        "py.read",
        "py.dict",
    }
    request = {"template_id": "python-basics", "known_topic_ids": foundations}
    shown = data(client.post(PREVIEWS, json=request))
    assert shown["goal"]["options"]["target_topic_ids"] == []
    steps = [s for stage in shown["plan"]["stages"] for s in stage["steps"]]
    assert [step["topic_id"] for step in steps] == ["py.loop"]
    assert shown["plan"]["gaps"]
    created = data(
        client.post(GOALS, json={**request, "title": shown["goal"]["title"]}, headers=headers()),
        201,
    )
    assert created["options"] == shown["goal"]["options"]
    path = f"{GOALS}/{created['id']}/route-previews"
    assert data(client.post(path, json={"goal_version": created["version"]})) == shown
    fast = {"template_id": "python-fast", "known_topic_ids": ["py.loop"]}
    preview = data(client.post(PREVIEWS, json=fast))
    remaining = [s["topic_id"] for stage in preview["plan"]["stages"] for s in stage["steps"]]
    assert "py.loop" not in remaining and "py.errors" in remaining
    assessment = {"level": "applied", "reason": "已能独立遍历列表", "progress_version": 0}
    data(
        client.post(
            API + "/knowledge/topics/py.loop/assessments", json=assessment, headers=headers()
        ),
        201,
    )
    assert data(client.post(path, json={"goal_version": created["version"]})) == shown
    for invalid in ("py.function", "py.errors", "py.files"):
        check_error(
            client.post(PREVIEWS, json={**fast, "known_topic_ids": [invalid]}),
            422,
            "INVALID_REFERENCE",
        )


@pytest.mark.parametrize(
    "selection",
    [
        pytest.param({"template_id": MONTHLY}, id="monthly"),
        pytest.param(
            {"target_topic_ids": ["py.read"], "criteria": "独立读入一份表格"}, id="manual"
        ),
    ],
)
def test_review_conflict_overrides_saved_starting_point(client, learner, selection):
    activity = {
        "local_day": workspace(client)["week_start"],
        "title": "定位门店工作簿",
        "topic_ids": ["py.files"],
        "origin_key": "file-practice",
    }
    record = data(client.post(RECORDS, json=activity, headers=headers()), 201)
    refs = [record["id"]]
    high = data(assess(client, "applied", 0, evidence_refs=refs, review_requested=True), 201)
    assert high["review_requested"] and not high["needs_review"]

    body = {**selection, "title": "门店报表练习", "known_topic_ids": ["py.files"]}
    original = data(client.post(PREVIEWS, json=body))
    assert high["name"] in original["plan"]["stages"][0]["skipped"]
    previous = data(client.post(GOALS, json=body, headers=headers()), 201)
    old_url = f"{GOALS}/{previous['id']}"
    revision = {"input_revision": original["input_revision"]}
    saved = data(client.post(old_url + "/routes", json=revision, headers=headers()), 201)
    assert saved["stages"][0]["steps"][0]["topic_id"] == "py.read"

    pending = data(
        client.post(GOALS, json={**body, "title": "下月报表练习"}, headers=headers()), 201
    )
    url = f"{GOALS}/{pending['id']}"

    def replan(**options):
        query = {"goal_version": pending["version"], **options}
        return data(client.post(url + "/route-previews", json=query))

    before = replan()
    assert high["name"] in before["plan"]["stages"][0]["skipped"]
    assert high["name"] in replan(reuse_confirmed=False)["plan"]["stages"][0]["skipped"]
    data(
        client.patch(
            f"{RECORDS}/{record['id']}",
            json={"feeling": "有些困难"},
            headers=headers(match=record["etag"]),
        )
    )
    conflict = data(client.get(API + "/knowledge/topics/py.files"))
    assert conflict["level"] == "applied" and conflict["needs_review"]
    assert data(client.post(PREVIEWS, json=body))["plan"] == replan()["plan"]
    for reuse in (True, False):
        updated = replan(reuse_confirmed=reuse)
        assert updated["input_revision"] != before["input_revision"]
        assert updated["goal"]["options"]["known_topic_ids"] == ["py.files"]
        first = updated["plan"]["stages"][0]
        assert high["name"] not in first["skipped"]
        assert [s["topic_id"] for s in first["steps"]] == ["py.files", "py.read"]
        assert "复核" in first["steps"][0]["reason"]
        assert ["py.files", "py.read"] in updated["plan"]["dependencies"]
    stale = {"input_revision": before["input_revision"]}
    check_error(client.post(url + "/routes", json=stale, headers=headers()), 409, "PLAN_STALE")
    assert data(client.get(url)) == pending
    assert data(client.get(old_url + "/route")) == saved
    fixed = data(
        assess(
            client,
            "applied",
            conflict["progress_version"],
            evidence_refs=refs,
            confirm_conflict=True,
        ),
        201,
    )
    assert not fixed["needs_review"]
    assert high["name"] in replan(reuse_confirmed=False)["plan"]["stages"][0]["skipped"]
    assert data(client.get(old_url + "/route")) == saved


def test_legacy_draft_when_optional_templates_are_absent(client, learner, admin):
    # Simulate the legacy template table only in this test's disposable database.
    assert [item["id"] for item in presets(client)] == [MONTHLY, *EXTRAS]
    with admin.begin() as db:
        db.execute(
            text("DELETE FROM goal_templates WHERE code=ANY(:codes)"), {"codes": list(EXTRAS)}
        )
        db.execute(
            text("""
            INSERT INTO edit_drafts(user_id,kind,draft_key,content)
            VALUES (:uid,'goal','choice',:content)
        """),
            {"uid": learner, "content": Jsonb({"mode": "preset", "title": "保留原题"})},
        )
    assert [item["id"] for item in presets(client)] == [MONTHLY]
    old = data(client.get(DRAFT))
    assert old["content"]["template_id"] == MONTHLY
    assert old["content"]["title"] == "保留原题"
    missing = data(client.post(PREVIEWS, json={"description": EXTRAS["sales-analysis"]}))
    assert missing["missing"] and missing["plan"] is None and not missing["goal"]["template_id"]
    stale = {"template_id": "sales-analysis"}
    check_error(client.post(PREVIEWS, json=stale), 422, "INVALID_REFERENCE")
    monthly = data(client.post(PREVIEWS, json={"description": "用 Python 合并 Excel 月报"}))
    assert monthly["goal"]["template_id"] == MONTHLY
    assert len(monthly["plan"]["stages"]) == 4
    body = {
        "template_id": old["content"]["template_id"],
        "title": old["content"]["title"],
        "source_ref": old["source_ref"],
        "source_version": old["source_version"],
    }
    created = data(client.post(GOALS, json=body, headers=headers()), 201)
    assert (created["template_id"], created["title"]) == (MONTHLY, "保留原题")


def test_sentence_draft_resolves_only_when_the_task_is_clear(client, learner):
    description = "想用 Python 做数据分析"
    content = {"mode": "sentence", "description": description}
    draft = data(client.put(DRAFT, json={"content": content}, headers=headers(create=True)), 201)
    assert draft["content"]["template_id"] is None
    shown = data(client.post(PREVIEWS, json={"description": description}))
    source = {"source_ref": draft["source_ref"], "source_version": draft["source_version"]}
    vague = client.post(GOALS, json={**source, "title": "想学 Python"}, headers=headers())
    check_error(vague, 422, "VALIDATION_FAILED")
    created = data(
        client.post(GOALS, json={**source, "title": description}, headers=headers()), 201
    )
    assert created["template_id"] == shown["goal"]["template_id"] == "sales-analysis"
    assert created["criteria"] == shown["goal"]["criteria"]


def test_local_suggestion_can_be_renamed_or_explicitly_detached(client, learner):
    description = "调用公开 API 整理数据"
    initial = {"mode": "sentence", "description": description}
    saved = client.put(DRAFT, json={"content": initial}, headers=headers(create=True))
    data(saved, 201)
    shown = data(client.post(PREVIEWS, json={"description": description}))
    assert shown["goal"]["template_id"] == "public-api"
    edited = {
        "template_id": shown["goal"]["template_id"],
        "title": "整理 JSON 中的客户编号",
        "criteria": shown["goal"]["criteria"],
    }
    updated = data(
        client.put(
            DRAFT,
            json={"content": {**initial, "mode": "preset", **edited}},
            headers=headers(match=saved.headers["etag"]),
        )
    )
    assert data(client.get(DRAFT))["content"]["template_id"] == "public-api"
    preview = data(client.post(PREVIEWS, json=edited))
    assert preview["goal"]["title"] == edited["title"]
    assert preview["plan"] == shown["plan"]
    source = {"source_ref": updated["source_ref"], "source_version": updated["source_version"]}
    created = data(client.post(GOALS, json={**edited, **source}, headers=headers()), 201)
    assert all(created[key] == value for key, value in edited.items())
    detached = {"template_id": None, "title": description, "criteria": edited["criteria"]}
    unbound = data(client.post(PREVIEWS, json=detached))
    assert unbound["missing"] and not unbound["goal"]["template_id"]
    custom = data(client.post(PREVIEWS, json={**detached, "target_topic_ids": ["py.read"]}))
    assert custom["plan"] and custom["goal"]["template_id"] is None
    conflict = {**edited, "title": "以前学过 Python，现在想用 Java 调用公开 API"}
    check_error(client.post(PREVIEWS, json=conflict), 422, "INVALID_REFERENCE")


def test_preset_draft_to_saved_route_uses_the_same_scope(client, learner):
    form = {"template_id": "sales-analysis", "title": "本店销售", "known_topic_ids": ["py.files"]}
    saved = data(client.put(DRAFT, json={"content": form}, headers=headers(create=True)), 201)
    assert data(client.get(DRAFT))["content"]["template_id"] == form["template_id"]
    shown = data(client.post(PREVIEWS, json=form))
    stages = shown["plan"]["stages"]
    assert [s["topic_id"] for s in stages[0]["steps"]] == ["py.read"]
    assert stages[0]["steps"][0]["material"] and shown["plan"]["gaps"]
    missing = [s["topic_id"] for stage in stages for s in stage["steps"] if not s["material"]]
    assert missing == ["py.numeric", "py.missing", "py.mask", "py.conditions", "py.group"]
    body = {**form, "source_ref": saved["source_ref"], "source_version": saved["source_version"]}
    wrong = client.post(GOALS, json={**body, "template_id": MONTHLY}, headers=headers())
    check_error(wrong, 409, "SOURCE_CHANGED")
    assert data(client.get(DRAFT)) == saved
    goal = data(client.post(GOALS, json=body, headers=headers()), 201)
    assert client.get(DRAFT).status_code == 404
    url = f"{GOALS}/{goal['id']}"
    assert data(client.get(url)) == goal
    assert all(goal[k] == v for k, v in shown["goal"].items())
    graph = data(client.get(API + "/knowledge/graph", params={"goal_id": goal["id"]}))
    assert {node["id"] for node in graph["nodes"]} == {"py.files", "py.read", *missing}
    options = {"goal_version": goal["version"]}
    recalculated = data(client.post(url + "/route-previews", json=options))
    assert recalculated == shown
    request = {"scene": "stage", "goal_id": goal["id"]}
    recommended = data(client.post(API + "/recommendations", json=request, headers=headers()))
    assert [s["title"] for s in recommended["items"]] == [s["title"] for s in stages]
    assert recommended["gaps"] == shown["plan"]["gaps"]
    revision = {"input_revision": shown["input_revision"]}
    check_error(client.post(url + "/routes", json=revision, headers=headers()), 409, "MATERIAL_GAP")
    assert data(client.get(url))["state"] == "pending"
    assert client.get(url + "/route").status_code == 404

    # Supply practice only for the test learner. The public additions stay in preview.
    supplement = book(*(chapter(f"销售练习 {i}", code) for i, code in enumerate(missing, 1)))
    resource = private(client, {**supplement, "title": "我的销售练习册"})
    ready = data(client.post(url + "/route-previews", json=options))
    assert not ready["plan"]["gaps"] and ready["input_revision"] != shown["input_revision"]
    check_error(client.post(url + "/routes", json=revision, headers=headers()), 409, "PLAN_STALE")
    revision = {"input_revision": ready["input_revision"]}
    route = data(client.post(url + "/routes", json=revision, headers=headers()), 201)
    assert data(client.get(url + "/route")) == route
    steps = [step for stage in route["stages"] for step in stage["steps"]]
    assert [s["topic_id"] for s in steps] == ["py.read", *missing]
    assert {s["material"]["resource_id"] for s in steps[1:]} == {resource["id"]}


def test_preset_rejects_unrelated_references_before_writing(client, learner):
    for change in (
        {"template_id": "unlisted"},
        {"domain_id": "java"},
        {"known_topic_ids": ["py.dict"]},
        {"target_topic_ids": ["py.read"]},
        {"required_level": "understood"},
        {"selected_resources": {"99": "python"}},
        {"selected_resources": {"1": "python-tutorial"}},
        {"selected_resources": {"1": "gone"}},
    ):
        form = {"template_id": "python-basics", "title": "入门", "criteria": "独立练习", **change}
        assert client.post(PREVIEWS, json=form).status_code == 422
        assert client.post(GOALS, json=form, headers=headers()).status_code == 422
        check_error(
            client.put(DRAFT, json={"content": form}, headers=headers(create=True)),
            422,
            "INVALID_REFERENCE",
        )
    assert data(client.get(GOALS)) == []
    assert client.get(DRAFT).status_code == 404


def test_retired_or_foreign_prerequisite_invalidates_only_affected_preset(client, learner, admin):
    # The extra prerequisite is not listed in the template's own stage JSON.
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO learning_domains(code,title) VALUES ('test-java','Java');
            INSERT INTO topics(code,name,description,minutes,difficulty,domain_id) VALUES
                ('test.parent','函数前置','隔离测试',10,1,'python');
            INSERT INTO topic_edges(from_code,to_code,kind) VALUES
                ('test.parent','py.function','required'),
                ('py.read','test.parent','required')
        """)
        )
    form = {"template_id": "python-fast", "title": "快速上手"}
    scope = next(p["topic_ids"] for p in presets(client) if p["id"] == "python-fast")
    assert scope.index("py.files") < scope.index("py.read") < scope.index("test.parent")
    assert scope.index("test.parent") < scope.index("py.function")
    stages = data(client.post(PREVIEWS, json=form))["plan"]["stages"]
    assert [s["topic_id"] for stage in stages for s in stage["steps"]] == scope
    draft = data(client.put(DRAFT, json={"content": form}, headers=headers(create=True)), 201)
    goal = data(client.post(GOALS, json=form, headers=headers()), 201)
    path = f"{GOALS}/{goal['id']}/route-previews"
    for domain, active in (("test-java", True), ("python", False)):
        with admin.begin() as db:
            db.execute(
                text("UPDATE topics SET domain_id=:domain,active=:active WHERE code='test.parent'"),
                {"domain": domain, "active": active},
            )
        ids = {item["id"] for item in presets(client)}
        assert "python-fast" not in ids and {MONTHLY, "python-basics"} <= ids
        check_error(client.post(PREVIEWS, json=form), 422, "INVALID_REFERENCE")
        check_error(
            client.post(path, json={"goal_version": goal["version"]}), 422, "INVALID_REFERENCE"
        )
        body = {
            **form,
            "source_ref": draft["source_ref"],
            "source_version": draft["source_version"],
        }
        check_error(client.post(GOALS, json=body, headers=headers()), 422, "INVALID_REFERENCE")
        assert data(client.get(DRAFT)) == draft
