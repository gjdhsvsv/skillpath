"""Programmatic item templates for the SkillPath 2.0 coach mode.

Every template is a pure function of (rng, scaffold). The same seed always
produces the same item, so a frozen snapshot and its retry are reproducible.
Short items (L0/L1) reuse pilot_questions.grade; code items (L2-L4) are graded
by sandbox.run_item against hidden tests.
"""

import hashlib
import random
from copy import deepcopy

VERSION = 'v1'
RUBRIC_VERSION = 'v2'
SHORT_SCAFFOLDS = ('L0', 'L1')
CODE_SCAFFOLDS = ('L2', 'L3', 'L4')

CONCEPTS = {
    'print': {'id': 'print-output', 'label': '输出与返回'},
    'type': {'id': 'value-type', 'label': '值与类型'},
    'div': {'id': 'floor-division', 'label': '整除'},
    'rem': {'id': 'remainder', 'label': '求余'},
    'str': {'id': 'string-index', 'label': '字符串索引'},
    'slice': {'id': 'slice-end', 'label': '切片边界'},
    'bool': {'id': 'boolean-and', 'label': '逻辑运算'},
    'list': {'id': 'list-index', 'label': '列表索引'},
    'if': {'id': 'if-syntax', 'label': '条件语句'},
    'elif': {'id': 'elif-syntax', 'label': '多条件语法'},
    'loop': {'id': 'loop-values', 'label': '循环变量与元素'},
    'range': {'id': 'range-stop', 'label': '停止边界'},
}


def _short(prompt, answer, misconceptions, concept):
    kind = 'integer' if isinstance(answer, int) else 'integer_list'
    return {
        'kind': 'predict_output', 'prompt': prompt, 'starter': '',
        'visible_tests': [], 'hidden_tests': [], 'solution': str(answer),
        'hints': ['先按顺序逐步算一遍。', '注意边界值是否包含。', '把结果写成标准整数或整数列表格式。'],
        'misconceptions': misconceptions, 'concept': concept,
        'answer': answer, 'answer_kind': kind, 'function': None,
    }


def _code(function, prompt, starter, visible, hidden, solution, hints, misconceptions, concept):
    return {
        'kind': 'write_function', 'prompt': prompt, 'starter': starter,
        'visible_tests': visible, 'hidden_tests': hidden, 'solution': solution,
        'hints': hints, 'misconceptions': misconceptions, 'concept': concept,
        'answer': None, 'answer_kind': 'code', 'function': function,
    }


def _t(expr, expected):
    return {'input': expr, 'expected': str(expected)}


# --------------------------------------------------------------------------
# K01 print / input
# --------------------------------------------------------------------------
def print_output(rng, scaffold):
    a, b = rng.randint(1, 20), rng.randint(1, 20)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'执行 print({a} + {b}) 会输出什么整数？', a + b,
                      {str(a * b): 'print_mul', str(a - b): 'print_sub'}, CONCEPTS['print'])
    name = rng.choice(['Ada', 'Lin', 'Bo'])
    return _code(
        'greeting',
        '编写函数 greeting(name)，返回字符串 "Hello, " 加上 name。',
        'def greeting(name):\n    # 在这里写你的代码\n    pass\n',
        [_t(f'greeting("{name}")', 'Hello, ' + name)],
        [_t('greeting("Ada")', 'Hello, Ada'), _t('greeting("Lin")', 'Hello, Lin'),
         _t('greeting("Bo")', 'Hello, Bo')],
        'def greeting(name):\n    return "Hello, " + name\n',
        ['用 + 拼接字符串。', '注意逗号后面有一个空格。', 'return "Hello, " + name'],
        {'Hello Ada': 'missing_comma', 'Ada': 'ignores_prefix'}, CONCEPTS['print'])


def input_type(rng, scaffold):
    text = str(rng.randint(10, 99))
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'x = input() 得到 "{text}"，执行 int(x) + 1 的结果是？', int(text) + 1,
                      {int(text) + 2: 'double_convert', int(text): 'no_convert'}, CONCEPTS['type'])
    return _code(
        'to_int',
        '编写函数 to_int(text)，把字符串 text 转成整数并返回。',
        'def to_int(text):\n    # 在这里写你的代码\n    pass\n',
        [_t('to_int("42")', 42)],
        [_t(f'to_int("{text}")', int(text)), _t('to_int("7")', 7), _t('to_int("100")', 100)],
        'def to_int(text):\n    return int(text)\n',
        ['input() 得到的是字符串。', '用 int() 转换。', 'return int(text)'],
        {'"42"': 'returns_string'}, CONCEPTS['type'])


