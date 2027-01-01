"""Check the local Tongji deployment boundary without starting the app or sending a request."""

import json
import secrets
from dataclasses import replace
from pathlib import Path
from traceback import format_exception

import pytest

from app import analyses
from app.config import GoalProvider, Settings

BASE_URL = "https://agi.tongji.edu.cn/v1"
OTHER_MODEL = "other-test-model"


@pytest.fixture
def demo(settings: Settings, tmp_path: Path, monkeypatch) -> Settings:
    def block_request(*args, **kwargs):
        pytest.fail("配置检查不得触发模型调用。", pytrace=False)

    monkeypatch.setattr(analyses, "parse_goal", block_request)
    return replace(settings, directory=tmp_path, environment="demo")


def test_missing_file_uses_tongji_defaults(demo):
    config = demo.goal_provider()
    assert config == GoalProvider()
    assert config.base_url == BASE_URL
    assert config.model == "Qwen4-35B-A3B"
    assert config.host == "agi.tongji.edu.cn"
    assert config.path == "/v1/chat/completions"
    assert config.monthly_tokens == 20_000_000
    assert config.max_output_tokens == 800


@pytest.mark.parametrize("with_month", [False, True])
def test_protected_output_limit_keeps_the_same_consent_scope(demo, with_month):
    values = {"base_url": BASE_URL, "model": OTHER_MODEL, "max_output_tokens": 999_453}
    if with_month:
        values["monthly_tokens"] = 12_000_000
    (demo.directory / "goal_provider.json").write_text(json.dumps(values), encoding="utf-8")
    config = demo.goal_provider()
    assert config.max_output_tokens == 999_453
    assert config.monthly_tokens == (12_000_000 if with_month else 20_000_000)
    assert config.scope == GoalProvider(model=OTHER_MODEL).scope


@pytest.mark.parametrize("limit", [0, 15000, 20_000_000])
def test_protected_deployment_can_limit_both_uses_without_changing_provider(demo, limit):
    values = {"base_url": BASE_URL, "model": OTHER_MODEL, "monthly_tokens": limit}
    (demo.directory / "goal_provider.json").write_text(json.dumps(values), encoding="utf-8")
    config = demo.goal_provider()
    assert config.monthly_tokens == limit
    assert config.scope == GoalProvider(model=OTHER_MODEL).scope


def test_private_config_preserves_api_prefix_and_normalizes_trailing_slash(demo):
    values = {"base_url": "https://agi.tongji.edu.cn/api/v1/", "model": OTHER_MODEL}
    (demo.directory / "goal_provider.json").write_text(json.dumps(values), encoding="utf-8")
    config = demo.goal_provider()
    assert config.base_url == "https://agi.tongji.edu.cn/api/v1"
    assert config.model == OTHER_MODEL
    assert config.host == "agi.tongji.edu.cn"
    assert config.path == "/api/v1/chat/completions"


