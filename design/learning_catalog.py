"""Reviewed, fixed-choice probes with stable release, family and variant IDs."""

VERSION = '1.0.0'

FAMILIES = {
    'diagnostic': ('初始诊断', '直接判断核心规则'),
    'confirmation': ('独立确认', '用另一种读法验证同一能力'),
    'disambiguation': ('对照辨析', '改变条件以区分相近规则或干扰项'),
    'retention': ('延时复测', '用相近但未见过的题验证延时表现'),
    'transfer': ('应用迁移', '在用途和表示有变化的情境中应用规则'),
}

RANGE_PATTERNS = {
    'stop_included': '把范围终点当作可取值',
    'start_ignored': '忽略显式的起点',
    'step_ignored': '按 1 递增而忽略步长',
}


def item(variant, prompt, options, answer, explanation, hint, patterns=None):
    options = [
        {'id': label, 'text': text, **({'pattern_id': patterns[label]} if patterns and label in patterns else {})}
        for label, text in zip('abc', options, strict=True)
    ]
    return {
        'variant': variant, 'prompt': prompt, 'options': options, 'answer': answer,
        'explanation': explanation, 'hints': [{'id': 'rule-cue', 'text': hint}],
    }


FOR_ITEMS = {
    'diagnostic': [
        item('FI-D1', 'for value in [4, 9]: print(value) 依次输出什么？',
             ['0、1', '4、9', '9、4'], 'b', '直接遍历列表时，循环变量依次绑定 4 和 9。', '观察 in 后给出的对象。'),
        item('FI-D2', 'for value in [7, 2]: print(value) 依次输出什么？',
             ['7、2', '2、7', '0、1'], 'a', '循环变量接收元素本身，保持原列表顺序。', '直接遍历不会生成下标。'),
    ],
    'confirmation': [
        item('FI-C1', '循环 for word in ["hi", "go"] 的第一次迭代中，word 等于什么？',
             ['0', '列表整体', '"hi"'], 'c', '第一次迭代绑定列表首个元素 "hi"。', '问的是单次迭代中变量的值。'),
        item('FI-C2', '循环 for word in ["R", "S", "T"] 的第二次迭代中，word 等于什么？',
             ['"S"', '1', '整个列表'], 'a', '第二次迭代绑定第二个元素 "S"。', '把原列表按迭代顺序读一遍。'),
    ],
    'disambiguation': [
        item('FI-X1', 'for value in [6, 6, 3]：循环变量依次是什么？',
             ['6、3', '0、1、2', '6、6、3'], 'c', '列表迭代保留重复元素及原顺序。', '直接遍历列表会访问每一个位置。'),
        item('FI-X2', 'for value in ["b", "a", "b"]：循环变量依次是什么？',
             ['"b"、"a"、"b"', '"a"、"b"', '0、1、2'], 'a', '列表迭代既不排序，也不去重。', '列表两次出现的相同值仍处于两个位置。'),
    ],
    'retention': [
        item('FI-R1', 'for number in [5, 12]：第二次迭代时 number 是多少？',
             ['1', '5', '12'], 'c', '第二次循环赋值的是列表的第二个元素 12。', '区分元素值与它的位置。'),
        item('FI-R2', 'for number in [8, 3, 6]：第三次迭代时 number 是多少？',
             ['2', '6', '8'], 'b', '第三次循环赋值的是第三个元素 6。', '从第一个元素起逐个数。'),
    ],
    'transfer': [
        item('FI-T1', '购物车 prices = [12, 18]。要用循环逐个把价格交给 charge(price)，哪条循环头合适？',
             ['for price in prices:', 'for price in range(len(prices)):', 'for price in [prices]:'],
             'a', 'prices 的元素就是要传入 charge 的价格。', 'charge 需要的是价格值。'),
        item('FI-T2', '录入 scores = [5, 8]。循环体把 score 加到合计值中，循环头应是什么？',
             ['for score in range(len(scores)):', 'for score in [scores]:', 'for score in scores:'],
             'c', '直接迭代 scores，每次得到一个分数。', '合计值要加的是分数。'),
    ],
}


