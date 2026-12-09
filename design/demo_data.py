"""Curriculum and reproducible sample records for the local design demonstration."""

import json
from datetime import timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHANGHAI = timezone(timedelta(hours=8))
TOPICS = {
    row['id']: row
    for row in json.loads((HERE / 'curriculum.json').read_text(encoding='utf-8'))
}
RESOURCES = {
    row['resource_id']: row['knowledge_id']
    for row in json.loads((HERE / 'resources.json').read_text(encoding='utf-8'))
}

# Each tuple is prompt, options, zero-based correct option. The API keeps the
# answer key server-side and copies these records when it issues a quiz.
QUESTIONS = {
    'K01': [
        ('print("Hello") 会做什么？', ['读取用户名', '输出 Hello', '返回数字 1'], 1),
        ('使用 input() 输入 42，直接得到什么类型？', ['str', 'int', 'bool'], 0),
        ('哪个表达式可读取输入并转换为整数？', ['int(print())', 'str(input())', 'int(input())'], 2),
    ],
    'K02': [
        ('执行 x = "5" 后，x 的类型是？', ['int', 'float', 'str'], 2),
        ('如果 a = 3，随后 b = a，a 又被赋值为 8，b 是？', ['3', '8', 'None'], 0),
        ('哪个变量名可以在 Python 中直接使用？', ['class', 'total_count', '2count'], 1),
    ],
    'K03': [
        ('17 // 5 的结果是？', ['3', '2', '3.4'], 0),
        ('17 % 5 的结果是？', ['3', '5', '2'], 2),
        ('2 + 3 * 4 的结果是？', ['20', '14', '24'], 1),
    ],
    'K04': [
        ('"Python"[0] 是什么？', ['y', 'P', 'n'], 1),
        ('"Python"[1:3] 是什么？', ['yt', 'Pyt', 'yth'], 0),
        ('"Py" + "thon" 的结果是？', ['Py thon', 'thonPy', 'Python'], 2),
    ],
    'K05': [
        ('3 < 5 and 5 < 7 的结果是？', ['False', 'True', '5'], 1),
        ('哪个运算符比较两个值是否相等？', ['=', '!=', '=='], 2),
        ('表达式 not (2 > 3) 的结果是？', ['True', 'False', 'None'], 0),
    ],
    'K06': [
        ('[4, 8, 12][-1] 的结果是？', ['12', '8', '4'], 0),
        ('len([]) 的结果是？', ['None', '1', '0'], 2),
        ('哪个表达式构造包含两个整数的列表？', ['(1, 2)', '[1, 2]', '{1, 2}'], 1),
    ],
    'K07': [
        ('Python 的 if 条件行以什么结尾？', ['分号', '冒号', '逗号'], 1),
        ('如果条件为假，只有 if 而没有 else，会怎样？', ['跳过 if 体', '执行 if 体', '抛出异常'], 0),
        ('Python 用什么表示 if 体的范围？', ['圆括号', '花括号', '缩进'], 2),
    ],
    'K08': [
        ('哪个关键字可在 if 后继续检查其他条件？', ['then', 'elif', 'switch'], 1),
        ('同一 if/elif 链有两个条件为真，会执行哪一支？', ['首个为真的分支', '最后一个分支', '全部为真的分支'], 0),
        ('所有 if/elif 条件均为假时，哪个分支会执行？', ['首个 elif', 'if', '存在的 else'], 2),
    ],
    'K09': [
        ('for x in [2, 5] 每次给 x 赋什么？', ['对应的元素', '对应的下标', '对应元素的类型'], 0),
        ('循环执行 `for x in []` 时，循环体执行几次？', ['一次', '两次', '零次'], 2),
        ('使用 enumerate(values) 可同时获得什么？', ['长度和类型', '索引和元素', '首元素和末元素'], 1),
    ],
    'K10': [
        ('list(range(1, 4)) 的结果是？', ['[1, 2, 3, 4]', '[1, 2, 3]', '[0, 1, 2, 3]'], 1),
        ('list(range(5, 0, -2)) 的结果是？', ['[5, 3, 1]', '[5, 3, 1, 0]', '[0, 2, 4]'], 0),
        ('list(range(3, 3)) 的结果是？', ['[3]', '[0, 1, 2]', '[]'], 2),
    ],
}

QUESTION_BANK_VERSION = 'pilot-fixed-1'
QUESTION_CONCEPTS = {
    'K01': (('output', '输出与返回'), ('input-type', '输入值的类型'), ('input-conversion', '输入与类型转换')),
    'K02': (('value-type', '值与类型'), ('assignment', '赋值与重新绑定'), ('identifiers', '标识符规则')),
    'K03': (('floor-division', '整除'), ('remainder', '求余'), ('operator-order', '运算优先级')),
    'K04': (('string-index', '字符串索引'), ('slice-end', '切片边界'), ('concatenation', '字符串拼接')),
    'K05': (('boolean-and', '逻辑与'), ('comparison', '比较与赋值'), ('negation', '逻辑非')),
    'K06': (('list-index', '列表索引'), ('length', '列表长度'), ('list-literal', '列表字面量')),
    'K07': (('if-syntax', '条件语句语法'), ('if-execution', '条件分支执行'), ('indentation', '代码块缩进')),
    'K08': (('elif-syntax', '多条件语法'), ('branch-order', '分支匹配顺序'), ('else-case', '默认分支')),
    'K09': (('loop-values', '循环变量与元素'), ('empty-iteration', '空序列迭代'), ('enumerate', '索引与元素配对')),
    'K10': (('range-stop', '停止边界'), ('range-direction', '负步长与停止边界'), ('range-empty', '空范围')),
}

