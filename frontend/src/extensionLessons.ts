export type Extension = 'html-tables' | 'public-api'

interface Guide {
  question: string
  input: string
  answer: string
  code: string
}

// Each concept is introduced once, then demonstrated on the route's own rows.
export const sharedIdea: Record<string, string> = {
  'py.text': 'strip() 只清理首尾空白。传给 split() 的分隔符必须真的表示字段边界。',
  'py.lists': '下标从 0 开始，-1 取最后一项。先看列表是否为空，再取首尾。',
  'py.loop': '计数和合计都从 0 开始。每处理一条有效记录就增加一次计数，数值为 0 也要算一条。',
  'py.records': '用列表保留记录顺序，用键名确定每个值属于哪个字段。字典内部的键换序不会改变对应关系。',
  'py.csv': '为 DictWriter 指定列序，写一次表头。再用 DictReader 读取，逐行核对列名、行数和每一个值。',
}

const html: Record<string, Guide> = {
  'py.run': {
    question: '如何确认选中了「到访人数」这张表？',
    input: '本地网页有两张表。先把目标表题写进一个小程序，运行后核对终端里出现的文字。',
    answer: '把这行代码保存为 start.py，在所在文件夹运行 python start.py。输出应是「要找的表 到访人数」。改表题、保存再运行，确认用的是当前脚本。',
    code: 'print("要找的表", "到访人数")',
  },
  'py.values': {
    question: '为什么把两行人数相加会得到 85？',
    input: '表格里读出的「8」和「5」都是文字。先比较直接相加和转成整数后相加的结果。',
    answer: '两个字符串相加得到「85」。先去掉两端空白，再用 int 转成整数，才得到 13 人。遇到空单元格要查原因，不能当成零。',
    code: 'a, b = "8", "5"\nprint(a + b, int(a) + int(b))  # 85 13',
  },
  'py.text': {
    question: '「上海,浦东」应该拆成两个地点吗？',
    input: '原始单元格两边有空格，英文逗号属于地点名。要保留一整格。',
    answer: '先按网页的 td 标签区分单元格，只对格内文字去掉首尾空格。按逗号拆分会多出一列，导出时交给 CSV 工具处理引号。',
    code: 'cell = " 上海,浦东 "\nprint(cell.strip())  # 上海,浦东',
  },
  'py.html': {
    question: '网页里第一张表就是目标表吗？',
    input: '展开样本源码。页面开头有一张开放时间表，后面才是到访人数。找到它的表题、两列表头和首条数据。',
    answer: '按 caption 找「到访人数」，确认 table 的 id 是 visitors。tr 表示一行，th 写表头，td 写数据。两列是地点和人数，首条是上海,浦东与 8。只处理这份静态样本中没有合并单元格的表。',
    code: 'from pathlib import Path\npage = Path("venues.html").read_text(encoding="utf-8")\nprint(page.count("<table"), \'id="visitors"\' in page)  # 2 True',
  },
  'py.lists': {
    question: '去掉表头后，怎样检查第一行和最后一行？',
    input: '从目标表取出三条数据行，每条用一个小列表存地点与人数。',
    answer: '第一条的地点是上海,浦东，最后一条的人数是文本「0」。用 len 看数据行数，不把表头或跳过的异常行算进去。',
    code: 'rows = [["上海,浦东", "8"], ["杭州", "5"]]\nrows.append(["北京", "0"])\nif rows:\n    print(len(rows), rows[0][0], rows[-1][1])  # 3 上海,浦东 0',
  },
  'py.loop': {
    question: '北京有 0 人，也要保留这一行吗？',
    input: '三行人数依次为 8、5 和 0。分别数有效地点、加总人数。',
    answer: '第三行增加了地点数，没有增加总人数。最后是 3 个地点、13 人。换成空列表，两个结果都应是 0。',
    code: 'size = total = 0\nfor value in ["8", "5", "0"]:\n    size += 1\n    total += int(value)\nprint(size, total)  # 3 13',
  },
  'py.dict': {
    question: '怎样把表头和数据格配成一条记录？',
    input: '表头是地点、人数。首行有两个单元格，分别存「上海,浦东」和「8」。',
    answer: '先检查表头没有重名，行宽与表头相同。按顺序配对，再用「地点」取出完整的名字。strict=True 可以避免长短不同时悄悄丢失一格。',
    code: 'keys = ["地点", "人数"]\ncells = ["上海,浦东", "8"]\nrow = dict(zip(keys, cells, strict=True))\nprint(row["地点"])  # 上海,浦东',
  },
  'py.records': {
    question: '两行的键顺序不同，人数会串到另一个地点吗？',
    input: '第一条先写地点，第二条先写人数。把它们按网页原列序重新列出。',
    answer: '按键取值，两条记录分别是上海,浦东 8 和杭州 5。避免把字典的第一个值一律当作地点。',
    code: 'rows = [{"地点": "上海,浦东", "人数": "8"},\n        {"人数": "5", "地点": "杭州"}]\nfor row in rows:\n    print(row["地点"], row["人数"])',
  },
  'py.table': {
    question: '多出两行时，为什么结果还是 3 条？',
    input: '切换到「重复表头和缺列」，观察目标表的第 3 行和第 4 行。把表头算作第 1 行。',
    answer: '用 HTMLParser 只读取 visitors 表里的单元格。先剔除第 3 行重复表头，再标出第 4 行缺少人数。报告行号和原因，保留其余三行。下方完整程序也会拒绝合并单元格。',
    code: 'keys = ["地点", "人数"]\nfor n, cells in enumerate([keys, ["南京"], ["北京", "0"]], 3):\n    if cells == keys:\n        print(n, "重复表头")\n    elif len(cells) != len(keys):\n        print(n, "列数不符")\n    else:\n        print(dict(zip(keys, cells)))',
  },
  'py.csv': {
    question: '写回 CSV 后，怎样确认逗号没有把地点拆开？',
    input: '按地点、人数两列导出。首行地点含英文逗号，末行人数为 0。',
    answer: '写入器自动给「上海,浦东」加双引号。读回后仍是两列、3 行数据，共 13 人。首行人数为 8，末行北京为 0。下方可展开完整写入和回读程序。',
    code: 'import csv\nwith open("venues.csv", encoding="utf-8", newline="") as f:\n    data = csv.DictReader(f)\n    rows = list(data)\n    print(data.fieldnames, len(rows), rows[0]["地点"], rows[-1]["人数"])',
  },
}

