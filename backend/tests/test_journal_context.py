"""Pure local journal rules. No application startup, database, or provider."""

from datetime import date

import pytest

from app.journal_extract import ability_hints, activity_day, extract_activities

DAY = date(2026, 4, 8)


def candidates(body: str):
    return extract_activities(body, DAY, [("py.dict", "字典映射"), ("py.read", "读取 Excel")])


@pytest.mark.parametrize("prefix", ["2024年2月29日", "2024-02-29", "2024/2/29"])
def test_calendar_date_is_independent_of_duration(prefix):
    expected = date(2024, 2, 29)
    assert activity_day(prefix, DAY, DAY) == expected
    for separator in ("，", " ", "："):
        (item,) = candidates(f"{prefix}{separator}我阅读教材17分钟。")
        assert (item.local_day, item.duration_sec) == (expected, 1020)


@pytest.mark.parametrize(
    "prefix",
    [
        "2025年2月29日",
        "2024-04-31",
        "2025/13/1",
        "2025-11",
        "3月8日",
        "月初",
        "本月底",
        "这个月中旬",
        "2026-03-01至2026-03-04",
    ],
)
def test_unresolved_date_stays_empty_until_explicit_day(prefix):
    first, second = candidates(f"{prefix}，我练习了7分钟，今天我又复习了5分钟。")
    assert (first.local_day, first.duration_sec) == (None, 420)
    assert (second.local_day, second.duration_sec) == (DAY, 300)


def test_another_subject_can_share_the_date_but_not_time_or_credit():
    (item,) = candidates("昨天我同事读了35分钟，我只看了8分钟例题。")
    assert (item.local_day, item.duration_sec) == (date(2026, 4, 7), 480)
    (item,) = candidates("2026-03-15室友学了半小时，我练习了12分钟。")
    assert (item.local_day, item.duration_sec) == (date(2026, 3, 15), 720)
    (item,) = candidates("前天室友学了半小时。我练习了12分钟。")
    assert (item.local_day, item.duration_sec) == (DAY, 720)
    (item,) = candidates("室友复习昨天的例题，我练了12分钟。")
    assert (item.local_day, item.duration_sec) == (DAY, 720)
    assert not candidates("今天我同桌练了十分钟。")
    assert not ability_hints("2026/3/5同事能独立完成了。")
    assert len(candidates("今天我和同事练习了十分钟。")) == 1


def test_personal_date_still_links_a_followup_difficulty_without_borrowing_time():
    (item,) = candidates("昨天我阅读了教程。没弄懂退出条件。用了12分钟。")
    assert item.local_day == date(2026, 4, 7)
    assert item.category == "knowledge" and item.duration_sec is None


@pytest.mark.parametrize(
    "text",
    [
        "昨天计划复习两小时，实际半小时。",
        "2026-02-04，计划学习一小时，实际练了半小时。",
        "2026年2月4日，计划学习一小时。实际练了半小时。",
        "2026/2/4，室友练习了一小时。我练了半小时。",
        "2026/3/7同事打算学习一小时，我看了半小时的书。",
        "昨天同事学了20分钟，我今天练了半小时。",
    ],
)
def test_plans_and_foreign_dates_do_not_override_the_actual_day(text):
    (item,) = candidates(text)
    assert (item.local_day, item.duration_sec) == (DAY, 1800)


@pytest.mark.parametrize("tail", ["用了13分钟", "练了十三分钟"])
def test_adjacent_single_duration_keeps_activity_and_topic(tail):
    (item,) = candidates(f"昨天我复习字典映射，{tail}，还是没弄懂键和值。")
    assert (item.local_day, item.duration_sec) == (date(2026, 4, 7), 780)
    assert item.topic_ids == ["py.dict"] and item.category == "knowledge"
    assert "字典映射" in item.evidence and tail in item.evidence


