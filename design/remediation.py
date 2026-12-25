"""Error-tag remediation state machine for SkillPath 2.0 coach mode.

open -> (practice + retest pass) -> resolved
     -> (retest fail, round < 2) -> open (round + 1)
     -> (retest fail, round = 2) -> escalated
"""

from datetime import timedelta
from uuid import uuid4

MAX_ROUNDS = 2

# Deterministic micro-explanations, one per error tag. No model call.
MISCONCEPTION_NOTES = {
    'range_stop_included': 'range(start, stop) 不包含 stop。range(9, 0, -3) 依次产生 9、6、3，下一步是 0 等于 stop，因此停止。',
    'range_start_ignored': 'range(start, stop) 从 start 开始，不是从 0 开始。',
    'range_order_reversed': '负步长时结果按从大到小排列，不要写成升序。',
    'range_equal_endpoints_one_value': 'start 与 stop 相等时 range 为空，结果应是空列表 []。',
    'for_iterates_indices': 'for x in 列表 中 x 是元素本身，不是下标。',
    'for_drops_repeated_value': '列表里的重复元素会按原位置逐个遍历，不能去重。',
    'for_repeats_first_value': '第 n 次循环得到的是第 n 个元素，不是第一个元素。',
    'for_empty_runs_once': '空序列不会进入循环体，循环体执行 0 次。',
    'no_response': '这一题没有作答。空白题计 0 分并记为漏答，请先补上答案。',
    'unclassified': '这道题的作答没有匹配到已知错因，请先对照原题与标准答案核对。',
    'print_mul': 'print(a + b) 输出的是和，不是积。',
    'print_sub': 'print(a + b) 输出的是和，不是差。',
    'double_convert': '把字符串转换成整数一次就够了，不要重复转换。',
    'no_convert': 'input() 得到的是字符串，需要 int() 才能参与数值运算。',
    'string_repeat': 'int("7") 得到整数 7，乘 n 是数值乘法，不是字符串重复。',
    'addition': 'int("7") * n 是乘法，不是加法。',
    'rebind_confusion': 'b = a 复制的是当时的值；之后修改 a 不会改变 b。',
    'sum_confusion': 'b 保存的是赋值那一刻 a 的值，不是两个变量的和。',
    'keyword_as_name': 'class 是 Python 关键字，不能用作变量名。',
    'digit_start': '变量名不能以数字开头。',
    'true_division': '// 是整除，/ 才是得到浮点数的真除法。',
    'remainder': '% 求余，// 求整除。',
    'subtract': '% 求余，不是相减。',
    'floor_div': '% 求余，不是整除。',
    'left_to_right': '先乘除后加减，b * c 先算。',
    'index_as_char': '下标只是位置，题目问的是该位置的字符。',
    'off_by_one': '从 0 开始数下标，注意不要多算一位。',
    'includes_end': '切片 text[start:end] 不包含 end。',
    'ignores_start': '切片从 start 开始，不是从 0 开始。',
    'sum_lengths': '拼接后的长度是两段长度相加，先拼接再取长度。',
    'and_wrong': '两个比较都为真时 and 才为 True。',
    'not_equal': '== 比较相等，!= 比较不等。',
    'negation_missing': 'not 会把 True 和 False 对调。',
    'first_instead_of_last': '-1 取最后一个元素，不是第一个。',
    'middle': '最后一个元素用 -1 或 len-1 取。',
    'off_by_one_len': 'len() 返回元素个数，空列表是 0。',
    'single_item': '列表 [a, b] 有两个元素。',
    'semicolon': 'if 条件行以冒号结尾，不是分号。',
    'comma': 'if 条件行以冒号结尾，不是逗号。',
    'wrong_branch': '条件为假时执行 else 分支。',
    'parens': 'Python 用缩进表示代码块，不用括号。',
    'braces': 'Python 用缩进表示代码块，不用花括号。',
    'then': 'elif 用来继续检查其他条件。',
    'switch': 'Python 用 elif，没有 switch 关键字。',
    'takes_elif': '只有第一个为真的分支会执行。',
    'takes_else': '只要 if 条件为真，就执行 if 分支。',
    'missing_comma': '拼接时注意逗号和空格。',
    'returns_string': '返回的是整数，不是字符串。',
    'no_response_len': '空白题计 0 分，请补上答案。',
}


def note_for(error_tag):
    return MISCONCEPTION_NOTES.get(error_tag, '请对照原题与标准答案，核对这一题的思路。')


def open_remediation(data, *, error_tag, skill_id, quiz_id, now, difficulty=2.0):
    """Open (or reuse) a remediation for one (skill, error_tag)."""
    store = data.setdefault('remediations', {})
    for existing in store.values():
        if existing['skill_id'] == skill_id and existing['error_tag'] == error_tag and existing['status'] == 'open':
            return existing
    remediation_id = 'rem-' + uuid4().hex[:16]
    remediation = {
        'id': remediation_id, 'error_tag': error_tag, 'skill_id': skill_id, 'quiz_id': quiz_id,
        'status': 'open', 'round': 1, 'opened_at': now.isoformat(), 'resolved_at': None,
        'explanation': note_for(error_tag), 'practice_quiz_ids': [], 'retest_quiz_id': None,
        'history': [],
    }
    store[remediation_id] = remediation
    return remediation


def start_round(data, remediation_id):
    remediation = data['remediations'][remediation_id]
    return remediation


def submit_retest(data, remediation, passed, now):
    """Record one retest result and advance the state machine."""
    record = {'round': remediation['round'], 'at': now.isoformat(), 'passed': bool(passed)}
    remediation['history'].append(record)
    if passed:
        remediation['status'] = 'resolved'
        remediation['resolved_at'] = now.isoformat()
        return remediation
    if remediation['round'] >= MAX_ROUNDS:
        remediation['status'] = 'escalated'
        return remediation
    remediation['round'] += 1
    remediation['practice_quiz_ids'] = []
    remediation['retest_quiz_id'] = None
    return remediation


def resolved(data, remediation_id):
    remediation = data.get('remediations', {}).get(remediation_id)
    return bool(remediation and remediation['status'] == 'resolved')


def remediation_view(remediation, skill_name=None):
    return {
        'id': remediation['id'], 'error_tag': remediation['error_tag'], 'skill_id': remediation['skill_id'],
        'status': remediation['status'], 'round': remediation['round'], 'max_rounds': MAX_ROUNDS,
        'opened_at': remediation['opened_at'], 'resolved_at': remediation['resolved_at'],
        'explanation': remediation['explanation'], 'practice_quiz_ids': list(remediation['practice_quiz_ids']),
        'retest_quiz_id': remediation['retest_quiz_id'], 'history': list(remediation['history']),
    }