RANGE_STOP = {
    'diagnostic': [
        item('RS-D1', 'list(range(2, 5)) 的结果是什么？',
             ['[2, 3, 4, 5]', '[2, 3, 4]', '[0, 1, 2, 3, 4]'], 'b', '从 2 开始，每次加 1，达到终点 5 之前停止。',
             '分别判断起点是否出现，以及什么时候停止。', {'a': 'stop_included', 'c': 'start_ignored'}),
        item('RS-D2', 'list(range(4, 7)) 的结果是什么？',
             ['[4, 5, 6]', '[0, 1, 2, 3, 4, 5, 6]', '[4, 5, 6, 7]'], 'a', '起点 4 在范围内，终点 7 在范围外。',
             '找出两个参数分别负责哪一侧边界。', {'b': 'start_ignored', 'c': 'stop_included'}),
    ],
    'confirmation': [
        item('RS-C1', 'for i in range(3, 6): print(i) 输出的最后一个数字是什么？',
             ['6', '5', '3'], 'b', '依次输出 3、4、5，循环不访问 6。', '找出从 3 起、到达 6 前的最后一个数。', {'a': 'stop_included'}),
        item('RS-C2', 'for i in range(6, 9): print(i) 输出的最后一个数字是什么？',
             ['6', '9', '8'], 'c', '最后一次循环输出 8。终点 9 不会被迭代。', '终点参数决定何处停止。', {'b': 'stop_included'}),
    ],
    'disambiguation': [
        item('RS-X1', '比较 list(range(2, 8, 3)) 和 list(range(2, 9, 3))。两个结果依次是什么？',
             ['[2, 5] 和 [2, 5, 8]', '[2, 5, 8] 和 [2, 5, 8]', '[2, 3, 4, 5, 6, 7] 和 [2, 3, 4, 5, 6, 7, 8]'], 'a',
             '步进时会到达 8，第一式把 8 作为终点排除，第二式在 9 前可取到 8。',
             '找出按步长生成的候选值，然后对两个终点分别判断。', {'b': 'stop_included', 'c': 'step_ignored'}),
        item('RS-X2', '比较 list(range(3, 9, 3)) 和 list(range(3, 10, 3))。两个结果依次是什么？',
             ['[3, 6, 9] 和 [3, 6, 9]', '[3, 4, 5, 6, 7, 8] 和 [3, 4, 5, 6, 7, 8, 9]', '[3, 6] 和 [3, 6, 9]'], 'c',
             '9 是按步长能生成的值。终点为 9 时排除它，终点为 10 时保留它。',
             '两式的步长完全相同，变化的是停止条件。', {'a': 'stop_included', 'b': 'step_ignored'}),
    ],
    'retention': [
        item('RS-R1', 'list(range(7, 10)) 的结果是什么？',
             ['[7, 8, 9, 10]', '[7, 8, 9]', '[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]'], 'b', '10 负责停止，最后取到的是 9。',
             '区分起点和停止边界。', {'a': 'stop_included', 'c': 'start_ignored'}),
        item('RS-R2', 'list(range(9, 12)) 的结果是什么？',
             ['[9, 10, 11]', '[9, 10, 11, 12]', '[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]'], 'a', '范围包含 9、10、11，在 12 处停止。',
             '先写起点，再判断最大可取值。', {'b': 'stop_included', 'c': 'start_ignored'}),
    ],
    'transfer': [
        item('RS-T1', '需要依次发送编号 2、4、6 的三张票。哪条语句生成所需编号？',
             ['range(2, 6, 2)', 'range(2, 8)', 'range(2, 8, 2)'], 'c', '步长为 2，要包含 6，停止边界须在它之后。',
             '验证最后一个需要发送的编号能否被取到。', {'a': 'stop_included', 'b': 'step_ignored'}),
        item('RS-T2', '倒序检查状态 8、6、4，且到 2 时停止。哪条语句合适？',
             ['range(8, 2, -2)', 'range(8, 4, -2)', 'range(8, 2, -1)'], 'a', '负步长也排除停止边界，生成 8、6、4。',
             '逐项验证步长方向与终点。', {'b': 'stop_included', 'c': 'step_ignored'}),
    ],
}