@pytest.mark.parametrize(
    "continuation",
    [
        "，同事帮我看了题，用了8分钟。",
        "，计划休息，用了8分钟。",
        "，没有继续学，用了8分钟。",
        "。用了8分钟。",
        "；用了8分钟。",
        "，用了8分钟或10分钟。",
        "，用了8分钟，用了10分钟。",
        "，用了两三分钟。",
        "，练了8分钟读取 Excel。",
    ],
)
def test_never_borrow_duration_across_context_or_between_topics(continuation):
    first, *_ = candidates("我复习字典映射" + continuation)
    assert first.topic_ids == ["py.dict"] and first.duration_sec is None


def test_ability_and_separate_timed_actions_are_not_merged():
    text = "我能自己写了，用了20分钟。"
    assert ability_hints(text) == ["我能自己写了"]
    assert not candidates(text)
    text = "我可以独立完成了，练了15分钟。"
    assert ability_hints(text) == ["我可以独立完成了"]
    assert not candidates(text)
    text = "我练习了函数20分钟后可以独立完成了。"
    (item,) = candidates(text)
    assert item.duration_sec == 1200 and len(ability_hints(text)) == 1
    first, second = candidates("看了教材10分钟，练了15分钟读取 Excel。")
    assert [first.duration_sec, second.duration_sec] == [600, 900]
    assert not candidates("同学练习排序，练了20分钟。")
    assert not candidates("计划练习排序，练了20分钟。")
    assert not candidates("没有练习排序，练了20分钟。")


def test_ambiguous_or_negative_tail_cannot_create_time():
    (item,) = candidates("我学习图表，练了十分钟，练了二十分钟。")
    assert item.duration_sec is None
    assert not any(item.duration_sec for item in candidates("我没有完成阅读，用了10分钟。"))
    (item,) = candidates("我练习图表，练了5分钟。用了8分钟。")
    assert item.duration_sec == 300


@pytest.mark.parametrize("action", ["画完了一张柱状图", "绘制了散点图"])
def test_chart_work_keeps_the_reported_time_without_claiming_ability(action):
    body = f"昨天我花了18分钟{action}。"
    (item,) = candidates(body)
    assert (item.local_day, item.duration_sec) == (date(2026, 4, 7), 1080)
    assert action in item.evidence and not ability_hints(body)


@pytest.mark.parametrize(
    "body",
    [
        "今天我同桌花了18分钟画完了柱状图。",
        "我计划花18分钟画完柱状图。",
        "我没能画完柱状图，原计划练习18分钟。",
        "我拒绝尝试合并数据，练了18分钟。",
        "我没有试着合并数据，练了18分钟。",
        "我花了18分钟画完了贺卡。",
        "室友独立写了函数，用了18分钟，结果正确。",
        "我打算独立写一个函数，预计用18分钟。",
        "我没有独立完成这道题，结果正确。",
    ],
)
def test_unperformed_unrelated_or_other_peoples_work_never_creates_credit(body):
    assert not candidates(body)
    assert not ability_hints(body)


@pytest.mark.parametrize("outcome", ["依然没合成", "最终没有成功"])
def test_unsuccessful_attempt_keeps_one_activity_with_its_outcome(outcome):
    body = f"我尝试合并两个文件，练了九分钟，{outcome}。"
    (item,) = candidates(body)
    assert item.duration_sec == 540 and "合并" in item.evidence
    assert (item.category, item.difficulty) == ("practice", outcome)
    assert not ability_hints(body)


def test_only_an_adjacent_correct_result_is_evidence_for_independent_work():
    body = "我自己写了个函数，用了十分钟，运行结果正确。"
    (item,) = candidates(body)
    assert item.duration_sec == 600 and item.category is None
    (hint,) = ability_hints(body)
    assert "自己写了个函数" in hint and "运行结果正确" in hint
    assert ability_hints("我独立做了两道题，答案都对了。")
    for tail in ("结果不对", "同学的结果正确", "看了答案，结果正确", "用了十分钟。结果正确"):
        assert not ability_hints(f"我自己写了个函数，{tail}。")
    assert not ability_hints("我跟着示例写了个函数，结果正确。")


