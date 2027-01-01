"""D08 / AC-09. Follow the same references across publication, correction and retirement."""

import conftest
import pytest
import test_library as library
import test_services as service
from d07_fixture import isolated_database
from sqlalchemy import text
from test_goal_lifecycle import KNOW, confirm, preview
from test_study import API, RECORDS, data, error, finish, headers, login, post, race, start

# Use the existing authenticated clients, temporary users and synthetic service worker.
offline = service.offline
ready = service.ready
operator = service.operator
other_user = conftest.temporary_learner
other = conftest.client
CATALOG = API + "/admin/knowledge"
PREVIEW = CATALOG + "/previews"
PUBLISH = CATALOG + "/decisions"


@pytest.fixture(scope="module")
def settings():
    with isolated_database() as isolated:
        yield isolated


@pytest.fixture(scope="module")
def admin(settings):
    # Both conftest.client and the user/worker fixtures must stay in the disposable DB.
    assert settings.database.startswith("skillpath_test_d07_")
    engine = settings.engine(admin=True)
    try:
        yield engine
    finally:
        engine.dispose()


def reviewed(client, version, **changes):
    batch = {"version": version, **changes}
    draft = data(client.post(PREVIEW, json=batch))
    return {"batch": batch, "input_revision": draft["input_revision"]}


def requires(source, target):
    return {"source": source, "target": target, "kind": "required"}


def test_d08_correct_merge_retire_and_retrace_learner_records(client, operator, other, other_user):
    login(other, other_user)
    names = [
        "迭代基础",
        "遍历数组",
        "遍历集合",
        "循环结构",
        "类型",
        "变量",
        "条件",
        "类",
        "接口",
        "方法",
    ]
    topics = [
        {
            "code": f"java.n{i}",
            "name": name,
            "domain_id": "java",
            "description": "Java 合成练习",
            "minutes": 10,
            "difficulty": 2,
        }
        for i, name in enumerate(names)
    ]
    old, retiring, goal, canonical = [t["code"] for t in topics[:4]]
    edges = [requires(old, retiring), requires(retiring, goal), requires(goal, canonical)]
    before = data(client.get(CATALOG))
    batch = {
        "version": before["version"],
        "domains": [{"code": "java", "title": "Java 练习"}],
        "topics": topics,
        "edges": edges,
    }
    conflict = client.post(PREVIEW, json={**batch, "topics": [*topics, topics[0]]})
    error(conflict, 422, "INVALID_REFERENCE")
    assert "第 11 行" in conflict.text and data(client.get(CATALOG)) == before
    published = data(post(client, PUBLISH, reviewed(client, **batch)))
    # Real session records on both IDs that will cease to be active.
    doc = library.private(
        other, library.book(*(library.chapter(t["name"], t["code"]) for t in topics[:3]))
    )
    assert not data(client.get(f"{KNOW}/topics/{old}"))["materials"]
    fields = {
        "domain_id": "java",
        "target_topic_ids": [goal],
        "title": "Java 遍历",
        "criteria": "独立遍历集合",
    }
    path, steps = confirm(other, **fields)
    assert [step["topic_id"] for step in steps] == [old, retiring, goal]
    records = [
        finish(other, start(other, step["task_id"]), "completed", duration_sec=420)
        for step in steps[:2]
    ]

    # The original DAG would close a cycle only after the two names are merged.
    merge = {
        "merges": [{"source": old, "target": canonical}],
        "topics": [{**topics[3], "minutes": 25, "difficulty": 4}],
    }
    bad = {"version": published["version"], **merge}
    failed = client.post(PREVIEW, json=bad)
    error(failed, 422, "DEPENDENCY_CYCLE")
    assert all(key in failed.text for key in (canonical, retiring, goal))
    assert data(client.get(CATALOG)) == published
    corrected = reviewed(
        client, published["version"], **merge, edges=[{**edges[2], "remove": True}]
    )
    merged = data(post(client, PUBLISH, corrected))
    alias = next(t for t in merged["topics"] if t["code"] == old)
    assert not alias["active"] and alias["merged_into"] == canonical
    assert requires(canonical, retiring) in merged["edges"]

    # An active successor must not lose its prerequisite without an explicit correction.
    retire = {"version": merged["version"], "topics": [{**topics[1], "active": False}]}
    blocked = client.post(PREVIEW, json=retire)
    error(blocked, 422, "INVALID_REFERENCE")
    assert retiring in blocked.text and data(client.get(CATALOG)) == merged
    replacement = requires(canonical, goal)
    retire["edges"] = [{**edges[1], "remove": True}, replacement]
    data(post(client, PUBLISH, reviewed(client, **retire)))
    graph = data(other.get(KNOW + "/graph", params={"domain_id": "java"}))
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert len(nodes) == 8 and {old, retiring}.isdisjoint(nodes)
    assert (nodes[canonical]["minutes"], nodes[canonical]["difficulty"]) == (25, 4)
    assert graph["edges"] == [replacement]
    fresh = preview(other, **fields)["plan"]["stages"][0]["steps"]
    assert [step["topic_id"] for step in fresh] == [canonical, goal]
    assert fresh[0]["material"] is None  # No implicit remapping of private chapters.
    saved = data(other.get(path + "/route"))["stages"][0]["steps"]
    for index, topic in enumerate((old, retiring)):
        record = data(other.get(f"{RECORDS}/{records[index]['id']}"))
        assert record["duration_sec"] == 420 and record["result"] == "completed"
        assert record["topic_ids"] == [topic] and record["item_id"] == doc["items"][index]["id"]
        assert record["task_id"] == saved[index]["task_id"] == steps[index]["task_id"]
        assert saved[index]["topic_id"] == topic and saved[index]["material"] is None