def input_convert(rng, scaffold):
    n = rng.randint(2, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'执行 int("7") * {n} 的结果是？', 7 * n,
                      {str(n) + '7': 'string_repeat', str(7 + n): 'addition'}, CONCEPTS['type'])
    return _code(
        'read_number',
        '编写函数 read_number(text)，把字符串 text 转成整数再乘以 2 返回。',
        'def read_number(text):\n    # 在这里写你的代码\n    pass\n',
        [_t('read_number("5")', 10)],
        [_t(f'read_number("{n}")', n * 2), _t('read_number("0")', 0), _t('read_number("12")', 24)],
        'def read_number(text):\n    return int(text) * 2\n',
        ['先 int() 再乘 2。', '不要直接拼接字符串。', 'return int(text) * 2'],
        {f'"{n}{n}"': 'string_repeat'}, CONCEPTS['type'])


# --------------------------------------------------------------------------
# K02 values / assignment / identifiers
# --------------------------------------------------------------------------
def value_type(rng, scaffold):
    text = str(rng.randint(1, 9))
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'x = "{text}"，执行 int(x) + 2 的结果是？', int(text) + 2,
                      {int(text + text) if int(text + text) < 10**6 else -1: 'string_repeat',
                       int(text): 'no_convert'}, CONCEPTS['type'])
    n = rng.randint(1, 9)
    return _code(
        'double',
        '编写函数 double(value)，返回 value 的 2 倍。',
        'def double(value):\n    # 在这里写你的代码\n    pass\n',
        [_t('double(3)', 6)],
        [_t(f'double({n})', n * 2), _t('double(0)', 0), _t('double(7)', 14)],
        'def double(value):\n    return value * 2\n',
        ['直接返回值乘 2。', '注意是返回不是打印。', 'return value * 2'],
        {'"33"': 'string_repeat'}, CONCEPTS['type'])


def assignment_rebind(rng, scaffold):
    a, c = rng.randint(1, 9), rng.randint(10, 30)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'a = {a}\nb = a\na = {c}\nb 的值是？', a,
                      {str(c): 'rebind_confusion', str(a + c): 'sum_confusion'}, CONCEPTS['type'])
    return _code(
        'after_rebind',
        '编写函数 after_rebind(a, b)，先执行 a = b，再返回 a。',
        'def after_rebind(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('after_rebind(1, 2)', 2)],
        [_t(f'after_rebind({a}, {c})', c), _t('after_rebind(5, 5)', 5), _t('after_rebind(0, 9)', 9)],
        'def after_rebind(a, b):\n    a = b\n    return a\n',
        ['重新赋值后 a 指向 b 的值。', '返回新的 a。', 'a = b; return a'],
        {}, CONCEPTS['type'])