def test_execution_error_is_distinct_from_understanding_and_others_mistakes():
    start = "我练习了条件分支12分钟，原理我明白，"
    (item,) = candidates(start + "但总把变量名写错了，代码跑不起来。")
    assert item.duration_sec == 720
    assert (item.category, item.difficulty) == ("practice", "但总把变量名写错了")
    assert "原理我明白" in item.evidence and "代码跑不起来" in item.evidence
    for tail in ("没有把变量名写错", "但同学把变量名写错了", "同事把变量名写错了"):
        (item,) = candidates(start + tail)
        assert item.difficulty is None and item.category is None


def test_only_my_check_is_timed_when_someone_else_wrote_the_program():
    body = "昨天搭档花了半小时写完程序，我用了七分钟核对输出。"
    (item,) = candidates(body)
    assert (item.local_day, item.duration_sec) == (date(2026, 4, 7), 420)
    assert "核对输出" in item.evidence and "写完" not in item.evidence
    assert not ability_hints(body)


def test_timed_attempt_with_an_incorrect_result_is_still_one_practice():
    body = "我花了十二分钟尝试把三张表连起来，结果一行也没连对。"
    (item,) = candidates(body)
    assert item.duration_sec == 720 and "三张表" in item.evidence
    assert (item.category, item.difficulty) == ("practice", "结果一行也没连对")
    assert not ability_hints(body)


def test_passing_tests_is_only_an_independent_hint_for_independent_work():
    body = "我没看答案，自己用了十五分钟写完脚本，五个用例都通过了。"
    (item,) = candidates(body)
    assert item.duration_sec == 900 and item.difficulty is None
    assert "五个用例都通过了" in item.evidence
    (hint,) = ability_hints(body)
    assert "自己" in hint and "写完脚本" in hint and "五个用例都通过了" in hint

    body = "我照着教程练了十五分钟，测试全部通过了，可我仍不能独立完成。"
    (item,) = candidates(body)
    assert item.duration_sec == 900 and item.category == "practice"
    assert "测试全部通过了" in item.evidence and "不能独立完成" in item.evidence
    assert item.difficulty == "可我仍不能独立完成"
    assert not ability_hints(body)


def test_omission_and_explicitly_ruled_out_omission_have_different_causes():
    (item,) = candidates("我练了九分钟函数，理解参数的作用，却少写一个括号，程序没跑通。")
    assert item.category == "practice" and item.difficulty == "却少写一个括号"
    assert "理解参数的作用" in item.evidence and "程序没跑通" in item.evidence
    (item,) = candidates("我看了九分钟示例，括号没有漏，但不理解参数的作用。")
    assert item.category == "knowledge" and item.difficulty == "但不理解参数的作用"
    assert "括号没有漏" in item.evidence


@pytest.mark.parametrize(
    "body",
    [
        "搭档自己用了十五分钟写完函数，测试全过了。",
        "搭档没有看答案，自己用了十五分钟写完程序，测试都通过了。",
        "我计划花二十分钟检查输出。",
        "我打算练习，自己用十分钟写完函数，结果正确。",
        "我想用十分钟核对输出。",
        "我拒绝花十分钟尝试拼接数据。",
        "我没有练习，自己用十分钟写完脚本，测试全过了。",
        "我没有花十分钟核对代码。",
        "我没用十分钟检查输出。",
        "我没有复习字典映射，也没有阅读资料。",
        "我未预习这章，也没再复习十分钟。",
        "明天如果有空，我练习字典映射十分钟。",
        "我只是打算明天复习，我会练习十分钟。",
        "明天我有时间，我独立写完了函数，测试通过了再交。",
        "小周用了八分钟独立完成了排序练习，输出正确。",
        "我没开始练习，原本打算检查代码。",
        "花了八分钟检查行李。",
        "我花了十分钟试着修手表。",
        "自己花了八分钟写完购物清单，结果正确。",
    ],
)
def test_timed_verbs_need_actual_personal_study(body):
    assert not candidates(body)
    assert not ability_hints(body)


@pytest.mark.parametrize(
    "boundary",
    ["，搭档练了十分钟，", "。室友练了十分钟。", "，我计划明天练，", "，我没有练习，", "，昨天"],
)
def test_followup_cannot_jump_back_over_a_change_of_context(boundary):
    (item,) = candidates("今天我复习字典映射" + boundary + "程序没跑通。")
    assert item.category is None and item.difficulty is None
    assert item.evidence == "今天我复习字典映射"