def assert_redacted(error, caplog, *values):
    # Include chained errors, but never echo a leaked value in the assertion message.
    report = "".join(format_exception(error.value)) + caplog.text
    if any(isinstance(value, str) and value and value in report for value in values):
        pytest.fail("配置错误或日志回显了私有配置内容。", pytrace=False)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"base_url": "http://agi.tongji.edu.cn/v1"}, id="http"),
        pytest.param({"base_url": "https://agi.tongji.edu.cn.invalid/v1"}, id="wrong-host"),
        pytest.param({"base_url": "https://user@agi.tongji.edu.cn/v1"}, id="userinfo"),
        pytest.param({"base_url": BASE_URL + "?tenant=private"}, id="query"),
        pytest.param({"base_url": BASE_URL + "#private"}, id="fragment"),
        pytest.param({"base_url": "https://agi.tongji.edu.cn/api/../v1"}, id="parent-path"),
        pytest.param({"base_url": "https://agi.tongji.edu.cn/%2e%2e/v1"}, id="encoded-parent"),
        pytest.param({"base_url": None}, id="non-string-url"),
        pytest.param({"model": ""}, id="empty-model"),
        pytest.param({"model": "private test model"}, id="model-with-spaces"),
        pytest.param({"model": "private-test\nmodel"}, id="model-with-newline"),
        pytest.param({"model": 42}, id="non-string-model"),
        pytest.param({"monthly_tokens": True}, id="boolean-budget"),
        pytest.param({"monthly_tokens": 0.1}, id="fractional-budget"),
        pytest.param({"monthly_tokens": -1}, id="negative-budget"),
        pytest.param({"monthly_tokens": 20_000_001}, id="over-maximum-budget"),
        pytest.param({"monthly_tokens": "200"}, id="string-budget"),
        pytest.param({"max_output_tokens": True}, id="boolean-output"),
        pytest.param({"max_output_tokens": "100"}, id="string-output"),
        pytest.param({"max_output_tokens": 0}, id="zero-output"),
        pytest.param({"max_output_tokens": 1_000_001}, id="excess-output"),
    ],
)
def test_invalid_provider_rejected_by_constructor_and_file_loader(demo, caplog, change):
    values = {"base_url": BASE_URL, "model": OTHER_MODEL, **change}
    with pytest.raises(ValueError) as direct:
        GoalProvider(**values)
    assert_redacted(direct, caplog, *values.values())

    raw = json.dumps(values)
    (demo.directory / "goal_provider.json").write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError) as loaded:
        demo.goal_provider()
    assert_redacted(loaded, caplog, raw, *values.values())


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param('{"model":"other-test-model"', id="invalid-json"),
        pytest.param('["other-test-model"]', id="not-an-object"),
        pytest.param(json.dumps({"model": OTHER_MODEL}), id="missing-url"),
        pytest.param(json.dumps({"base_url": BASE_URL}), id="missing-model"),
    ],
)
def test_invalid_file_does_not_silently_fall_back_or_echo_input(demo, caplog, raw):
    (demo.directory / "goal_provider.json").write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError) as error:
        demo.goal_provider()
    assert not isinstance(error.value, json.JSONDecodeError)  # Its doc attribute holds the input.
    assert_redacted(error, caplog, raw, BASE_URL, OTHER_MODEL)


def test_config_cannot_embed_a_key(demo, caplog):
    key = secrets.token_urlsafe()
    raw = json.dumps({"base_url": BASE_URL, "model": OTHER_MODEL, "key": key})
    (demo.directory / "goal_provider.json").write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError) as error:
        demo.goal_provider()
    assert_redacted(error, caplog, raw, key, BASE_URL, OTHER_MODEL)


def test_rejected_config_keeps_parser_off_even_with_opt_in_and_key(demo, monkeypatch):
    monkeypatch.setenv("SP_GOAL_AI", "1")
    (demo.directory / "tongji_api_key").write_text(secrets.token_urlsafe(), encoding="utf-8")
    # The application passes None when Settings.goal_provider() raises ValueError.
    assert analyses.configured_parser(demo, None) is None


@pytest.mark.parametrize(
    "environment,flag,key_file,enabled",
    [
        ("demo", "1", None, False),
        ("demo", "1", "goal_api_key", False),
        ("demo", None, "tongji_api_key", False),
        ("demo", "0", "tongji_api_key", False),
        ("demo", "true", "tongji_api_key", False),
        ("dev", "1", "tongji_api_key", False),
        ("test", "1", "tongji_api_key", False),
        ("demo", "1", "tongji_api_key", True),
    ],
)
def test_parser_requires_demo_opt_in_and_separate_tongji_key(
    demo, monkeypatch, environment, flag, key_file, enabled
):
    local = replace(demo, environment=environment)
    if flag is None:
        monkeypatch.delenv("SP_GOAL_AI", raising=False)
    else:
        monkeypatch.setenv("SP_GOAL_AI", flag)
    if key_file:
        (local.directory / key_file).write_text(secrets.token_urlsafe(), encoding="utf-8")

    parser = analyses.configured_parser(local, local.goal_provider())
    if enabled:
        assert callable(parser)
    else:
        assert parser is None