def identifiers(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('下列哪个可以作为 Python 变量名？1=class 2=total_count 3=2count', 2,
                      {'1': 'keyword_as_name', '3': 'digit_start'}, CONCEPTS['type'])
    return _code(
        'is_valid_name',
        '编写函数 is_valid_name(name)，合法变量名返回 True，否则返回 False。'
        '合法：非空、首字符是字母或下划线、其余是字母数字下划线、不是关键字 class。',
        'def is_valid_name(name):\n    # 在这里写你的代码\n    pass\n',
        [_t('is_valid_name("total_count")', True)],
        [_t('is_valid_name("class")', False), _t('is_valid_name("2count")', False),
         _t('is_valid_name("_ok")', True), _t('is_valid_name("a1")', True)],
        'KEYWORDS = {"False","None","True","and","as","assert","async","await","break","class",\n'
        '            "continue","def","del","elif","else","except","finally","for","from","global",\n'
        '            "if","import","in","is","lambda","nonlocal","not","or","pass","raise","return",\n'
        '            "try","while","with","yield"}\n\n'
        'def is_valid_name(name):\n'
        '    if not isinstance(name, str) or not name or name in KEYWORDS:\n'
        '        return False\n'
        '    if not (name[0].isalpha() or name[0] == "_"):\n'
        '        return False\n'
        '    return all(ch.isalnum() or ch == "_" for ch in name)\n',
        ['首字符不能是数字。', '关键字不能做变量名。', '逐个字符检查'],
        {}, CONCEPTS['type'])


# --------------------------------------------------------------------------
# K03 arithmetic
# --------------------------------------------------------------------------
def floor_div(rng, scaffold):
    a, b = rng.randint(10, 50), rng.randint(2, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'{a} // {b} 的结果是？', a // b,
                      {str(a / b): 'true_division', str(a % b): 'remainder'}, CONCEPTS['div'])
    return _code(
        'floor_div',
        '编写函数 floor_div(a, b)，返回 a 整除 b 的结果。',
        'def floor_div(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('floor_div(17, 5)', 3)],
        [_t(f'floor_div({a}, {b})', a // b), _t('floor_div(7, 3)', 2), _t('floor_div(8, 4)', 2)],
        'def floor_div(a, b):\n    return a // b\n',
        ['整除用 //。', '不要用 /，它得到浮点数。', 'return a // b'],
        {}, CONCEPTS['div'])


def remainder(rng, scaffold):
    a, b = rng.randint(10, 50), rng.randint(2, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'{a} % {b} 的结果是？', a % b,
                      {str(a // b): 'floor_div', str(a - b): 'subtract'}, CONCEPTS['rem'])
    return _code(
        'remainder',
        '编写函数 remainder(a, b)，返回 a 除以 b 的余数。',
        'def remainder(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('remainder(17, 5)', 2)],
        [_t(f'remainder({a}, {b})', a % b), _t('remainder(7, 3)', 1), _t('remainder(8, 4)', 0)],
        'def remainder(a, b):\n    return a % b\n',
        ['求余用 %。', '不是整除。', 'return a % b'],
        {}, CONCEPTS['rem'])


def operator_order(rng, scaffold):
    a, b, c = rng.randint(1, 9), rng.randint(2, 9), rng.randint(2, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'{a} + {b} * {c} 的结果是？', a + b * c,
                      {str((a + b) * c): 'left_to_right'}, CONCEPTS['div'])
    return _code(
        'precedence',
        '编写函数 precedence(a, b, c)，返回 a + b * c 的值。',
        'def precedence(a, b, c):\n    # 在这里写你的代码\n    pass\n',
        [_t('precedence(2, 3, 4)', 14)],
        [_t(f'precedence({a}, {b}, {c})', a + b * c), _t('precedence(1, 1, 1)', 2)],
        'def precedence(a, b, c):\n    return a + b * c\n',
        ['先乘后加。', '不要加括号。', 'return a + b * c'],
        {}, CONCEPTS['div'])


# --------------------------------------------------------------------------
# K04 strings
# --------------------------------------------------------------------------
def string_index(rng, scaffold):
    word = rng.choice(['Python', 'range', 'loop', 'value'])
    i = rng.randrange(len(word))
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'字符串 "{word}" 中下标 {i} 的字符位置是第几个（从 0 开始）？答案是 {i}，'
                      f'请写出 "{word}"[{i}] 的字符在字母表中的序号（a=1, b=2, ...）。',
                      ord(word[i].lower()) - 96,
                      {str(i): 'index_as_char', str(ord(word[i].lower()) - 95): 'off_by_one'}, CONCEPTS['str'])
    return _code(
        'char_at',
        '编写函数 char_at(text, index)，返回字符串 text 在下标 index 处的字符。',
        'def char_at(text, index):\n    # 在这里写你的代码\n    pass\n',
        [_t('char_at("Python", 0)', 'P')],
        [_t(f'char_at("{word}", {i})', word[i]), _t('char_at("range", -1)', 'e'),
         _t('char_at("loop", 1)', 'o')],
        'def char_at(text, index):\n    return text[index]\n',
        ['下标从 0 开始。', '负数下标从末尾数。', 'return text[index]'],
        {}, CONCEPTS['str'])


def slice_end(rng, scaffold):
    word = rng.choice(['Python', 'range', 'value', 'loop'])
    start = rng.randint(0, 2)
    end = rng.randint(start + 1, len(word) - 1)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'len("{word}"[{start}:{end}]) 的结果是？', end - start,
                      {str(end - start + 1): 'includes_end', str(end): 'ignores_start'}, CONCEPTS['slice'])
    return _code(
        'slice_text',
        '编写函数 slice_text(text, start, end)，返回 text[start:end]。',
        'def slice_text(text, start, end):\n    # 在这里写你的代码\n    pass\n',
        [_t('slice_text("Python", 1, 3)', 'yt')],
        [_t(f'slice_text("{word}", {start}, {end})', word[start:end]), _t('slice_text("abcd", 0, 2)', 'ab'),
         _t('slice_text("abcd", 2, 4)', 'cd')],
        'def slice_text(text, start, end):\n    return text[start:end]\n',
        ['切片不包含 end。', '直接返回 text[start:end]。', 'return text[start:end]'],
        {}, CONCEPTS['slice'])


def concat(rng, scaffold):
    a, b = rng.choice(['Py', 'lo', 'ra', 'va']), rng.choice(['thon', 'op', 'nge', 'lue'])
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'len("{a}" + "{b}") 的结果是？', len(a + b),
                      {str(len(a) + len(b)): 'sum_lengths'}, CONCEPTS['slice'])
    return _code(
        'join',
        '编写函数 join(a, b)，返回字符串 a 和 b 拼接后的结果。',
        'def join(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('join("Py", "thon")', 'Python')],
        [_t(f'join("{a}", "{b}")', a + b), _t('join("a", "")', 'a'), _t('join("", "b")', 'b')],
        'def join(a, b):\n    return a + b\n',
        ['用 + 拼接。', '返回结果。', 'return a + b'],
        {}, CONCEPTS['slice'])


# --------------------------------------------------------------------------
# K05 booleans
# --------------------------------------------------------------------------
def bool_and(rng, scaffold):
    a = rng.randint(1, 9)
    b = a + rng.randint(1, 5)
    c = b + rng.randint(1, 5)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'{a} < {b} and {b} < {c} 的结果是？True 写 1，False 写 0。', 1,
                      {'0': 'and_wrong'}, CONCEPTS['bool'])
    return _code(
        'both',
        '编写函数 both(a, b, c)，当 a < b 且 b < c 时返回 True，否则返回 False。',
        'def both(a, b, c):\n    # 在这里写你的代码\n    pass\n',
        [_t('both(1, 2, 3)', True)],
        [_t(f'both({a}, {b}, {c})', True), _t('both(3, 2, 1)', False), _t('both(1, 3, 2)', False)],
        'def both(a, b, c):\n    return a < b and b < c\n',
        ['用 and 连接两个比较。', '返回布尔值。', 'return a < b and b < c'],
        {}, CONCEPTS['bool'])


def comparison_op(rng, scaffold):
    a, b = rng.randint(1, 9), rng.randint(1, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'{a} == {b} 的结果是？True 写 1，False 写 0。', int(a == b),
                      {str(int(a != b)): 'not_equal'}, CONCEPTS['bool'])
    return _code(
        'equal',
        '编写函数 equal(a, b)，相等返回 True，否则返回 False。',
        'def equal(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('equal(3, 3)', True)],
        [_t(f'equal({a}, {b})', a == b), _t('equal(2, 5)', False), _t('equal(7, 7)', True)],
        'def equal(a, b):\n    return a == b\n',
        ['比较相等用 ==。', '不要用 =。', 'return a == b'],
        {}, CONCEPTS['bool'])


def negation(rng, scaffold):
    a, b = rng.randint(1, 9), rng.randint(1, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'not ({a} > {b}) 的结果是？True 写 1，False 写 0。', int(not (a > b)),
                      {str(int(a > b)): 'negation_missing'}, CONCEPTS['bool'])
    return _code(
        'negate',
        '编写函数 negate(a, b)，返回 not (a > b) 的结果。',
        'def negate(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('negate(2, 3)', True)],
        [_t(f'negate({a}, {b})', not (a > b)), _t('negate(5, 1)', False), _t('negate(4, 4)', True)],
        'def negate(a, b):\n    return not (a > b)\n',
        ['not 取反。', '保留括号。', 'return not (a > b)'],
        {}, CONCEPTS['bool'])


# --------------------------------------------------------------------------
# K06 lists
# --------------------------------------------------------------------------
def list_index(rng, scaffold):
    values = [rng.randint(1, 30) for _ in range(3)]
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'[{values[0]}, {values[1]}, {values[2]}][-1] 的结果是？', values[-1],
                      {str(values[0]): 'first_instead_of_last', str(values[1]): 'middle'}, CONCEPTS['list'])
    return _code(
        'last',
        '编写函数 last(items)，返回列表 items 的最后一个元素。',
        'def last(items):\n    # 在这里写你的代码\n    pass\n',
        [_t('last([4, 8, 12])', 12)],
        [_t(f'last({values})', values[-1]), _t('last([1])', 1), _t('last([5, 6])', 6)],
        'def last(items):\n    return items[-1]\n',
        ['用负下标 -1。', '不要取第一个。', 'return items[-1]'],
        {}, CONCEPTS['list'])


def list_length(rng, scaffold):
    values = [rng.randint(1, 30) for _ in range(rng.randint(0, 4))]
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'len({values}) 的结果是？', len(values),
                      {str(len(values) + 1): 'off_by_one'}, CONCEPTS['list'])
    return _code(
        'count',
        '编写函数 count(items)，返回列表 items 的长度。',
        'def count(items):\n    # 在这里写你的代码\n    pass\n',
        [_t('count([1, 2])', 2)],
        [_t(f'count({values})', len(values)), _t('count([])', 0), _t('count([9])', 1)],
        'def count(items):\n    return len(items)\n',
        ['用 len()。', '空列表长度为 0。', 'return len(items)'],
        {}, CONCEPTS['list'])