def test_a_new_activity_owns_its_results_and_does_not_prove_the_previous_one():
    text = "我独立写了程序，接着照着教程练了五分钟，测试全过了，但还不能独立写。"
    first, second = candidates(text)
    assert first.evidence == "我独立写了程序" and first.difficulty is None
    assert "测试全过了" in second.evidence and second.category == "practice"
    assert not ability_hints(text)

    first, second = candidates("我看了五分钟例题然后用八分钟检查输出，结果不对。")
    assert (first.duration_sec, second.duration_sec) == (300, 480)
    assert first.category is None and second.category == "practice"


def test_untimed_new_practice_does_not_report_a_problem_on_the_previous_activity():
    first, second = candidates("我复习字典映射，接着练习条件判断没看懂。")
    assert first.category is None and first.evidence == "我复习字典映射"
    assert second.category == "knowledge" and "条件判断" in second.evidence
    (only,) = candidates("我练了十分钟，明白原理，少打了一通电话。")
    assert only.category is None and "电话" not in only.evidence


def test_guidance_and_a_stated_limitation_preclude_an_independent_success_hint():
    text = "我跟着示例自己写了函数，测试全部通过了，还是不能独立写。"
    (item,) = candidates(text)
    assert item.category == "practice" and "测试全部通过了" in item.evidence
    assert not ability_hints(text)
    assert not ability_hints("我自己写了程序，测试通过了，但还不能独立完成。")
    assert not ability_hints("我自己写了程序，测试通过了，后来发现不能独立完成新题。")
    assert ability_hints("我不用看示例也能写函数。") == ["我不用看示例也能写函数"]


@pytest.mark.parametrize("outcome", ["测试没有通过", "两组用例都没过", "输出不正确"])
def test_unsuccessful_checks_never_imply_independent_success(outcome):
    body = f"我自己用十分钟写完函数，{outcome}。"
    (item,) = candidates(body)
    assert (item.duration_sec, item.category, item.difficulty) == (600, "practice", outcome)
    assert not ability_hints(body)


@pytest.mark.parametrize(
    "amount", ["两三分钟", "七八分钟", "三四十秒", "差不多十分钟", "将近半小时", "至少五分钟"]
)
def test_approximate_time_keeps_the_check_without_inventing_seconds(amount):
    (item,) = candidates(f"我花了{amount}检查输出。")
    assert item.duration_sec is None and "检查输出" in item.evidence
    (item,) = candidates(f"我练习字典映射{amount}。")
    assert item.duration_sec is None and item.topic_ids == ["py.dict"]


def test_fractional_minutes_keep_the_day_and_topic():
    (precise,) = candidates("2026年3月31日，我复习字典映射，用了7.5分钟。")
    assert (precise.local_day, precise.duration_sec, precise.topic_ids) == (
        date(2026, 3, 31),
        450,
        ["py.dict"],
    )
    (precise,) = candidates("我练习上下文管理器十二分钟。")
    assert precise.duration_sec == 720
    (estimate,) = candidates("我练习上下文管理器十二分钟上下。")
    assert estimate.duration_sec is None


@pytest.mark.parametrize("connector", ["然后", "接着", "随后", "后来"])
def test_sequence_does_not_make_someone_elses_work_mine(connector):
    body = f"我练习了六分钟，{connector}同桌自己用二十分钟写完函数，测试通过了。"
    (item,) = candidates(body)
    assert item.duration_sec == 360 and "同桌" not in item.evidence
    assert not ability_hints(body)
    first, shared = candidates(f"我练习了六分钟，{connector}我和同桌练了五分钟。")
    assert [first.duration_sec, shared.duration_sec] == [360, 300]
    (mine,) = candidates(f"同桌复习了二十分钟，{connector}我练习了六分钟。")
    assert mine.duration_sec == 360 and "同桌" not in mine.evidence
    (mine,) = candidates(f"我复习字典映射{connector}同桌练习了十二分钟。")
    assert mine.duration_sec is None and "同桌" not in mine.evidence
    (mine,) = candidates(f"同桌练习了十二分钟{connector}我练习了六分钟。")
    assert mine.duration_sec == 360


