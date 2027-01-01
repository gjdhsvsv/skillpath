import json
from http.client import RemoteDisconnected
from socket import SHUT_RDWR
from threading import Event
from unittest.mock import Mock

import pytest

from app import goal_provider as provider
from app.config import GoalProvider
from app.goal_candidate import GoalInput

CONFIG = GoalProvider()
DRAFT = GoalInput(description="我想用 Python 合并月报。", direction="python")
GOAL = {"title": "合并月报", "criteria": "能独立合并并核对总额", "missing": []}
GOAL_JSON = json.dumps(GOAL)


def reply(content: object = GOAL_JSON, finish="stop", usage=None, role="assistant", **extra):
    choice = {"finish_reason": finish, "message": {"role": role, "content": content}}
    return json.dumps({"choices": [choice], "usage": usage, **extra}).encode()


@pytest.fixture(autouse=True)
def transport(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(provider, "HTTPSConnection", factory)
    response = factory.return_value.getresponse.return_value
    response.status = 200
    response.getheader.return_value = None
    response.read.return_value = reply(usage={"prompt_tokens": 127, "completion_tokens": 34})
    return factory


def test_single_minimal_request_and_reservation(transport):
    parsed = provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert parsed.candidate.model_dump() == GOAL
    assert (parsed.input_tokens, parsed.output_tokens) == (127, 34)
    assert parsed.response_model is None
    assert parsed.reasoning_tokens is None and parsed.reasoning_present is False
    legacy = provider.Parsed(parsed.candidate, 127, 34)
    assert legacy.response_model is legacy.reasoning_tokens is legacy.reasoning_present is None
    transport.assert_called_once_with("agi.tongji.edu.cn", timeout=5)
    connection = transport.return_value
    connection.set_debuglevel.assert_called_once_with(0)
    connection.request.assert_called_once()
    method, path, body, headers = connection.request.call_args.args
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert headers["Authorization"] == "Bearer synthetic-only" and b"synthetic-only" not in body
    assert headers["Content-Type"] == "application/json"
    assert provider.reservation(DRAFT, CONFIG) == len(body) + 256 + 800
    request = json.loads(body)
    system, user = request.pop("messages")
    assert system["role"] == "system" and "JSON" in system["content"]
    assert user["role"] == "user" and json.loads(user["content"]) == DRAFT.model_dump()
    assert request == {
        "model": "Qwen4-35B-A3B",
        "chat_template_kwargs": {"reasoning_effort": "off"},
        "stream": False,
        "response_format": {"type": "json_object"},
        "max_tokens": 800,
    }
    assert 0 < connection.sock.settimeout.call_args.args[0] <= 15
    connection.sock.shutdown.assert_not_called()
    connection.close.assert_called_once()


def test_tongji_flash_uses_standard_json_and_counts_reasoning_only_once(transport):
    config = GoalProvider(model="DeepSeek-V4.1-Flash")
    response = transport.return_value.getresponse.return_value
    response.read.return_value = reply(
        usage={
            "prompt_tokens": 131,
            "completion_tokens": 307,
            "total_tokens": 438,
            "completion_tokens_details": {"reasoning_tokens": 200},
        },
        model=config.model,
    )
    parsed = provider.parse_goal(DRAFT, "synthetic-only", config)
    method, path, body, _ = transport.return_value.request.call_args.args
    request = json.loads(body)
    assert method == "POST" and path == CONFIG.path
    assert request["model"] == config.model
    assert set(request) == {"model", "messages", "response_format", "stream", "max_tokens"}
    assert request["response_format"] == {"type": "json_object"}
    assert request["max_tokens"] == 800 and not request["stream"]
    assert provider.reservation(DRAFT, config) == len(body) + 256 + 800
    assert (parsed.input_tokens, parsed.output_tokens, parsed.reasoning_tokens) == (131, 307, 200)
    assert parsed.response_model == config.model
    assert config.scope != CONFIG.scope


def test_deepseek_output_and_reserved_input_fit_one_call(transport):
    config = GoalProvider(model="DeepSeek-V4.1-Flash", max_output_tokens=999_453)
    draft = GoalInput(description="图书" * 500, direction="python")
    provider.parse_goal(draft, "synthetic-only", config)
    body = transport.return_value.request.call_args.args[2]
    output = json.loads(body)["max_tokens"]
    assert 800 < output < config.max_output_tokens
    assert provider.reservation(draft, config) == len(body) + 256 + output == 1_000_000


def test_request_and_reservation_use_the_same_deployment_config(transport):
    config = GoalProvider(base_url="https://agi.tongji.edu.cn/test/v1", model="test-deployment")
    provider.parse_goal(DRAFT, "synthetic-only", config)
    _, path, body, _ = transport.return_value.request.call_args.args
    assert path == "/test/v1/chat/completions"
    assert json.loads(body)["model"] == config.model
    assert provider.reservation(DRAFT, config) == len(body) + 256 + 800


@pytest.mark.parametrize(
    "secret", [None, b"test", "", " ", "test key", "test\n", "test\t", "非 ASCII", "key:invalid"]
)
def test_unusable_credentials_fail_before_connecting(transport, secret):
    with pytest.raises(provider.ProviderFailure) as failure:
        provider.parse_goal(DRAFT, secret, CONFIG)
    transport.assert_not_called()
    assert str(failure.value) == failure.value.code == "AI_NOT_SENT"
    assert failure.value.input_tokens is failure.value.output_tokens is None
    assert failure.value.__context__ is None


@pytest.mark.parametrize("stage", ["constructor", "connect", "timeout", "missing", "settimeout"])
def test_connection_failures_before_post_are_not_sent(transport, stage):
    connection = transport.return_value
    if stage == "constructor":
        transport.side_effect = OSError("synthetic-only")
    elif stage == "connect":
        connection.connect.side_effect = ConnectionRefusedError("synthetic-only")
    elif stage == "timeout":
        connection.connect.side_effect = TimeoutError("synthetic-only")
    elif stage == "missing":
        connection.sock = None
    else:
        connection.sock.settimeout.side_effect = OSError("synthetic-only")
    with pytest.raises(provider.ProviderFailure) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert str(failure.value) == failure.value.code == "AI_NOT_SENT"
    assert failure.value.__context__ is None
    connection.request.assert_not_called()
    if stage != "constructor":
        connection.close.assert_called_once()


def test_before_post_is_skipped_when_connect_fails(transport):
    transport.return_value.connect.side_effect = TimeoutError()
    check = Mock()
    with pytest.raises(provider.ProviderFailure, match="AI_NOT_SENT"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG, before_post=check)
    check.assert_not_called()
    transport.return_value.request.assert_not_called()


def test_before_post_runs_once_after_connect_and_before_sending(transport):
    connection = transport.return_value

    def authorize():
        connection.connect.assert_called_once()
        connection.request.assert_not_called()
        connection.close.assert_not_called()

    check = Mock(side_effect=authorize)
    parsed = provider.parse_goal(DRAFT, "synthetic-only", CONFIG, before_post=check)
    assert parsed.candidate.model_dump() == GOAL
    check.assert_called_once_with()
    connection.request.assert_called_once()
    connection.close.assert_called_once()


@pytest.mark.parametrize("error_type", [RuntimeError, ValueError, OSError, TimeoutError])
def test_before_post_failure_propagates_unchanged_and_closes(transport, error_type):
    connection = transport.return_value
    connection.close.side_effect = OSError("already closed")
    revoked = error_type("authorization revoked")
    check = Mock(side_effect=revoked)
    with pytest.raises(error_type) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG, before_post=check)
    assert failure.value is revoked
    check.assert_called_once_with()
    connection.request.assert_not_called()
    connection.close.assert_called_once()