def list_literal(rng, scaffold):
    a, b = rng.randint(1, 9), rng.randint(1, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'len([{a}, {b}]) 的结果是？', 2,
                      {'1': 'single_item'}, CONCEPTS['list'])
    return _code(
        'make_list',
        '编写函数 make_list(a, b)，返回包含 a 和 b 的列表（顺序为 a、b）。',
        'def make_list(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('make_list(1, 2)', [1, 2])],
        [_t(f'make_list({a}, {b})', [a, b]), _t('make_list(0, 9)', [0, 9]), _t('make_list(7, 7)', [7, 7])],
        'def make_list(a, b):\n    return [a, b]\n',
        ['用方括号创建列表。', '顺序是 a 在前。', 'return [a, b]'],
        {}, CONCEPTS['list'])


# --------------------------------------------------------------------------
# K07 if
# --------------------------------------------------------------------------
def if_syntax(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('Python 的 if 条件行以什么结尾？1=分号 2=冒号 3=逗号', 2,
                      {'1': 'semicolon', '3': 'comma'}, CONCEPTS['if'])
    return _code(
        'classify',
        '编写函数 classify(n)：n 大于 0 返回 "positive"，否则返回 "other"。',
        'def classify(n):\n    # 在这里写你的代码\n    pass\n',
        [_t('classify(3)', 'positive')],
        [_t('classify(0)', 'other'), _t('classify(-5)', 'other'), _t('classify(9)', 'positive')],
        'def classify(n):\n    if n > 0:\n        return "positive"\n    return "other"\n',
        ['if 条件行以冒号结尾。', '缩进表示 if 体。', 'if n > 0: return "positive"'],
        {}, CONCEPTS['if'])


def if_execution(rng, scaffold):
    a, b = rng.randint(1, 9), rng.randint(1, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'if {a} > {b}:\n    x = {a}\nelse:\n    x = {b}\nx 的值是？', max(a, b),
                      {str(min(a, b)): 'wrong_branch'}, CONCEPTS['if'])
    return _code(
        'larger',
        '编写函数 larger(a, b)，返回 a 和 b 中较大的一个。',
        'def larger(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('larger(2, 5)', 5)],
        [_t(f'larger({a}, {b})', max(a, b)), _t('larger(4, 4)', 4), _t('larger(9, 1)', 9)],
        'def larger(a, b):\n    return a if a > b else b\n',
        ['用 if/else 或条件表达式。', '相等时返回任一个。', 'return a if a > b else b'],
        {}, CONCEPTS['if'])


def indentation(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('Python 用什么表示 if 体的范围？1=圆括号 2=花括号 3=缩进', 3,
                      {'1': 'parens', '2': 'braces'}, CONCEPTS['if'])
    return _code(
        'is_positive',
        '编写函数 is_positive(n)，n 大于 0 返回 True，否则返回 False。',
        'def is_positive(n):\n    # 在这里写你的代码\n    pass\n',
        [_t('is_positive(1)', True)],
        [_t('is_positive(0)', False), _t('is_positive(-1)', False), _t('is_positive(5)', True)],
        'def is_positive(n):\n    if n > 0:\n        return True\n    return False\n',
        ['注意缩进。', 'if 条件行以冒号结尾。', 'if n > 0: return True'],
        {}, CONCEPTS['if'])


# --------------------------------------------------------------------------
# K08 elif / else
# --------------------------------------------------------------------------
def elif_syntax(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('哪个关键字可在 if 后继续检查其他条件？1=then 2=elif 3=switch', 2,
                      {'1': 'then', '3': 'switch'}, CONCEPTS['elif'])
    return _code(
        'grade',
        '编写函数 grade(n)：n >= 90 返回 "A"，n >= 60 返回 "B"，否则返回 "C"。',
        'def grade(n):\n    # 在这里写你的代码\n    pass\n',
        [_t('grade(95)', 'A')],
        [_t('grade(90)', 'A'), _t('grade(75)', 'B'), _t('grade(59)', 'C'), _t('grade(60)', 'B')],
        'def grade(n):\n    if n >= 90:\n        return "A"\n    elif n >= 60:\n        return "B"\n    else:\n        return "C"\n',
        ['从高到低判断。', '用 elif 连接条件。', 'if/elif/else 各返回一个字符串'],
        {}, CONCEPTS['elif'])


def branch_order(rng, scaffold):
    a, b = rng.randint(1, 5), rng.randint(1, 5)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'if {a} > 0:\n    x = 1\nelif {b} > 0:\n    x = 2\nelse:\n    x = 3\nx 的值是？', 1,
                      {'2': 'takes_elif', '3': 'takes_else'}, CONCEPTS['elif'])
    return _code(
        'first_positive',
        '编写函数 first_positive(a, b)：a 大于 0 返回 a；否则 b 大于 0 返回 b；否则返回 0。',
        'def first_positive(a, b):\n    # 在这里写你的代码\n    pass\n',
        [_t('first_positive(3, 4)', 3)],
        [_t('first_positive(0, 4)', 4), _t('first_positive(-1, -2)', 0), _t('first_positive(7, 0)', 7)],
        'def first_positive(a, b):\n    if a > 0:\n        return a\n    if b > 0:\n        return b\n    return 0\n',
        ['先检查 a。', '只有第一个为真的分支执行。', '依次 if 返回'],
        {}, CONCEPTS['elif'])


def else_case(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('所有 if/elif 条件均为假时，哪个分支会执行？1=首个 elif 2=if 3=存在的 else', 3,
                      {'1': 'first_elif', '2': 'if_body'}, CONCEPTS['elif'])
    return _code(
        'label',
        '编写函数 label(n)：n > 0 返回 "pos"，n < 0 返回 "neg"，否则返回 "zero"。',
        'def label(n):\n    # 在这里写你的代码\n    pass\n',
        [_t('label(2)', 'pos')],
        [_t('label(0)', 'zero'), _t('label(-3)', 'neg'), _t('label(8)', 'pos')],
        'def label(n):\n    if n > 0:\n        return "pos"\n    elif n < 0:\n        return "neg"\n    else:\n        return "zero"\n',
        ['三种情况都要覆盖。', '0 走 else。', 'if/elif/else'],
        {}, CONCEPTS['elif'])


# --------------------------------------------------------------------------
# K09 for loops
# --------------------------------------------------------------------------
def for_values(rng, scaffold):
    values = [rng.randint(1, 9) for _ in range(3)]
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'for x in {values}: print(x)\n按顺序写出打印的值。', values,
                      {'[0, 1, 2]': 'for_iterates_indices'}, CONCEPTS['loop'])
    return _code(
        'loop_values',
        '编写函数 loop_values(items)，用 for 循环收集 items 的每个元素并返回列表（保留重复值）。',
        'def loop_values(items):\n    # 在这里写你的代码\n    pass\n',
        [_t('loop_values([7, 4, 7])', [7, 4, 7])],
        [_t(f'loop_values({values})', values), _t('loop_values([1, 1, 1])', [1, 1, 1]),
         _t('loop_values([])', [])],
        'def loop_values(items):\n    out = []\n    for x in items:\n        out.append(x)\n    return out\n',
        ['for x in items 中 x 是元素。', '用 out.append(x) 收集。', '返回 out'],
        {'[0, 1, 2]': 'for_iterates_indices'}, CONCEPTS['loop'])


def for_duplicates(rng, scaffold):
    a, b = rng.randint(1, 9), rng.randint(1, 9)
    values = [a, b, a]
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'for x in {values}: print(x)\n按顺序写出打印的值。', values,
                      {str([a, b]): 'for_drops_repeated_value', '[0, 1, 2]': 'for_iterates_indices'},
                      CONCEPTS['loop'])
    return _code(
        'keep_duplicates',
        '编写函数 keep_duplicates(items)，用 for 循环返回 items 的副本，重复元素必须保留。',
        'def keep_duplicates(items):\n    # 在这里写你的代码\n    pass\n',
        [_t('keep_duplicates([5, 2, 5])', [5, 2, 5])],
        [_t(f'keep_duplicates({values})', values), _t('keep_duplicates([3, 3])', [3, 3])],
        'def keep_duplicates(items):\n    out = []\n    for x in items:\n        out.append(x)\n    return out\n',
        ['每轮都 append。', '不要跳过重复值。', 'out.append(x)'],
        {str([a, b]): 'for_drops_repeated_value'}, CONCEPTS['loop'])


def for_nth(rng, scaffold):
    values = [rng.randint(1, 9) for _ in range(3)]
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'for x in {values}: print(x)\n第 3 次 print 的值是？', values[2],
                      {str(values[0]): 'for_repeats_first_value'}, CONCEPTS['loop'])
    return _code(
        'nth_value',
        '编写函数 nth_value(items, n)，用 for 循环找出第 n 次循环时变量的值（n 从 1 开始）。',
        'def nth_value(items, n):\n    # 在这里写你的代码\n    pass\n',
        [_t('nth_value([4, 8, 6], 3)', 6)],
        [_t(f'nth_value({values}, 3)', values[2]), _t('nth_value([1, 2], 1)', 1),
         _t('nth_value([9, 8, 7], 2)', 8)],
        'def nth_value(items, n):\n    for i, x in enumerate(items, 1):\n        if i == n:\n            return x\n',
        ['计数从 1 开始。', '循环到第 n 次时返回 x。', 'enumerate(items, 1)'],
        {str(values[0]): 'for_repeats_first_value'}, CONCEPTS['loop'])


