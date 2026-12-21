"""Versioned questions and first-response marking for the single-learner PoC."""

import re
from copy import deepcopy

VERSION = 'v1'
# Content IDs stay stable. Each issued question also freezes its parser and scoring key.
RUBRIC_VERSION = 'v2'
SUPPORTED_RUBRICS = ('v1', 'v2')
PILOT_TOPICS = ('K10', 'K09')

STOP = ('range-stop-boundary', 'range 停止边界')
LOOP = ('for-given-sequence', '给定序列上的 for 循环')

ERROR_LABELS = {
    'range_stop_included': '把停止值算入',
    'range_start_ignored': '忽略显式起点',
    'range_order_reversed': '倒序结果写成升序',
    'range_equal_endpoints_one_value': '起止相等时仍生成一个值',
    'for_iterates_indices': '把下标写成循环变量的值',
    'for_drops_repeated_value': '漏掉重复的元素',
    'for_repeats_first_value': '把指定轮次的值写成首元素',
    'for_empty_runs_once': '认为空序列会执行一次',
    'no_response': '未作答',
    'unclassified': '待人工复核',
}


def item(key, text, answer, concept, *mistakes):
    return {
        'id': key, 'version': VERSION, 'rubric_version': RUBRIC_VERSION, 'text': text,
        'answer_kind': 'integer_list' if isinstance(answer, list) else 'integer',
        'answer': answer, 'concept': {'id': concept[0], 'label': concept[1]},
        'mistakes': [{'response': response, 'tag': tag} for response, tag in mistakes],
    }


FORMS = {
    'K10-I': (
        item('K10-I01', '按顺序写出 list(range(2, 6)) 的结果。', [2, 3, 4, 5], STOP,
             ([2, 3, 4, 5, 6], 'range_stop_included'), ([0, 1, 2, 3, 4, 5], 'range_start_ignored')),
        item('K10-I02', '按顺序写出 list(range(8, 2, -2)) 的结果。', [8, 6, 4], STOP,
             ([8, 6, 4, 2], 'range_stop_included'), ([4, 6, 8], 'range_order_reversed')),
        item('K10-I03', '按顺序写出 list(range(7, 7)) 的结果。', [], STOP,
             ([7], 'range_equal_endpoints_one_value')),
    ),
    'K10-D': (
        item('K10-D01', '标签生成器用 range(start, stop) 生成编号。某批的起点是 4、停止值是 8，按顺序写出实际生成的所有编号。',
             [4, 5, 6, 7], STOP, ([4, 5, 6, 7, 8], 'range_stop_included'),
             ([0, 1, 2, 3, 4, 5, 6, 7], 'range_start_ignored')),
        item('K10-D02', '日志工具使用 range(9, 0, -3) 选取要回查的序号。按实际回查顺序写出所有序号。',
             [9, 6, 3], STOP, ([9, 6, 3, 0], 'range_stop_included'), ([3, 6, 9], 'range_order_reversed')),
        item('K10-D03', '馆藏系统用 range(start, stop) 生成编号。本批配置的 start 和 stop 都是 6，写出实际生成的所有编号。',
             [], STOP, ([6], 'range_equal_endpoints_one_value')),
    ),
    'K09-I': (
        item('K09-I01', '执行 for mark in [7, 4, 7]: print(mark)。写出每次进入循环体时 mark 的值，按执行先后排列。',
             [7, 4, 7], LOOP, ([0, 1, 2], 'for_iterates_indices'), ([7, 4], 'for_drops_repeated_value')),
        item('K09-I02', '运行 for value in [4, 8, 6]: print(value)。只写出第 3 次调用 print 时打印的值。',
             6, LOOP, (4, 'for_repeats_first_value')),
        item('K09-I03', '执行 for name in []: print(name)，循环体执行几次？', 0, LOOP, (1, 'for_empty_runs_once')),
    ),
    'K09-D': (
        item('K09-D01', '已知 items = [5, 2, 5]。运行 for code in items: print(code) 时，依次为 code 赋哪些值？',
             [5, 2, 5], LOOP, ([0, 1, 2], 'for_iterates_indices'), ([5, 2], 'for_drops_repeated_value')),
        item('K09-D02', '标签按 tiles = [6, 2, 7] 给定，程序执行 for tile in tiles: print(tile)。只写出第 3 次打印的标签值。',
             7, LOOP, (6, 'for_repeats_first_value')),
        item('K09-D03', '待扫描清单 pending = []。程序执行 for task in pending: print("待扫描")。共打印几条提醒？',
             0, LOOP, (1, 'for_empty_runs_once')),
    ),
}