def test_it09_two_valid_previews_cannot_publish_a_joint_cycle(
    client, operator, other, other_user, admin
):
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:id"), {"id": other_user.id})
    login(other, other_user)
    version = data(client.get(CATALOG))["version"]
    a, b = requires("py.files", "py.dict"), requires("py.dict", "py.files")
    left = reviewed(client, version, edges=[a])
    right = reviewed(other, version, edges=[b])
    winner, loser = race(lambda: post(client, PUBLISH, left), lambda: post(other, PUBLISH, right))
    published = data(winner)
    error(loser, 409, "VERSION_MISMATCH")
    assert published["version"] == version + 1
    assert (a in published["edges"]) != (b in published["edges"])
    remaining = b if a in published["edges"] else a
    retry = client.post(PREVIEW, json={"version": published["version"], "edges": [remaining]})
    error(retry, 422, "DEPENDENCY_CYCLE")
    assert "py.files" in retry.text and "py.dict" in retry.text
    assert data(client.get(CATALOG)) == published


def test_f47_accepted_outline_corrected_and_published_by_hand_offline(
    client, ready, operator, other, other_user
):
    login(other, other_user)
    before = data(client.get(CATALOG))
    service.allow(client, "resource_mapping")
    jid = service.jobs(client, {**service.OUTLINE, "public_review": True})

    def synthetic_outline(draft, before_post):
        before_post()
        ref = next(k for k, pair in draft.context.topics.items() if pair[0] == "py.read")
        return service.Reply(
            service.Mapping.model_validate(
                {
                    "chapters": [
                        {"title": "读取 Excel", "topic_refs": [ref], "unknown_topics": []},
                        {"title": "综合演练", "topic_refs": [], "unknown_topics": ["综合演练"]},
                    ],
                    "gaps": ["第二章需补核对练习"],
                }
            ),
            89,
            29,
        )

    assert ready(synthetic_outline)
    path = f"{service.JOBS}/{jid}"
    response = client.get(path)
    data(
        client.post(
            path + "/decisions",
            headers=headers(etag=response.headers["etag"]),
            json={"version": data(response)["version"], "decision": "accept"},
        )
    )
    # Same handoff as AdminMaterials.vue. Import before shutdown and continue from the local draft.
    job = service.result(client, jid)
    assert job["public_review"] and job["decision"] == "accept" and job["result"]["gaps"]
    chapters = job["result"]["chapters"]
    assert chapters[1]["unknown_topics"] == ["综合演练"] and not chapters[1]["topic_codes"]
    draft = library.book(*(library.chapter(c["title"], *c["topic_codes"]) for c in chapters))
    data(service.configure(client, operator, enabled=False))
    assert not data(client.get(service.CONSENT))["availability"]["resource_mapping"]

    pending = data(post(client, library.INBOX, {"operation": "create", "items": [draft]}), 201)
    assert pending["state"] == "pending" and any("第 2 项" in issue for issue in pending["issues"])
    error(library.decide(client, pending), 422, "INVALID_REFERENCE")
    draft["items"][1] = library.chapter(chapters[1]["title"], "py.check")
    fixed = data(
        library.patch(
            client, f"{library.INBOX}/{pending['id']}", {"items": [draft]}, pending["etag"]
        )
    )
    assert fixed["id"] == pending["id"] and not fixed["issues"]
    assert not data(other.get(library.RESOURCES, params={"scope": "public", "q": draft["title"]}))[
        "items"
    ]
    (code,) = data(library.decide(client, fixed))["published_codes"]
    assert data(client.get(CATALOG))["topics"] == before["topics"]
    items = data(other.get(f"{library.RESOURCES}/{code}"))["items"]
    assert [i["title"] for i in items] == [c["title"] for c in chapters]
    for item, topic in zip(items, ("py.read", "py.check"), strict=True):
        assert [m["topic_id"] for m in item["topics"]] == [topic]
        choices = data(other.get(f"{KNOW}/topics/{topic}"))["materials"]
        assert any(c["resource_id"] == code and c["item_id"] == item["id"] for c in choices)