@pytest.mark.parametrize("trigger", ["clock", "timer", "revoked_at_timeout"])
def test_before_post_cannot_send_after_deadline(monkeypatch, transport, trigger):
    timer = Mock()
    monkeypatch.setattr(provider, "Timer", timer)
    clock = Mock(side_effect=[10, 14, 25 if trigger == "clock" else 14])
    monkeypatch.setattr(provider, "monotonic", clock)
    revoked = ValueError("authorization revoked")

    def authorize():
        if trigger != "clock":
            timer.call_args.args[1]()
        if trigger == "revoked_at_timeout":
            raise revoked

    with pytest.raises((ValueError, provider.ProviderFailure)) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG, before_post=authorize)
    if trigger == "revoked_at_timeout":
        assert failure.value is revoked
    else:
        assert isinstance(failure.value, provider.ProviderFailure)
        assert failure.value.code == "AI_NOT_SENT"
    transport.return_value.request.assert_not_called()
    transport.return_value.close.assert_called_once()
    timer.return_value.cancel.assert_called_once()
    timer.return_value.join.assert_called_once()


@pytest.mark.parametrize("stage", ["request", "response", "read"])
@pytest.mark.parametrize("error,code", [(TimeoutError, "AI_TIMEOUT"), (OSError, "AI_UNAVAILABLE")])
def test_failure_after_post_starts_is_uncertain(transport, stage, error, code):
    connection = transport.return_value
    operation = {
        "request": connection.request,
        "response": connection.getresponse,
        "read": connection.getresponse.return_value.read,
    }[stage]
    operation.side_effect = error("synthetic-only")
    with pytest.raises(provider.ProviderFailure) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert str(failure.value) == failure.value.code == code
    assert failure.value.__context__ is None
    connection.request.assert_called_once()
    connection.close.assert_called_once()