const api: Record<string, Guide> = {
  'py.run': {
    question: '没接上接口，也能从哪里开始？',
    input: '先把要查的词打印出来。这里用合成的本地响应练习，不需要网址、密钥或外网。',
    answer: '将代码存为 start.py，在文件所在目录运行 python start.py。终端显示「查询词 上海 浦东」。改词后保存再运行。print 只显示文字，不会发送请求。',
    code: 'print("查询词", "上海 浦东")',
  },
  'py.values': {
    question: '编号 7 和数量 0 各表示什么？',
    input: '本例的 id 是编号，count 是数量。用一行程序确认数量转成整数后仍为 0。',
    answer: '整数 0 表示有记录但数量为零。保留编号 7，后面依靠它确认零值没有丢失。若不存在 count 键，要另外处理。',
    code: 'key, raw = 7, "0"\ncount = int(raw)\nprint(key, count, type(count).__name__)  # 7 0 int',
  },
  'py.text': {
    question: '查询词中间的空格能一起删掉吗？',
    input: '输入是「 上海 浦东 」。只清理两端空格，保留地名之间的分隔。',
    answer: '清理后是「上海 浦东」，长度为 5。split() 可以查看两个词，但发给编码函数的仍是完整字符串。',
    code: 'q = " 上海 浦东 ".strip()\nprint(q, len(q), q.split())  # 上海 浦东 5 [\'上海\', \'浦东\']',
  },
  'py.dict': {
    question: '查询参数和返回的字段分别存在哪里？',
    input: '查询词为「上海 浦东」。样本首条记录的编号为 7，数量为 0。',
    answer: '查询字典保存要查什么，响应记录保存返回了什么。用键判断字段是否存在，不能把数量为 0 误判为不存在。',
    code: 'params = {"q": "上海 浦东"}\nrow = {"id": 7, "count": 0}\nif "count" in row:\n    print(params["q"], row["count"])',
  },
  'py.query': {
    question: '把中文和空格装进查询串后，还能还原吗？',
    input: '只在本机对 q 参数做编码和解码。查找空格变成的加号。',
    answer: '用 urlencode 编码得到 q=%E4%B8%8A%E6%B5%B7+%E6%B5%A6%E4%B8%9C。parse_qs 的值是列表，第一项应等于原查询词「上海 浦东」。未发送请求。',
    code: 'from urllib.parse import urlencode, parse_qs\nparams = {"q": "上海 浦东"}\nquery = urlencode(params)\nprint(query)\nprint(parse_qs(query)["q"][0] == params["q"])  # True',
  },
  'py.branch': {
    question: '返回了文字就可以当数据处理吗？',
    input: '本例约定只接受状态 200 且有正文的响应。先看 404 和无响应会走哪条分支。',
    answer: '没有响应就没有状态码，先单独判断。404 可能有错误说明，仍不能当记录解析。200 也要先检查正文是否为空。',
    code: 'for status in [None, 404, 200]:\n    if status is None:\n        print("无响应")\n    elif status != 200:\n        print("状态错误", status)\n    else:\n        print("继续检查正文")',
  },
  'py.errors': {
    question: '读不到文件和读到了损坏的 JSON，有什么区别？',
    input: '在「损坏的 JSON」里看一个少了结尾的数组。与「无响应」或找不到本地文件分别比较。',
    answer: '找不到本地文件属于 OSError，损坏的 JSON 会触发 JSONDecodeError。无响应没有正文。分别保留原因，停止本次导出，不能伪装成零条结果。',
    code: 'import json\ntry:\n    json.loads(\'{"rows":[\')\nexcept json.JSONDecodeError as e:\n    print("JSON 格式错误，行", e.lineno)',
  },
  'py.http': {
    question: '200、404 和超时分别该怎样处理？',
    input: '切换下方的本地情境，比较有正文的 200、空正文、404 与无响应。',
    answer: '仅 200 且正文非空才尝试解析。没有响应时没有状态码。404 即使带错误正文也停止，空正文也先停止。200 加空列表才是成功但没有记录。',
    code: 'for status, body in [(200, \'{"rows":[]}\'), (404, "错误"), (None, ""), (200, "")]:\n    print(status, bool(status == 200 and body.strip()))',
  },
  'py.lists': {
    question: '三条响应记录中，首尾编号是多少？',
    input: '先把样本的 id 按原顺序列成列表。不要把编号当成下标。',
    answer: '前两项是 7 和 8，追加 9 后长度为 3。首项编号 7，末项编号 9。空列表不能取首尾。',
    code: 'ids = [7, 8]\nids.append(9)\nif ids:\n    print(len(ids), ids[0], ids[-1])  # 3 7 9',
  },
  'py.json': {
    question: '没有 rows 和 rows 为空，结果一样吗？',
    input: '切换「空列表」与「缺少 rows」。先看外层对象的键，再看 rows 是否为列表。',
    answer: 'json.loads 把对象转为字典、数组转为列表。空列表表示有结果容器但 0 条数据。缺少 rows 或类型不对说明结构有变，应停止并核对格式。',
    code: 'import json\nobj = json.loads(\'{"rows":[{"id":7,"count":0}]}\')\nif isinstance(obj, dict) and isinstance(obj.get("rows"), list):\n    print(len(obj["rows"]))  # 1',
  },
  'py.loop': {
    question: '两条完整记录中，数量合计为什么是 12？',
    input: '仅看字段完整的记录，编号 7 的数量是 0，编号 9 的数量是 12。',
    answer: '循环两次，记录数为 2，合计是 0 + 12 = 12。编号 8 没有 count，要单独列出。换成空列表时两项都归零。',
    code: 'size = total = 0\nfor count in [0, 12]:\n    size += 1\n    total += count\nprint(size, total)  # 2 12',
  },
  'py.records': {
    question: '记录的键换了顺序，还能找到对应数量吗？',
    input: '编号 7 先写 id，编号 9 先写 count。比较这两条完整的记录。',
    answer: '按键读取，编号 7 仍得到 0，编号 9 仍得到 12。用 values() 解包会受字典中字段顺序影响。',
    code: 'for row in [{"id": 7, "count": 0}, {"count": 12, "id": 9}]:\n    print(row["id"], row["count"])',
  },
  'py.fields': {
    question: '数量是 0 和缺少数量，该保留哪条？',
    input: '只提取 id 和 count。7 号有 0，8 号没有 count 键，9 号有 12。',
    answer: '先查键是否存在，再核对字段类型。保留 7 和 9，另外记录 8 号缺少 count。用 if row.get("count") 会错误跳过 7 号。',
    code: 'rows = [{"id": 7, "count": 0}, {"id": 8}, {"count": 12, "id": 9}]\nfor row in rows:\n    if "count" not in row:\n        print(row["id"], "缺少 count")\n    else:\n        print(row["id"], row["count"])',
  },
  'py.csv': {
    question: '输入 3 条，导出 2 行，能对上吗？',
    input: '导出 id、count 两列，检查 0 所在的行，再对照跳过的编号。',
    answer: '读回的两条是 7 对应 0、9 对应 12。加上缺少 count 的 8 号，2 + 1 = 3。空列表只写表头并报告 0 条。失败的响应不能当成空列表。',
    code: 'import csv\nwith open("response.csv", encoding="utf-8", newline="") as f:\n    rows = list(csv.DictReader(f))\n    print([(r["id"], r["count"]) for r in rows])',
  },
}

export function extensionGuide(template: string | null | undefined, topic: string) {
  const guides = template === 'public-api' ? api : template === 'html-tables' ? html : undefined
  return guides && Object.hasOwn(guides, topic) ? guides[topic] : undefined
}