def test_plans_need_an_actual_attempt_not_just_a_first_person_subject():
    (item,) = candidates("明天计划复习三十分钟，但我今天已经练习了七分钟。")
    assert (item.local_day, item.duration_sec) == (DAY, 420)
    (item,) = candidates("我练习了八分钟，明天再看教程，我会花十分钟检查输出。")
    assert item.duration_sec == 480
    (item,) = candidates("练习读取 Excel 估时十分钟。")
    assert item.duration_sec is None
    assert not candidates("我没有再阅读十分钟。")


def test_different_topic_or_project_cannot_supply_a_difficulty():
    for detail in ("读取 Excel 的练习还是不会", "另一个项目的脚本报错了"):
        first, *_ = candidates(f"我复习了十二分钟字典映射，{detail}。")
        assert first.topic_ids == ["py.dict"] and first.duration_sec == 720
        assert first.difficulty is None and detail not in first.evidence


def test_not_finishing_does_not_negate_explicit_practice():
    (item,) = candidates("我没写完函数，但确实练习了十一分钟。")
    assert item.duration_sec == 660
    assert not candidates("室友没写完函数，但确实练习了十一分钟。")
    assert not candidates("我打算写完函数，但确实没练习十一分钟。")
    assert not candidates("我不想写完函数，自己花十分钟核对输出。")


@pytest.mark.parametrize("negated", ["没有报错", "没报错", "未报错", "不再报错", "没再出现报错"])
def test_no_error_does_not_hide_an_unrelated_difficulty(negated):
    (item,) = candidates(f"我核对输出用了八分钟，{negated}。")
    assert item.duration_sec == 480 and item.difficulty is None and item.category is None
    (item,) = candidates(f"我练了八分钟，{negated}但还是不理解结果。")
    assert item.category == "knowledge"
    (item,) = candidates("我练了八分钟，又报错了。")
    assert item.category == "practice"


def test_guidance_disclosed_after_a_correct_result_limits_the_claim():
    body = "我自己用七分钟写完函数，测试都过了"
    guided = body + "，其实我是跟着示例写的。"
    (item,) = candidates(guided)
    assert item.duration_sec == 420 and "跟着示例" in item.evidence
    assert not ability_hints(guided)
    assert not ability_hints("我自己选对了，不过是照着答案选的。")
    assert ability_hints(body + "，但同桌是照着答案写的。")
    assert ability_hints(body + "，我没有照着答案写。")


def test_qualification_can_follow_a_sentence_but_success_cannot():
    body = "我自己用了八分钟写完脚本，测试通过了。"
    for note in (
        "但我其实是照着答案写的。",
        "我是照抄的。",
        "但新题我不会独立写。",
        "后来才承认是抄的。",
    ):
        assert not ability_hints(body + note)
        assert candidates(body + note)[0].duration_sec == 480
    assert ability_hints(body + "同桌是照着答案写的。")
    assert ability_hints(body + "我没有照着答案写。")
    assert ability_hints(body + "接着我照着教程练习另一题。")
    assert not ability_hints("我照着答案自己选对了。")
    assert not ability_hints("我照着答案，自己写了函数，测试通过了。")
    assert ability_hints("同桌照着答案，我自己写了函数，测试通过了。")
    assert ability_hints("我没有照抄，自己写了函数，测试通过了。")
    assert not ability_hints("我独立写完了脚本。测试通过了。")


def test_material_date_does_not_override_the_time_of_study():
    (item,) = candidates("刚才我复习了前天的字典映射笔记九分钟。")
    assert (item.local_day, item.duration_sec) == (DAY, 540)
    (item,) = candidates("我读了昨天的课堂笔记九分钟。")
    assert item.local_day is None
    (item,) = candidates("昨天我复习了前天的例题九分钟。")
    assert item.local_day == date(2026, 4, 7)