@pytest.mark.parametrize(
    "stage,coarse_clock",
    [("headers", False), ("body", False), ("headers", True), ("body", True)],
    ids=["headers", "body", "headers-coarse-clock", "body-coarse-clock"],
)
def test_total_deadline_interrupts_blocked_response(monkeypatch, transport, stage, coarse_clock):
    # The mock never raises a per-read timeout. Only the real timer can unblock it.
    monkeypatch.setattr(provider, "_TIMEOUT", 0.05)
    # Model a coarse clock that still reports a time before the deadline at shutdown.
    if coarse_clock:
        monkeypatch.setattr(provider, "monotonic", lambda: 10.0)
    connection = transport.return_value
    sock = connection.sock
    interrupted = Event()
    sock.shutdown.side_effect = lambda how: interrupted.set()

    def slow_headers():
        assert interrupted.wait(2)
        raise RemoteDisconnected("synthetic-only")

    def slow_body(limit):
        connection.sock = None  # HTTPConnection detached a close-delimited response.
        assert interrupted.wait(2)
        return b'{"partial"'

    if stage == "headers":
        connection.getresponse.side_effect = slow_headers
    else:
        connection.getresponse.return_value.read.side_effect = slow_body
    with pytest.raises(provider.ProviderFailure) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert str(failure.value) == failure.value.code == "AI_TIMEOUT"
    assert failure.value.__context__ is None
    sock.shutdown.assert_called_once_with(SHUT_RDWR)
    connection.request.assert_called_once()
    connection.close.assert_called_once()


def test_late_response_times_out_even_when_timer_thread_has_not_run(monkeypatch, transport):
    monkeypatch.setattr(provider, "Timer", Mock())
    monkeypatch.setattr(provider, "monotonic", Mock(side_effect=[10, 14, 25]))
    with pytest.raises(provider.ProviderFailure, match="AI_TIMEOUT"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    transport.return_value.sock.shutdown.assert_not_called()


def test_connect_time_counts_against_one_deadline_and_timer_is_reaped(monkeypatch, transport):
    timer = Mock()
    monkeypatch.setattr(provider, "Timer", timer)
    monkeypatch.setattr(provider, "monotonic", Mock(side_effect=[10, 14, 15]))
    provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert timer.call_args.args[0] == 11
    timer.return_value.start.assert_called_once()
    timer.return_value.cancel.assert_called_once()
    timer.return_value.join.assert_called_once()

    monkeypatch.setattr(provider, "monotonic", Mock(side_effect=[20, 35]))
    with pytest.raises(provider.ProviderFailure, match="AI_NOT_SENT"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    transport.return_value.request.assert_called_once()
    timer.assert_called_once()


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        {"prompt_tokens": 7, "completion_tokens": 3, "input_tokens": 7, "output_tokens": 3},
    ],
)
def test_usage_aliases_and_reasoning_observation_are_not_added_twice(transport, usage):
    usage["output_tokens_details"] = {"reasoning_tokens": 2}
    usage["completion_tokens_details"] = {"reasoning_tokens": 2}
    data = json.loads(reply(usage=usage, model="Qwen/Qwen4-35B-A3B"))
    data["choices"][0]["message"]["reasoning_content"] = "synthetic-private-reasoning"
    transport.return_value.getresponse.return_value.read.return_value = json.dumps(data).encode()
    parsed = provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert (parsed.input_tokens, parsed.output_tokens) == (7, 3)
    assert parsed.response_model == "Qwen/Qwen4-35B-A3B"
    assert parsed.reasoning_tokens == 2 and parsed.reasoning_present is True
    assert "synthetic-private-reasoning" not in repr(parsed)