def for_empty(rng, scaffold):
    if scaffold in SHORT_SCAFFOLDS:
        return _short('for x in []: print(x)\n循环体执行几次？', 0,
                      {'1': 'for_empty_runs_once'}, CONCEPTS['loop'])
    return _code(
        'count_iterations',
        '编写函数 count_iterations(items)，用 for 循环统计循环体执行的次数并返回。',
        'def count_iterations(items):\n    # 在这里写你的代码\n    pass\n',
        [_t('count_iterations([])', 0)],
        [_t('count_iterations([1])', 1), _t('count_iterations([1, 2, 3])', 3),
         _t('count_iterations([])', 0)],
        'def count_iterations(items):\n    n = 0\n    for _ in items:\n        n += 1\n    return n\n',
        ['空序列不进入循环体。', '用计数器。', 'return n'],
        {'1': 'for_empty_runs_once'}, CONCEPTS['loop'])


# --------------------------------------------------------------------------
# K10 range
# --------------------------------------------------------------------------
def range_stop_pos(rng, scaffold):
    start = rng.randint(0, 9)
    stop = start + rng.randint(2, 10)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'list(range({start}, {stop})) 的结果是？', list(range(start, stop)),
                      {str(list(range(start, stop + 1))): 'range_stop_included',
                       str(list(range(0, stop))): 'range_start_ignored'}, CONCEPTS['range'])
    h_start, h_stop = rng.randint(0, 5), rng.randint(6, 15)
    return _code(
        'range_list',
        '编写函数 range_list(start, stop)，返回 list(range(start, stop))。',
        'def range_list(start, stop):\n    # 在这里写你的代码\n    pass\n',
        [_t(f'range_list({start}, {stop})', list(range(start, stop)))],
        [_t(f'range_list({h_start}, {h_stop})', list(range(h_start, h_stop))),
         _t('range_list(3, 3)', []), _t('range_list(2, 6)', [2, 3, 4, 5])],
        'def range_list(start, stop):\n    return list(range(start, stop))\n',
        ['range 不包含 stop。', '从 start 开始。', 'return list(range(start, stop))'],
        {str(list(range(start, stop + 1))): 'range_stop_included',
         str(list(range(0, stop))): 'range_start_ignored'}, CONCEPTS['range'])


