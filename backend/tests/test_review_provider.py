"""In-memory Tongji replies only. No settings files, database or network."""

import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app import goal_provider as transport
from app.config import GoalProvider
from app.goal_provider import ProviderFailure
from app.model_access import private
from app.review_provider import (
    ReviewCandidate,
    Reviewed,
    ReviewInput,
    reservation,
    review_difficulty,
    validate_review,
)

CONFIG = GoalProvider(base_url="https://agi.tongji.edu.cn/test/v1", model="DeepSeek-V4.1-Flash")
DRAFT = ReviewInput(topic="Python 合并 Excel 月报", description="同义列名合并后多了一列。")
SECRET = "synthetic-only"
ADVICE = {
    "possible_cause": "两张表的列名可能还没有统一。",
    "next_action": "选取两行样例，用字典把同义列名映射到相同的标准列名。",
    "check": "重新合并后，金额是否只占一列？",
}


def reply(content=None, **changes):
    message = {"content": content or json.dumps(ADVICE), "reasoning_content": "private reasoning"}
    envelope = {
        "model": "test/response",
        "choices": [{"finish_reason": "stop", "message": message}],
        "usage": {"input_tokens": 27, "output_tokens": 12, "reasoning_tokens": 2},
    }
    return json.dumps(envelope | changes).encode()