def test_response_model_only_retains_short_identifiers(transport):
    response = transport.return_value.getresponse.return_value
    for model in (
        None,
        "",
        " ",
        42,
        "free text",
        "a" * 97,
        "sk-test",
        "Qwen/SK-test",
        "synthetic-only",
    ):
        response.read.return_value = reply(model=model)
        assert provider.parse_goal(DRAFT, "synthetic-only", CONFIG).response_model is None


@pytest.mark.parametrize(
    "change",
    [
        {"title": "synthetic-only"},
        {"criteria": "练习 synthetic-only 后检查结果"},
        {"missing": ["需要核对表头吗？", "synthetic-only"]},
    ],
)
def test_candidate_credential_echo_is_rejected_after_json_decoding(transport, change):
    content = json.dumps(GOAL | change).replace("synthetic-only", r"synthetic\u002donly")
    usage = {"prompt_tokens": 17, "completion_tokens": 6}
    transport.return_value.getresponse.return_value.read.return_value = reply(content, usage=usage)
    with pytest.raises(provider.ProviderFailure) as failure:
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    assert str(failure.value) == failure.value.code == "AI_INVALID_OUTPUT"
    assert (failure.value.input_tokens, failure.value.output_tokens) == (17, 6)
    assert failure.value.__context__ is None


def test_reasoning_observations_are_independent_of_billing(transport):
    response = transport.return_value.getresponse.return_value
    counts = {"input_tokens": 7, "output_tokens": 3}
    for extra, expected in (
        ({"reasoning_tokens": 0}, 0),
        ({"output_tokens_details": {"reasoning_tokens": 2}}, 2),
        ({"completion_tokens_details": {"reasoning_tokens": 3}}, 3),
        ({"reasoning_tokens": -1}, None),
        ({"reasoning_tokens": True}, None),
        ({"reasoning_tokens": 4}, None),
        ({"reasoning_tokens": 1, "output_tokens_details": {"reasoning_tokens": 2}}, None),
        ({"reasoning_tokens": 1, "completion_tokens_details": {"reasoning_tokens": True}}, None),
    ):
        data = json.loads(reply(usage=counts | extra))
        data["choices"][0]["message"]["reasoning_content"] = " "
        response.read.return_value = json.dumps(data).encode()
        parsed = provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
        assert (parsed.input_tokens, parsed.output_tokens) == (7, 3)
        assert parsed.reasoning_tokens == expected and parsed.reasoning_present is False

    response.read.return_value = reply(
        usage={"prompt_tokens": 7, "completion_tokens": 3, "reasoning_tokens": 4}
    )
    assert provider.parse_goal(DRAFT, "synthetic-only", CONFIG).reasoning_tokens is None