def range_stop_neg(rng, scaffold):
    start = rng.randint(6, 12)
    stop = start - rng.randint(3, 6)
    step = rng.choice([1, 2])
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'list(range({start}, {stop}, -{step})) 的结果是？',
                      list(range(start, stop, -step)),
                      {str(list(range(start, stop - 1, -step))): 'range_stop_included',
                       str(list(range(start, stop, -step))[::-1]): 'range_order_reversed'}, CONCEPTS['range'])
    h_start, h_stop = rng.randint(8, 14), rng.randint(0, 3)
    return _code(
        'range_list',
        '编写函数 range_list(start, stop, step)，返回 list(range(start, stop, step))。',
        'def range_list(start, stop, step=1):\n    # 在这里写你的代码\n    pass\n',
        [_t(f'range_list({start}, {stop}, -{step})', list(range(start, stop, -step)))],
        [_t(f'range_list({h_start}, {h_stop}, -3)', list(range(h_start, h_stop, -3))),
         _t('range_list(9, 0, -3)', [9, 6, 3]), _t('range_list(8, 2, -2)', [8, 6, 4])],
        'def range_list(start, stop, step=1):\n    return list(range(start, stop, step))\n',
        ['负步长从 start 向 stop 递减。', 'stop 仍不包含。', 'return list(range(start, stop, step))'],
        {str(list(range(start, stop - 1, -step))): 'range_stop_included',
         str(list(range(start, stop, -step))[::-1]): 'range_order_reversed'}, CONCEPTS['range'])