# Selected, distinguishable distractors express observable error patterns.
QUESTION_DISTRACTORS = {
    ('K09', 1): {1: ('index-as-value', '把列表下标当作循环变量的值')},
    ('K09', 2): {0: ('empty-runs-once', '认为空序列仍会执行一次')},
    ('K10', 1): {0: ('includes-stop', '把停止值算进结果'), 2: ('ignores-start', '忽略显式起点')},
    ('K10', 2): {1: ('includes-stop', '把停止值算进结果'), 2: ('ignores-direction', '把负步长当作正向遍历')},
    ('K10', 3): {0: ('includes-stop', '在起止相同的范围中计入一个值')},
}


def seed(now, *, phase3_poc=False):
    today = now.date()
    yesterday = (today - timedelta(days=1)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    goal = {
        'stage': '掌握循环与边界条件',
        'final': '用 Python 完成独立的小型数据处理任务',
        'due': (today + timedelta(days=21)).isoformat(),
        'scope': ['K09', 'K10'],
    }
    evidence = []
    for topic in ('K01', 'K02', 'K03', 'K05', 'K06', 'K07', 'K09'):
        for day in (two_days_ago, yesterday):
            evidence.append({
                'id': f'sample-{topic}-{day}', 'topic_id': topic, 'date': day,
                'submitted_at': day + 'T18:20:00+08:00', 'correct': 3, 'total': 3,
                'planned_review': topic in {'K01', 'K02', 'K05', 'K06', 'K07'} and day == yesterday,
                'mode': 'sample',
            })
    for day, correct in ((yesterday, 2), (today.isoformat(), 1)):
        evidence.append({
            'id': f'sample-K08-{day}', 'topic_id': 'K08', 'date': day,
            'submitted_at': day + 'T00:00:00+08:00', 'correct': correct, 'total': 3,
            'planned_review': False, 'mode': 'sample',
        })
    for day, correct in ((two_days_ago, 3), (yesterday, 3), (today.isoformat(), 0)):
        evidence.append({
            'id': f'sample-K04-{day}', 'topic_id': 'K04', 'date': day,
            'submitted_at': day + 'T00:00:00+08:00', 'correct': correct, 'total': 3,
            'planned_review': False, 'mode': 'sample',
        })

    def task(key, topic, day, start, end, kind, reason):
        return {
            'id': key, 'topic_id': topic, 'type': kind, 'date': day, 'start': start, 'end': end,
            'status': 'planned', 'locked': False, 'reason': reason, 'conditional': False,
            'depends_on_task_ids': [],
            'resource_id': TOPICS[topic]['resource_id'] if kind in {'study', 'review'} else None,
        }

    tasks = [
        task('sample-task-1', 'K10', today.isoformat(), '19:00', '19:25', 'study', '阶段目标涉及范围与边界。'),
        task('sample-task-2', 'K09', today.isoformat(), '19:25', '19:37', 'review', 'for 循环已到复习日。'),
        task('sample-task-3', 'K10', today.isoformat(), '19:37', '19:47', 'quiz', '检查今天学习的 range 边界。'),
        task('sample-task-4', 'K03', tomorrow, '19:00', '19:12', 'review', '巩固阶段目标需要的数值运算。'),
    ]
    end_time = '20:00'
    explanation = '按阶段目标排入 range 边界，并保留 for 循环与数值运算复习。'
    if phase3_poc:
        tasks.remove(tasks[1])
        tasks[1]['start'], tasks[1]['end'] = '19:25', '19:35'
        tasks[2:2] = [
            task('poc-k09-study', 'K09', today.isoformat(), '19:35', '20:00', 'study', '追踪 for 循环遍历给定序列。'),
            task('poc-k09-quiz', 'K09', today.isoformat(), '20:00', '20:10', 'quiz', '完成学习后核对循环变量取值。'),
        ]
        end_time = '20:10'
        explanation = '单人 PoC 先完成 K10 学习和测验，再练习 K09。'
    return {
        'account': {'name': 'SkillPath 学习者', 'ai_consent': False, 'status': 'active', 'deletion_due_at': None},
        'goal': goal, 'profile_version': 1, 'revision': 1,
        'availability': {'weekly': {str(n): [['19:00', end_time]] for n in range(1, 8)}, 'exceptions': {}},
        'evidence': evidence, 'quizzes': {}, 'drafts': {}, 'exports': {},
        'tasks': tasks, 'history': [{
            'version': 1, 'base_version': 0, 'published_at': now.isoformat(),
            'explanation': explanation, 'tasks': tasks, 'backlog': [],
        }],
        'logs': [
            {'id': 'sample-log-1', 'date': yesterday, 'text': '复习 for 循环时，经常写错 range 的结束值。',
             'minutes': 25, 'topic_ids': ['K10'], 'confirmed_topic_ids': ['K10']},
            {'id': 'sample-log-2', 'date': two_days_ago, 'text': '梳理了整除与取余，并手动验证了几个表达式。',
             'minutes': 20, 'topic_ids': ['K03'], 'confirmed_topic_ids': []},
        ],
    }