def test_partial_or_unreliable_usage_remains_unknown(transport):
    response = transport.return_value.getresponse.return_value
    for usage in (
        None,
        {},
        {"prompt_tokens": 7},
        {"prompt_tokens": True, "completion_tokens": 1},
        {"prompt_tokens": 7, "completion_tokens": -1},
        {"prompt_tokens": 7, "output_tokens": 3},
        {"input_tokens": 7, "output_tokens": 3.0},
        {"input_tokens": 7, "output_tokens": 3, "total_tokens": 11},
        {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": None},
        {"prompt_tokens": 1, "completion_tokens": 0, "total_tokens": True},
        {"prompt_tokens": 7, "completion_tokens": 3, "input_tokens": 8, "output_tokens": 2},
        {"prompt_tokens": 1, "completion_tokens": 2**63 - 1},
    ):
        response.read.return_value = reply(usage=usage)
        parsed = provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
        assert parsed.input_tokens is parsed.output_tokens is None
        response.read.return_value = reply(content="invalid", usage=usage)
        with pytest.raises(provider.ProviderFailure, match="AI_INVALID_OUTPUT") as failure:
            provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
        assert failure.value.input_tokens is failure.value.output_tokens is None


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 123, "completion_tokens": 0},
        {"input_tokens": 123, "output_tokens": 0, "total_tokens": 123},
    ],
)
def test_invalid_output_keeps_trusted_usage_without_response_text(transport, usage):
    response = transport.return_value.getresponse.return_value
    for payload in (
        json.dumps({"usage": usage, "choices": []}).encode(),
        reply(finish="length", usage=usage),
        reply(role="user", usage=usage),
        reply(content=GOAL, usage=usage),
        reply(content="synthetic-invalid-json", usage=usage),
        reply(content="~~~json\n" + GOAL_JSON + "\n~~~", usage=usage),
        reply(content=GOAL_JSON + " extra", usage=usage),
        reply(content='{"title":"a","title":"b"}', usage=usage),
        reply(content=json.dumps(GOAL | {"title": "https://example.org"}), usage=usage),
    ):
        response.read.return_value = payload
        with pytest.raises(provider.ProviderFailure) as failure:
            provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
        assert str(failure.value) == failure.value.code == "AI_INVALID_OUTPUT"
        assert (failure.value.input_tokens, failure.value.output_tokens) == (123, 0)
        assert failure.value.__context__ is None


def test_candidate_is_strict_plain_text_without_invented_references():
    candidate = provider.validate_candidate(
        {**GOAL, "criteria": None, "missing": ["需要核对什么？"]}
    )
    assert candidate.criteria is None
    for changes in (
        {"confirmed": True},
        {"title": 123},
        {"title": "x" * 201},
        {"criteria": "x" * 1001},
        {"missing": "一项"},
        {"missing": ["问题"] * 4},
        {"criteria": "请访问 https://example.org"},
        {"title": "参见 [1]"},
        {"missing": ["参考 k1"]},
    ):
        with pytest.raises(provider.ProviderFailure) as failure:
            provider.validate_candidate(GOAL | changes)
        assert failure.value.code == "AI_INVALID_OUTPUT" and failure.value.__context__ is None


def test_incomplete_malformed_and_oversize_responses_are_rejected(transport):
    response = transport.return_value.getresponse.return_value
    for payload in (
        b"not-json",
        b"{}",
        reply()[:-1] + b', "extra": NaN}',
        reply()[:-1] + b', "usage": {}}',
        reply(finish="length"),
        reply(role="user"),
        reply(content=GOAL),
        reply(content="{}"),
        reply(content='{"title":"a","title":"b","criteria":null,"missing":[]}'),
        reply() + b" " * provider._MAX_BYTES,
    ):
        response.read.return_value = payload
        with pytest.raises(provider.ProviderFailure) as failure:
            provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
        assert failure.value.code == "AI_INVALID_OUTPUT"
    response.read.assert_called_with(provider._MAX_BYTES + 1)
    response.read.return_value = reply()
    response.getheader.return_value = str(len(reply()) - 1)
    with pytest.raises(provider.ProviderFailure, match="AI_INVALID_OUTPUT"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)


def test_short_read_after_post_is_uncertain_even_without_a_socket_exception(transport):
    response = transport.return_value.getresponse.return_value
    response.read.return_value = reply()
    response.getheader.return_value = str(len(reply()) + 1)
    with pytest.raises(provider.ProviderFailure, match="AI_UNAVAILABLE"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    transport.return_value.request.assert_called_once()


@pytest.mark.parametrize("status", [307, 400, 401, 422, 503])
def test_no_redirect_or_automatic_retry_on_rejection(transport, status):
    connection = transport.return_value
    connection.getresponse.return_value.status = status
    with pytest.raises(provider.ProviderFailure, match="AI_UNAVAILABLE"):
        provider.parse_goal(DRAFT, "synthetic-only", CONFIG)
    connection.request.assert_called_once()
    connection.getresponse.return_value.read.assert_not_called()