def range_empty(rng, scaffold):
    n = rng.randint(2, 9)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'list(range({n}, {n})) 的结果是？空列表写 []。', [],
                      {f'[{n}]': 'range_equal_endpoints_one_value'}, CONCEPTS['range'])
    h = rng.randint(10, 20)
    return _code(
        'range_list',
        '编写函数 range_list(start, stop)，返回 list(range(start, stop))；起止相等时返回空列表。',
        'def range_list(start, stop):\n    # 在这里写你的代码\n    pass\n',
        [_t(f'range_list({n}, {n})', [])],
        [_t(f'range_list({h}, {h})', []), _t('range_list(1, 4)', [1, 2, 3]),
         _t('range_list(5, 5)', [])],
        'def range_list(start, stop):\n    return list(range(start, stop))\n',
        ['起止相等时 range 为空。', '返回空列表 []。', 'return list(range(start, stop))'],
        {f'[{n}]': 'range_equal_endpoints_one_value'}, CONCEPTS['range'])


def range_config(rng, scaffold):
    start, stop = rng.randint(1, 5), rng.randint(6, 12)
    if scaffold in SHORT_SCAFFOLDS:
        return _short(f'start = {start}，stop = {stop}，list(range(start, stop)) 的结果是？',
                      list(range(start, stop)),
                      {str(list(range(start, stop + 1))): 'range_stop_included',
                       str(list(range(0, stop))): 'range_start_ignored'}, CONCEPTS['range'])
    return _code(
        'generated_ids',
        '标签生成器用 range(start, stop) 生成编号。编写函数 generated_ids(start, stop, step=1)，'
        '返回实际生成的所有编号列表。',
        'def generated_ids(start, stop, step=1):\n    # 在这里写你的代码\n    pass\n',
        [_t(f'generated_ids({start}, {stop})', list(range(start, stop)))],
        [_t('generated_ids(4, 8)', [4, 5, 6, 7]), _t('generated_ids(9, 0, -3)', [9, 6, 3]),
         _t('generated_ids(6, 6)', []), _t(f'generated_ids({start}, {stop}, 2)', list(range(start, stop, 2)))],
        'def generated_ids(start, stop, step=1):\n    return list(range(start, stop, step))\n',
        ['把配置里的 start、stop、step 直接传给 range。', 'stop 不包含。', 'return list(range(start, stop, step))'],
        {str(list(range(start, stop + 1))): 'range_stop_included',
         str(list(range(0, stop))): 'range_start_ignored'}, CONCEPTS['range'])


