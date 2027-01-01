"""F38 synthetic transport only. The separate live observations are in docs/m6-model-comparison.md."""

import json
from hashlib import sha256

import pytest
import test_analyses as goals
import test_async_goal as async_goal
import test_review_jobs as reviews
import test_services as services
import test_study as study
from test_study import data, headers

from app import analyses, goal_provider, service_candidates, service_jobs, worker
from app.catalog import Catalog
from app.config import ROOT

delayed = async_goal.delayed
monthly = study.monthly
operator = services.operator
ready = services.ready
run_review = reviews.run

CASES = {
    row["id"]: row
    for row in json.loads((ROOT / "data/test/model-comparison.json").read_text(encoding="utf-8"))
}
# Input-only SHA-256 from the 2026-12-27 paired run, including the system prompt,
# user text and ordered context. No live replies or local experiment files are needed.
MESSAGES = {
    "G1": ("goal-2", "f17c9a72ad59905a357de66a443fe2cbadf490b23e4cb5087c18fd44f45df04c"),
    "D1": ("difficulty-3", "e74f37dbddbae2183d84e403a195f8cf3461124b45f1a371e645a84c0ea672fd"),
    "R1": ("recommendation-1", "4c2399d06ea1835ad38a6ac6931174271ea9d1defddb42688dd20e565e2e25e8"),
    "J1": ("journal-1", "bd3d31b9288266565499d09d213c33a319be6a0bf1cb40007940b474d05dc58d"),
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(goal_provider, "_connect", services.forbidden)
    monkeypatch.setattr(goal_provider, "_post", services.forbidden)
    for module in (analyses, worker, service_candidates):
        monkeypatch.setattr(module, "key_loader", lambda *_: lambda: "synthetic-only")


def simulate(monkeypatch, candidate):
    requests = []

    def reply(body, _secret, _config, *, before_post):
        before_post()
        requests.append(json.loads(body))
        message = {"content": json.dumps(candidate, ensure_ascii=False)}
        return json.dumps(
            {
                "choices": [{"finish_reason": "stop", "message": message}],
                "usage": {"input_tokens": 80, "output_tokens": 30},
            }
        ).encode()

    monkeypatch.setattr(goal_provider, "_post", reply)
    return requests


def check_exchange(client, requests, case):
    (request,) = requests
    assert request["stream"] is False and request["max_tokens"] == 800
    assert request["response_format"] == {"type": "json_object"}
    version, expected = MESSAGES[case["id"]]
    messages = json.dumps(request["messages"], sort_keys=True, ensure_ascii=False)
    assert sha256(messages.encode()).hexdigest() == expected
    (entry,) = data(client.get(services.HISTORY))["items"]
    assert (entry["purpose"], entry["template_version"]) == (case["purpose"], version)
    assert (entry["status"], entry["validation"], entry["decision"]) == ("succeeded", "valid", None)
    return json.loads(request["messages"][1]["content"])


def test_g1_goal(client, temporary_learner, delayed, monkeypatch):
    case = CASES["G1"]
    candidate = {
        "title": "用 Python 批量合并目录内的 Excel 月报",
        "criteria": "加入第三家门店后不改脚本重跑，核对结果为五行、合计235。",
        "missing": [],
    }
    requests = simulate(monkeypatch, candidate)
    study.login(client, temporary_learner)
    goals.permit(client)
    draft = data(
        client.put(
            goals.DRAFT,
            json={"content": {"mode": "sentence", "description": case["input"]}},
            headers={**headers(), "If-None-Match": "*"},
        ),
        201,
    )
    source = {k: draft[k] for k in ("source_ref", "source_version")}
    path = async_goal.pending(async_goal.submit(client, {"purpose": case["purpose"], **source}))
    assert async_goal.pending(client.get(path)) == path and not requests
    (execute,) = delayed
    execute()
    assert data(client.get(path))["candidate"] == candidate
    assert data(client.get(study.API + "/goals")) == []
    assert check_exchange(client, requests, case)["description"] == case["input"]


def test_d1_difficulty(client, monthly, operator, run_review, monkeypatch):
    case = CASES["D1"]
    candidate = {
        "possible_cause": "两份表的金额字段可能使用了不同表头。",
        "next_action": "核实口径一致后，将销售额和金额映射到同一列名。",
        "check": "分别重读两份表，核对金额列可取且数值与原表一致。",
    }
    requests = simulate(monkeypatch, candidate)
    services.switch_template(client, operator, "difficulty-1", "difficulty-3", "comparison")
    client.app.state.review_enabled = True
    reviews.permit(client)
    lesson = study.start(client, monthly["py.files"])
    issue = reviews.report(client, lesson, case["input"])
    assert reviews.job(client, issue)["status"] == "queued"
    reviewer = worker.configured_reviewer(client.app.state.settings, services.CONFIG)
    assert reviewer is not None and run_review(reviewer)
    job = reviews.job(client, issue)
    assert job["status"] == "succeeded" and job["result"] == candidate
    assert check_exchange(client, requests, case)["description"] == case["input"]


def service_case(client, ready, monkeypatch, case, candidate):
    requests = simulate(monkeypatch, candidate)
    purpose = case["purpose"]
    services.allow(client, purpose)
    body = {"purpose": purpose, "confirmed": True, "text": case["input"]}
    if "items" in case:
        body["item_codes"] = case["items"]
    jid = services.jobs(client, body)
    assert services.result(client, jid)["status"] == "queued"
    adapter = service_candidates.configured_adapter(
        client.app.state.settings, services.CONFIG, purpose
    )
    assert adapter is not None and ready(adapter)
    job = services.result(client, jid)
    assert job["status"] == "succeeded" and job["decision"] is None
    return check_exchange(client, requests, case), job["result"]


def test_r1_recommendation(client, ready, monkeypatch):
    case = CASES["R1"]
    candidate = {
        "choices": [{"ref": "r2", "reason": "手机上可用八分钟练习同义列名的字典映射。"}],
        "missing_topics": [],
    }
    sent, result = service_case(client, ready, monkeypatch, case, candidate)
    assert sent["need"] == case["input"]
    assert [(m["ref"], m["device"], m["minutes"]) for m in sent["materials"]] == [
        ("r1", "computer", 12),
        ("r2", "any", 8),
        ("r3", "computer", 15),
    ]
    (choice,) = result["choices"]
    assert choice["item_code"] == "dict" and choice["title"] == sent["materials"][1]["title"]
    assert not result["missing_topics"]


def test_j1_journal(client, ready, monkeypatch):
    case = CASES["J1"]
    # The paired run used only the eight original topics. Keep the live catalog intact.
    topics = {t.code: t.name for t in sorted(Catalog.load().topics, key=lambda t: t.code)}

    def original_scope(*args, **kwargs):
        current = service_candidates.context(*args, **kwargs)
        selected = [pair for pair in current.topics.values() if pair[0] in topics]
        assert selected == list(topics.items())
        return service_candidates.Context({f"k{i}": pair for i, pair in enumerate(selected, 1)}, {})

    monkeypatch.setattr(service_jobs, "context", original_scope)
    activity = {
        "label": "练习读取 Excel",
        "duration_min": 20,
        "difficulty": None,
        "evidence": "实际只练习读取 Excel 20分钟",
        "topic_refs": ["k6"],
    }
    sent, result = service_case(
        client, ready, monkeypatch, case, {"activities": [activity], "questions": []}
    )
    assert sent["journal"] == case["input"] and len(sent["topics"]) == 8
    (actual,) = result["activities"]
    assert actual["duration_min"] == 20 and actual["topic_codes"] == ["py.read"]
    assert actual["evidence"] == activity["evidence"]
    assert not data(client.get(study.RECORDS))["items"]