RANGE_INDEX = {
    'diagnostic': [
        item('RI-D1', 'items = ["p", "q", "r"]。range(len(items)) 生成哪些有效下标？',
             ['1、2、3', '0、1、2', '"p"、"q"、"r"'], 'b', '列表有 3 项，合法非负下标从 0 到 2。', '比较下标与元素本身。'),
        item('RI-D2', 'items = [10, 20]。range(len(items)) 生成哪些有效下标？',
             ['10、20', '1、2', '0、1'], 'c', '列表长度为 2，非负下标为 0 和 1。', '下标从零开始。'),
    ],
    'confirmation': [
        item('RI-C1', 'names = ["a", "b", "c"]。循环 for i in range(len(names)) 的最后一轮中，names[i] 是什么？',
             ['"c"', '2', '会触发 IndexError'], 'a', '最后一个下标 i=2，通过 names[2] 取到元素 "c"。', '区别 i 和 names[i]。'),
        item('RI-C2', 'names = ["M", "N"]。循环 for i in range(len(names)) 的最后一轮中，names[i] 是什么？',
             ['会触发 IndexError', '"N"', '1'], 'b', '最后一个下标为 1，该位置的元素为 "N"。', '先得到最后一个下标，再访问列表。'),
    ],
    'disambiguation': [
        item('RI-X1', 'scores 有 4 项。开发者写 for i in range(len(scores)+1): print(scores[i])。问题在哪里？',
             ['第一次访问下标 0 就出错', '最后一次访问下标 4 越界', '没有越界'], 'b', '非负合法下标为 0 到 3。长度 4 不是可用下标。', '把新增的最后一轮和列表长度比较。'),
        item('RI-X2', 'labels = ["x"]。循环使用 range(len(labels)+1)，访问 labels[i]。第一次越界的 i 是多少？',
             ['0', '2', '1'], 'c', '长度为 1 时，仅有下标 0；循环还访问了下标 1。', '区分元素个数和最大下标。'),
    ],
    'retention': [
        item('RI-R1', '如果 queue = ["甲", "乙", "丙", "丁"]，遍历 range(len(queue)) 的最后一个下标是什么？',
             ['3', '4', '"丁"'], 'a', '四项队列的最大非负下标为 3。', '从 0 计第一个位置。'),
        item('RI-R2', '如果 queue = ["西", "东", "南"]，遍历 range(len(queue)) 的最后一个下标是什么？',
             ['"南"', '2', '3'], 'b', '三项队列的最大非负下标为 2。', '把数量转换为最后一个下标。'),
    ],
    'transfer': [
        item('RI-T1', '需要把 readings 中每个元素在原位置加 1。哪段循环体与 for i in range(len(readings)) 搭配正确？',
             ['i += 1', 'readings[len(readings)] += 1', 'readings[i] += 1'], 'c', 'readings[i] 指向每轮下标对应的元素，可以原地更新。', '要改变的是列表元素。'),
        item('RI-T2', '同长度的 names 和 scores 需要按相同位置配对打印。哪段表达式能在 for i in range(len(names)) 的每轮取出一对？',
             ['print(names[i], scores[i])', 'print(names[i], i)', 'print(names[len(names)], scores[i])'], 'a', '用同一有效下标访问两个列表中的对应元素。', '配对要求两个值，而不是一个值和一个位置。'),
    ],
}


CATALOG = {
    'K09.for-items': {'topic_id': 'K09', 'title': '循环变量取元素', 'families': FOR_ITEMS, 'patterns': {}},
    'K10.range-stop': {'topic_id': 'K10', 'title': 'range 停止边界', 'families': RANGE_STOP, 'patterns': RANGE_PATTERNS},
    'K10.range-index': {'topic_id': 'K10', 'title': '用 range 驱动列表索引', 'families': RANGE_INDEX, 'patterns': {}},
}

for skill_id, skill in CATALOG.items():
    for family, questions in skill['families'].items():
        for question in questions:
            question['criterion'] = f'{skill_id}/{family}'