TEMPLATES = {
    'print_output': print_output, 'input_type': input_type, 'input_convert': input_convert,
    'value_type': value_type, 'assignment_rebind': assignment_rebind, 'identifiers': identifiers,
    'floor_div': floor_div, 'remainder': remainder, 'operator_order': operator_order,
    'string_index': string_index, 'slice_end': slice_end, 'concat': concat,
    'bool_and': bool_and, 'comparison_op': comparison_op, 'negation': negation,
    'list_index': list_index, 'list_length': list_length, 'list_literal': list_literal,
    'if_syntax': if_syntax, 'if_execution': if_execution, 'indentation': indentation,
    'elif_syntax': elif_syntax, 'branch_order': branch_order, 'else_case': else_case,
    'for_values': for_values, 'for_duplicates': for_duplicates, 'for_nth': for_nth, 'for_empty': for_empty,
    'range_stop_pos': range_stop_pos, 'range_stop_neg': range_stop_neg,
    'range_empty': range_empty, 'range_config': range_config,
}


def fingerprint(template_id, seed):
    return hashlib.sha256(f'{template_id}:{seed}'.encode()).hexdigest()[:32]


L2_STARTERS = {
    'range_stop_pos': 'def range_list(start, stop):\n    return list(range(start, ____))\n',
    'range_stop_neg': 'def range_list(start, stop, step=1):\n    return list(range(start, ____, step))\n',
    'range_empty': 'def range_list(start, stop):\n    return list(range(start, ____))\n',
    'range_config': 'def generated_ids(start, stop, step=1):\n    return list(range(start, ____, step))\n',
    'for_values': 'def loop_values(items):\n    out = []\n    for x in items:\n        out.append(____)\n    return out\n',
    'for_duplicates': 'def keep_duplicates(items):\n    out = []\n    for x in items:\n        out.append(____)\n    return out\n',
    'for_nth': 'def nth_value(items, n):\n    for i, x in enumerate(items, 1):\n        if i == n:\n            return ____\n',
    'for_empty': 'def count_iterations(items):\n    n = 0\n    for _ in items:\n        n += ____\n    return n\n',
}


def generate(template_id, seed, *, scaffold='L3', difficulty=None, skill_id=None):
    """Deterministic item for one (template, seed, scaffold)."""
    if template_id not in TEMPLATES:
        raise KeyError(template_id)
    if scaffold not in SHORT_SCAFFOLDS + CODE_SCAFFOLDS:
        raise ValueError(f'unknown scaffold: {scaffold}')
    rng = random.Random(seed)
    body = TEMPLATES[template_id](rng, scaffold)
    if scaffold == 'L2' and body['kind'] != 'predict_output' and template_id in L2_STARTERS:
        body = {**body, 'starter': L2_STARTERS[template_id]}
    item = {
        'template_id': template_id, 'seed': seed, 'fingerprint': fingerprint(template_id, seed),
        'version': VERSION, 'rubric_version': RUBRIC_VERSION, 'scaffold': scaffold,
        'skill_id': skill_id, 'difficulty': difficulty or 2.0,
        **body,
    }
    item['id'] = f'{template_id}-{seed & 0xffffff:06x}'
    return deepcopy(item)


def next_unseen(template_id, seed_source, issued, *, scaffold='L3', difficulty=None, skill_id=None):
    """Return an item whose fingerprint is not in `issued`."""
    for offset in range(1000):
        seed = (seed_source + offset) & 0xFFFFFFFF
        item = generate(template_id, seed, scaffold=scaffold, difficulty=difficulty, skill_id=skill_id)
        if item['fingerprint'] not in issued:
            return item
    raise RuntimeError('no unseen variant')


def public_item(item):
    """Strip hidden tests, solution and misconception keys before sending to the client."""
    if item['kind'] == 'predict_output':
        return {'id': item['id'], 'version': item['version'], 'rubric_version': item['rubric_version'],
                'text': item['prompt'], 'answer_kind': item['answer_kind'], 'template_id': item['template_id']}
    return {
        'id': item['id'], 'version': item['version'], 'rubric_version': item['rubric_version'],
        'text': item['prompt'], 'kind': item['kind'], 'starter': item['starter'],
        'visible_tests': [dict(t) for t in item['visible_tests']], 'hints': list(item['hints']),
        'answer_kind': 'code', 'template_id': item['template_id'], 'function': item['function'],
    }


def grade_short(item, response):
    """Reuse pilot_questions.grade for generated short items."""
    from pilot_questions import grade, normalize
    kind = item['answer_kind']
    mistakes = []
    for key, tag in item['misconceptions'].items():
        if kind == 'integer':
            try:
                value = int(key)
            except ValueError:
                continue
        else:
            value = normalize(key, kind, item['rubric_version'])
            if value is None:
                continue
        mistakes.append({'response': value, 'tag': tag})
    question = {
        'id': item['id'], 'version': item['version'], 'rubric_version': item['rubric_version'],
        'text': item['prompt'], 'answer_kind': kind, 'answer': item['answer'],
        'concept': item['concept'], 'mistakes': mistakes,
    }
    return grade(question, response)