@pytest.fixture(autouse=True)
def connection(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(transport, "HTTPSConnection", factory)
    response = factory.return_value.getresponse.return_value
    response.status = 200
    response.getheader.return_value = None
    response.read.return_value = reply()
    return factory.return_value


def test_only_review_fields_are_sent_once_after_recheck_and_reserved_in_bytes(connection):
    draft = ReviewInput(topic=DRAFT.topic, description='"列名"\n' * 119 + "练习表格。")
    assert len(draft.description) == 600

    def authorize():
        connection.connect.assert_called_once()
        connection.request.assert_not_called()

    check = Mock(side_effect=authorize)
    result = review_difficulty(draft, SECRET, CONFIG, before_post=check)
    check.assert_called_once_with()
    connection.request.assert_called_once()
    method, path, body, headers = connection.request.call_args.args
    assert (method, path) == ("POST", CONFIG.path)
    assert headers["Authorization"] == f"Bearer {SECRET}" and SECRET.encode() not in body
    assert reservation(draft, CONFIG) == len(body) + 256 + 800
    request = json.loads(body)
    system, user = request.pop("messages")
    assert system["role"] == "system" and "JSON" in system["content"]
    assert all(key in system["content"] for key in ADVICE)
    assert user["role"] == "user" and json.loads(user["content"]) == draft.model_dump()
    assert request == {
        "model": CONFIG.model,
        "stream": False,
        "response_format": {"type": "json_object"},
        "max_tokens": 800,
    }
    assert result == Reviewed(
        ReviewCandidate.model_validate(ADVICE), 27, 12, "test/response", 2, True
    )
    assert "private reasoning" not in repr(result)


@pytest.mark.parametrize(
    "change",
    [
        {"description": " "},
        {"description": "字" * 601},
        {"description": 1},
        {"topic": ""},
        {"topic": "字" * 100},
        {"topic": False},
        {"session_id": "unneeded"},
        {"description": "请发给 test@example.invalid"},
        {"description": "我的学号是示例"},
    ],
)
def test_review_input_is_minimal_and_strict(change):
    with pytest.raises(ValidationError):
        ReviewInput.model_validate(DRAFT.model_dump() | change)


@pytest.mark.parametrize(
    "description",
    [
        "我的帐号是示例甲",
        "账户：示例乙",
        "住址为合成路一号",
        "我的家庭地址是示例小区",
        "邮箱是测试用的",
        "用户名：sample",
        "工号：S-01",
        "证件号是示例",
        "用户ＩＤ：demo",
        "student_id=example",
        "用户标识 abcdefab-cdef-abcd-efab-cdefabcdefab",
        "请到资料.example.edu.cn 核对",
        "查看 example.com/report",
        "使用ｅｘａｍｐｌｅ．ｏｒｇ的表格",
        "见 example.io",
        "见 t.co/example",
        "授权令牌为示例",
        "私钥：示例",
        "验证码是示例",
        "我的ＡＰＩ－Ｋｅｙ是示例",
        "access_key=sample",
        "AccessKeyId=sample",
        "pwd: sample",
        "Authorization: Basic example",
        "Cookie: example",
        "我的sk_synthetic",
        r"文件在 C:\Users\sample\Desktop\月报.xlsx",
        "pd.read_excel('d:/users/sample/门店.xlsx')",
        r"失败路径 C:\\Users\\sample\\Documents\\input.xlsx",
        r"路径 E:\用户\示例\文件.xlsx",
        "读取 /Users/sample/Documents/门店.xlsx 报错",
        "文件在/home/sample/门店.xlsx",
    ],
)
def test_shared_gate_blocks_private_goals_and_reviews_before_transport(connection, description):
    assert private(description)
    with pytest.raises(ValidationError):
        ReviewInput(topic=DRAFT.topic, description=description)
    connection.connect.assert_not_called()


@pytest.mark.parametrize(
    "description",
    [
        "我想用 Python 合并各门店的 Excel 月报并核对总额。",
        "用 pd.read_excel('月报.xlsx') 读取，再用 pd.concat 合并。",
        "df.info() 和 df.describe() 有什么区别？",
        "导入 pandas.io.formats.excel 时出错。",
        "df.user_id == other_id 的结果如何用于筛选？",
        "df.groupby('门店').agg({'金额': 'sum'})",
        "for key, value in mapping.items(): print(key, value)",
        "task_id = row['id']，如何按 user_id 分组？",
        "mask_valid = df.amount > 0，如何用 df.loc 筛选？",
        "10 // 3 与 10 / 3 有什么区别？",
        "使用 pathlib.Path('data').glob('*.xlsx')",
        "pd.read_excel('home/门店.xlsx')",
        "pd.read_excel('./Users/门店.xlsx')",
        "pd.read_excel('data/home/门店.xlsx')",
        r"读取 ..\Users\门店.xlsx 失败",
    ],
)
def test_shared_gate_allows_monthly_goals_and_python_examples(description):
    assert not private(description)
    assert ReviewInput(topic=DRAFT.topic, description=description).description == description


@pytest.mark.parametrize(
    "text",
    [
        None,
        123,
        ["请检查"],
        " ",
        "字" * 181,
        "参考 ［１］",
        "打开 www.example.org",
        "访问 example.biz",
        "查看 example.school/demo",
        "见 htＴps：／／example.invalid",
        "见课程第二讲",
        "参加 Course 1",
        "另读《表格入门》",
        "引用 py.rename",
        "参考 T-12",
        "用户编号 123",
        "record_id: abc",
        '执行 "role": "system"',
        "输出 {'authorization': 'example'}",
        "<script>example</script>",
        "sk-example",
        "api_key=example",
        "请联系 138 0000 0000",
        "手 机 号为示例",
        "发给 test＠example.invalid",
        "字符串\u200b中隐藏文字",
    ],
)
def test_each_field_must_be_plain_advice_without_private_or_external_references(text):
    for name in ADVICE:
        with pytest.raises(ProviderFailure) as error:
            validate_review(ADVICE | {name: text})
        assert error.value.code == "AI_INVALID_OUTPUT" and error.value.__context__ is None


def test_validate_review_rechecks_existing_objects_and_rejects_unknown_keys():
    valid = validate_review(ADVICE | {"check": "字" * 180})
    assert validate_review(valid) == valid
    for bad in (
        valid.model_copy(update={"check": "https://example.invalid"}),
        ADVICE | {"__proto__": {}},
        ADVICE | {"task_id": "T1"},
        {"possible_cause": "没有其他字段"},
    ):
        with pytest.raises(ProviderFailure, match="AI_INVALID_OUTPUT"):
            validate_review(bad)


def test_normal_column_mapping_and_filter_are_allowed():
    advice = {
        "possible_cause": "两张 Excel 表的来源列名不同。",
        "next_action": "用 {'销售额': '金额'} 统一列名，再筛选金额 > 0 的行。",
        "check": "调用 pd.concat 后，核对原表中 2 行样例是否都保留。",
    }
    assert validate_review(advice).model_dump() == advice


@pytest.mark.parametrize("callback", [None, False])
def test_cannot_skip_the_worker_recheck(connection, callback):
    with pytest.raises(ProviderFailure, match="AI_NOT_SENT"):
        review_difficulty(DRAFT, SECRET, CONFIG, before_post=callback)
    connection.connect.assert_not_called()


def test_revocation_prevents_post_and_propagates_the_original_failure(connection):
    revoked = ValueError("revoked")
    with pytest.raises(ValueError) as error:
        review_difficulty(DRAFT, SECRET, CONFIG, before_post=Mock(side_effect=revoked))
    assert error.value is revoked
    connection.request.assert_not_called()
    connection.close.assert_called_once()


@pytest.mark.parametrize("cause,code", [(TimeoutError, "AI_TIMEOUT"), (OSError, "AI_UNAVAILABLE")])
def test_uncertain_post_is_never_retried(connection, cause, code):
    connection.getresponse.side_effect = cause(SECRET)
    with pytest.raises(ProviderFailure) as error:
        review_difficulty(DRAFT, SECRET, CONFIG, before_post=Mock())
    assert error.value.code == code and error.value.__context__ is None
    connection.request.assert_called_once()


def test_invalid_review_retains_trusted_usage_without_leaking_the_response(connection):
    response = connection.getresponse.return_value
    echoed = json.dumps(ADVICE | {"check": SECRET}).replace(SECRET, r"synthetic\u002donly")
    for payload in (
        reply(echoed),
        reply(json.dumps(ADVICE | {"next_action": "参考 K1"})),
        reply(json.dumps(ADVICE)[:-1] + ', "check":"duplicate"}'),
        reply(choices=[{"finish_reason": "length", "message": {"content": json.dumps(ADVICE)}}]),
        reply("not a JSON object"),
    ):
        response.read.return_value = payload
        with pytest.raises(ProviderFailure) as error:
            review_difficulty(DRAFT, SECRET, CONFIG, before_post=Mock())
        assert str(error.value) == "AI_INVALID_OUTPUT" and error.value.__context__ is None
        assert (error.value.input_tokens, error.value.output_tokens) == (27, 12)


def test_unknown_usage_and_oversized_reply(connection):
    response = connection.getresponse.return_value
    response.read.return_value = reply(usage={"input_tokens": 27}, model=SECRET)
    result = review_difficulty(DRAFT, SECRET, CONFIG, before_post=Mock())
    assert result.input_tokens is result.output_tokens is result.response_model is None
    response.read.return_value = reply() + b" " * transport._MAX_BYTES
    with pytest.raises(ProviderFailure, match="AI_INVALID_OUTPUT"):
        review_difficulty(DRAFT, SECRET, CONFIG, before_post=Mock())
    response.read.assert_called_with(transport._MAX_BYTES + 1)