PRACTICE = {
    'K10': {
        'range_stop_included': item('K10-P01', '按顺序写出 list(range(12, 3, -3)) 的结果。',
                                    [12, 9, 6], STOP, ([12, 9, 6, 3], 'range_stop_included')),
        'range_start_ignored': item('K10-P02', '按顺序写出 list(range(5, 8)) 的结果。', [5, 6, 7], STOP,
                                    ([0, 1, 2, 3, 4, 5, 6, 7], 'range_start_ignored')),
        'range_order_reversed': item('K10-P03', '按顺序写出 list(range(11, 2, -3)) 的结果。', [11, 8, 5], STOP,
                                     ([5, 8, 11], 'range_order_reversed')),
        'range_equal_endpoints_one_value': item('K10-P04', '按顺序写出 list(range(9, 9)) 的结果。', [], STOP,
                                                 ([9], 'range_equal_endpoints_one_value')),
    },
    'K09': {
        'for_iterates_indices': item('K09-P01', '执行 for value in [9, 6, 9]: print(value)，按顺序写出打印的值。',
                                    [9, 6, 9], LOOP, ([0, 1, 2], 'for_iterates_indices'), ([9, 6], 'for_drops_repeated_value')),
        'for_repeats_first_value': item('K09-P02', '执行 for value in [9, 6, 8]: print(value)，第 3 次打印什么？',
                                        8, LOOP, (9, 'for_repeats_first_value')),
        'for_empty_runs_once': item('K09-P03', '执行 for value in []: print(value)，共打印几次？',
                                    0, LOOP, (1, 'for_empty_runs_once')),
    },
}
PRACTICE['K09']['for_drops_repeated_value'] = PRACTICE['K09']['for_iterates_indices']

INTEGER = r'[+-]?[0-9]{1,12}'
LIST = re.compile(rf'{INTEGER}(?:(?:\s*[,，、]\s*|\s+){INTEGER})*')
BRACKETS = {'[': ']', '［': '］', '【': '】', '(': ')', '（': '）'}
EMPTY_LIST = {'空列表', '空序列', '没有任何值', '没有值'}
EMPTY_LIST_V2 = EMPTY_LIST | {'不生成任何整数', '不生成任何值', '没有元素', '无元素'}
# Only map the supported glyphs. General Unicode folding would also accept e.g. superscripts.
WIDTH_TABLE = str.maketrans('０１２３４５６７８９＋－;；', '0123456789+-,,')


class UnsupportedRubric(ValueError):
    """An ungraded snapshot requires a marking rule unavailable in this build."""


def normalize(response, answer_kind, rubric_version=RUBRIC_VERSION):
    """Parse one complete answer. Never extract a plausible answer from mixed text."""
    if rubric_version not in SUPPORTED_RUBRICS:
        raise UnsupportedRubric(rubric_version)
    if not valid_response(response, answer_kind):
        return None
    if not isinstance(response, str):
        return response
    text = response.strip()
    if rubric_version == 'v2':
        text = text.translate(WIDTH_TABLE)
    if answer_kind == 'integer':
        if rubric_version == 'v2' and re.fullmatch(r'[零〇](?:\s*[次条])?', text):
            return 0
        match = re.fullmatch(rf'({INTEGER})(?:\s*(?:次|条))?', text)
        return int(match[1]) if match else None
    if text in (EMPTY_LIST_V2 if rubric_version == 'v2' else EMPTY_LIST):
        return []
    if text and text[0] in BRACKETS and text[-1] == BRACKETS[text[0]]:
        text = text[1:-1].strip()
        if not text:
            return []
    if not LIST.fullmatch(text):
        return None
    return [int(value) for value in re.findall(INTEGER, text)]


def valid_response(value, kind):
    if value is None or (isinstance(value, str) and len(value) <= 400):
        return True
    if kind == 'integer':
        return type(value) is int and abs(value) < 10**12
    return isinstance(value, list) and len(value) <= 100 and all(
        type(number) is int and abs(number) < 10**12 for number in value
    )


def grade(question, response):
    # Untagged in-flight papers were issued before the v2 grammar existed.
    rubric = question.get('rubric_version', 'v1')
    blank = response is None or (isinstance(response, str) and not response.strip())
    normalized = normalize(response, question['answer_kind'], rubric)
    correct = normalized is not None and normalized == question['answer']
    tag = None
    if blank:
        tag = 'no_response'
    elif not correct:
        matches = {item['tag'] for item in question['mistakes']
                   if normalized is not None and normalized == item['response']}
        tag = matches.pop() if len(matches) == 1 else 'unclassified'
    graded = {
        'id': question['id'], 'version': question['version'], 'first_response': deepcopy(response),
        'rubric_version': rubric, 'needs_review': tag == 'unclassified',
        'text': question['text'],
        'expected': question['answer'], 'correct': correct, 'error_tag': tag, 'concept': question['concept'],
    }
    if tag and tag not in ('no_response', 'unclassified'):
        graded['signal'] = {'id': tag, 'label': ERROR_LABELS[tag]}
    return graded


def form(topic, cohort):
    key = f'{topic}-{cohort}'
    return f'{key}@{VERSION}', deepcopy(list(FORMS[key]))


def practice_form(topic, tag):
    question = PRACTICE[topic][tag]
    return f"{question['id']}@{VERSION}", [deepcopy(question)]


def public_question(question):
    keys = ('id', 'version', 'text', 'answer_kind') if 'answer_kind' in question else ('id', 'text', 'options')
    public = {key: question[key] for key in keys}
    rubric = question.get('rubric_version', 'v1')
    if 'answer_kind' in question and rubric in SUPPORTED_RUBRICS:
        public['rubric_version'] = rubric
    return public
