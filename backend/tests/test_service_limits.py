"""AI-08/09. Real reservations and settlements, synthetic adapters only."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Barrier, Event

import pytest
import test_analyses as goals
import test_services as services
from test_study import data, headers

from app import service_worker

offline = services.offline
ready = services.ready
operator = services.operator


def journals(client, count):
    services.allow(client)
    return [
        services.jobs(client, services.JOURNAL | {"text": f"第{n}次读表20分钟"})
        for n in range(count)
    ]


def goal(client, index):
    response = client.put(
        f"{goals.DRAFT}_{index}",
        headers={**headers(), "If-None-Match": "*"},
        json={"content": {"description": goals.DESCRIPTION, "mode": "sentence"}},
    )
    saved = data(response, 201)
    return {
        "purpose": "goal_parse",
        "source_ref": saved["source_ref"],
        "source_version": saved["source_version"],
    }


@pytest.mark.parametrize("estimate", [999_999, 1_000_000, 1_000_001])
def test_single_call_limit_and_actual_settlement(client, ready, monkeypatch, estimate):
    (job,) = journals(client, 1)
    monkeypatch.setattr(service_worker, "reserve_bytes", lambda _: estimate)
    snapshots = []

    def respond(_, before_post):
        before_post()
        snapshots.append(data(client.get(services.HISTORY))["usage"]["reserved_tokens"])
        return services.REPLY

    assert ready(respond) and not ready()
    saved = services.result(client, job)
    usage = data(client.get(services.HISTORY))["usage"]
    assert usage["active"] == usage["reserved_tokens"] == 0
    if estimate > 1_000_000:
        assert saved["status"] == "failed" and saved["error_code"] == "AI_CALL_BUDGET_EXCEEDED"
        assert not snapshots and usage["accounted_tokens"] == usage["calls"] == 0
    else:
        assert snapshots == [estimate] and saved["status"] == "succeeded"
        assert usage["accounted_tokens"] == 150 and usage["calls"] == 1


def test_worker_reserves_the_actual_output_parameter_and_releases_the_difference(client, ready):
    config = replace(services.CONFIG, model="DeepSeek-V4.1-Flash", max_output_tokens=999_453)
    client.app.state.goal_provider = config
    services.allow(client)
    job = services.jobs(client, services.JOURNAL)
    pending = []

    def respond(draft, before_post):
        before_post()
        body = draft.body(config)
        output = json.loads(body)["max_tokens"]
        usage = data(client.get(services.HISTORY))["usage"]
        pending.append((len(body) + 256 + output, usage["reserved_tokens"], output))
        return services.REPLY

    assert ready(respond, config=config)
    assert services.result(client, job)["status"] == "succeeded"
    ((requested, reserved, output),) = pending
    assert 800 < output < config.max_output_tokens
    assert requested == reserved == 1_000_000
    usage = data(client.get(services.HISTORY))["usage"]
    assert usage["reserved_tokens"] == 0 and usage["accounted_tokens"] == 150


def test_two_web_and_three_workers_hold_five_slots(client, ready):
    full = Barrier(6, timeout=15)
    release_one, release_rest = Event(), Event()

    def held(reply, release):
        def respond(_, before_post):
            before_post()
            full.wait()
            if not release.wait(15):
                pytest.fail("等待名额检查超时")
            return reply

        return respond

    client.app.state.goal_parser = held(goals.RESPONSE, release_rest)
    goals.permit(client)
    drafts = [goal(client, n) for n in range(2)]
    jobs = journals(client, 4)
    waiting = services.result(client, jobs[-1])
    consent = services.consent_etag(client)
    with ThreadPoolExecutor(max_workers=5) as pool:
        web = [
            pool.submit(client.post, goals.ANALYSE, json=draft, headers=headers(etag=consent))
            for draft in drafts
        ]
        workers = [
            pool.submit(ready, held(services.REPLY, event))
            for event in (release_one, release_rest, release_rest)
        ]
        try:
            full.wait()
            before = data(client.get(services.HISTORY))
            running = Counter(i["purpose"] for i in before["items"] if i["status"] == "running")
            assert running == {"goal_parse": 2, "journal_extract": 3}
            assert before["usage"]["active"] == before["usage"]["calls"] == 5
            assert not ready()  # A sixth dispatch would invoke the forbidden adapter.
            assert services.result(client, jobs[-1]) == waiting and waiting["status"] == "queued"
            assert data(client.get(services.HISTORY)) == before
            release_one.set()
            assert workers[0].result()
            assert ready(services.success)
            assert services.result(client, jobs[-1])["status"] == "succeeded"
            assert data(client.get(services.HISTORY))["usage"]["active"] == 4
        finally:
            release_one.set()
            release_rest.set()
        assert all(f.result() for f in workers)
        for future in web:
            assert data(future.result())["candidate"] == goals.RESPONSE.candidate.model_dump()
    total = data(client.get(services.HISTORY))["usage"]
    assert (total["calls"], total["active"], total["accounted_tokens"]) == (6, 0, 2 * 156 + 4 * 150)


@pytest.mark.parametrize(
    "amount,inputs,outputs,cost", [(100, 700, 300, "0.00130"), (101, 620, 280, "0.00118")]
)
def test_monthly_boundary_with_700_settled_and_200_in_flight(
    client, ready, operator, monkeypatch, amount, inputs, outputs, cost
):
    assert data(client.get(services.ADMIN))["monthly_tokens"] == 20_000_000
    data(
        services.configure(client, operator, monthly_tokens=1000, input_price="1", output_price="2")
    )
    jobs = journals(client, 3)
    # Fix only the estimate. The worker still claims, reserves, validates and bills each job.
    estimates = iter((700, 200, amount))
    monkeypatch.setattr(service_worker, "reserve_bytes", lambda _: next(estimates))
    snapshots = []

    def respond(sent, received, *, hold=False):
        def adapter(_, before_post):
            before_post()
            snapshots.append(data(client.get(services.HISTORY))["usage"])
            if hold:
                ready(respond(80, 20))
            return replace(services.REPLY, input_tokens=sent, output_tokens=received)

        return adapter

    assert ready(respond(500, 200))
    assert ready(respond(120, 80, hold=True))
    assert not ready()
    base = snapshots[1]
    assert (base["input_tokens"], base["output_tokens"], base["reserved_tokens"]) == (500, 200, 200)
    assert base["active"] == 1 and base["accounted_tokens"] == 900
    history = data(client.get(services.HISTORY))
    total = history["usage"]
    blocked = [item for item in history["items"] if item["error_code"] == "AI_BUDGET_EXHAUSTED"]
    assert total["calls"] == len(snapshots) and total["active"] == total["reserved_tokens"] == 0
    assert (total["input_tokens"], total["output_tokens"]) == (inputs, outputs)
    assert total["accounted_tokens"] == inputs + outputs and Decimal(
        total["estimated_cny"]
    ) == Decimal(cost)
    if amount == 100:
        assert len(snapshots) == 3 and snapshots[2]["accounted_tokens"] == 1000
        assert not blocked and services.result(client, jobs[-1])["status"] == "succeeded"
    else:
        assert len(snapshots) == 2 and [item["job_id"] for item in blocked] == [jobs[-1]]
        assert services.result(client, jobs[-1])["status"] == "failed"
