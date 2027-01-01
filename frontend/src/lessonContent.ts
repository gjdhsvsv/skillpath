import { extensionGuide } from './extensionLessons'

// First set in backend/app/exercises.py. The sample stays local and never
// becomes a learner's workbook, answer, progress mark or activity.
export const firstPack = {
  path: '/exercises/practice.zip',
  sheet: '销售明细',
  books: [
    { file: '甲店月报.xlsx', header: '金额', rows: [
      { day: '2026-11-01', store: '甲', amount: 120 },
      { day: '2026-11-02', store: '甲', amount: 80 },
    ] },
    { file: '乙店月报.xlsx', header: '金额（元）', rows: [
      { day: '2026-11-01', store: '乙', amount: 50 },
    ] },
  ],
}

export const rows = firstPack.books.flatMap(book => book.rows)
export const total = rows.reduce((sum, row) => sum + row.amount, 0)

// The generated pack is a two-entry ZIP with no comment. Reject truncated
// files, other exercise packs and a 200 response serving the SPA shell.
export function isFirstPack(file: ArrayBuffer) {
  return isExercisePack(file, firstPack.books.map(b => b.file))
}

export function isExercisePack(file: ArrayBuffer, names: readonly string[]) {
  const zip = new DataView(file)
  const end = zip.byteLength - 22
  if (end < 4 || zip.getUint32(0) !== 0x504b0304 || zip.getUint32(end) !== 0x504b0506 ||
    zip.getUint16(end + 10, true) !== names.length) return false
  let position = zip.getUint32(end + 16, true)
  const wanted = new Set(names)
  const decoder = new TextDecoder()
  for (let i = 0; i < names.length; i++) {
    if (position + 46 > end || zip.getUint32(position) !== 0x504b0102) return false
    const size = zip.getUint16(position + 28, true)
    if (position + 46 + size > end || !wanted.delete(decoder.decode(new Uint8Array(file, position + 46, size)))) return false
    position += 46 + size + zip.getUint16(position + 30, true) + zip.getUint16(position + 32, true)
  }
  return position === end && !wanted.size
}

export const readPython = `import pandas as pd

a = pd.read_excel("甲店月报.xlsx", sheet_name="销售明细")
b = pd.read_excel("乙店月报.xlsx", sheet_name="销售明细")

for table in [a, b]:
    print(table.columns.tolist(), len(table))`

export const renamePython = `# 先核对两张表中金额的含义和单位，再改名
b = b.rename(columns={"金额（元）": "金额"}, errors="raise")
for table in [a, b]:
    if not table.columns.is_unique or set(table) != {"日期", "门店", "金额"}:
        raise ValueError("请核对缺失、重复或未知的列名")

detail = pd.concat([a, b], ignore_index=True)
print(len(detail), detail["金额"].sum())  # 3 250`

export const basicPython = `price = int(input("单价："))
quantity = 3
print(price * quantity)`

export const splitPython = `text = "12, -3, 0, 8"
items = [s.strip() for s in text.split(",")]
print(len(items), items[0], items[-1])  # 4 12 8`

export const sumPython = `values = input("用英文逗号分隔金额：")
count = 0
total = 0
for part in values.split(","):
    amount = int(part.strip())
    if amount >= 0:
        count += 1
        total += amount
print(count, "笔", total, "元")`

export interface Example {
  question: string
  input: string
  answer: string
  code?: string
}

export const batchPython = `rows = [
    {"编号": 1, "金额": "12"},
    {"编号": 2, "金额": ""},
    {"编号": 3, "金额": "待核"},
    {"金额": "0", "编号": 4},
]

def summarize(records):
    count, total = 0, 0
    blank, invalid = [], []
    for row in records:
        value = row["金额"].strip()
        if not value:
            blank.append(row["编号"])
            continue
        try:
            amount = int(value)
        except ValueError:
            invalid.append(row["编号"])
            continue
        count += 1
        total += amount
    return count, total, blank, invalid

print(summarize(rows))  # (2, 12, [2], [3])
print(summarize([]))    # (0, 0, [], [])`

const contextualTitles: Record<string, string> = {
  'file-organize/py.files': '列出练习副本',
  'sales-analysis/py.files': '找到销售明细表',
  'sales-analysis/py.read': '读取销售明细',
  'sales-chart/py.files': '找到门店汇总表',
  'sales-chart/py.read': '读取门店汇总',
  'python-fast/py.dict': '用字典读取记录',
  'html-tables/py.dict': '把表头与字段配对',
  'public-api/py.dict': '用字典组织查询参数',
}

export function contextualTitle(templateId: string | null | undefined, topicId: string, original: string) {
  return contextualTitles[templateId + '/' + topicId] ?? original
}

const monthlySteps: Record<string, Example> = {
  'py.files': {
    question: '哪些工作簿应该读入？',
    input: '第一组练习里只有甲店月报.xlsx、乙店月报.xlsx。假如目录里还出现了 ~$甲店月报.xlsx，该选哪几份？',
    answer: '选甲店和乙店两份月报。只查看当前输入目录，跳过以 ~$ 开头的临时文件。汇总结果另存到目录外。',
  },
  'py.dict': {
    question: '给同一个字段的不同写法起个统一的名字',
    input: '在这组练习中，「金额（元）」和「销售额」都表示同一口径的人民币金额。怎样把这两种写法都对应到「金额」？',
    answer: '把原列名放在左边作键，把统一列名放在右边作值。按原名查找就能得到「金额」。换一批表时，先重新核对含义和单位。',
    code: 'names = {"金额（元）": "金额", "销售额": "金额"}\nprint(names["金额（元）"])  # 金额',
  },
  'py.select': {
    question: '换了列的顺序，怎么取出同样的三列？',
    input: '假设乙店把金额移到第一列。按日期、门店、金额的顺序选列，保留每笔明细。',
    answer: '按列名指定顺序。甲店仍有 2 行，乙店仍有 1 行。遇到缺列或重名，先核对表头。',
    code: 'columns = ["日期", "门店", "金额"]\na = a[columns]\nb = b[columns]',
  },
  'py.concat': {
    question: '把乙店的明细接在甲店下面',
    input: '两张表的列名已经一致。追加一行以后，会有几行明细？',
    answer: '2 行加 1 行，共 3 行。默认沿行方向拼接，ignore_index=True 让新行号从 0 连续排到 2。合计另算，别加进明细。',
    code: 'detail = pd.concat([a, b], ignore_index=True)',
  },
  'py.check': {
    question: '合计对了，怎么确认每一笔都归到正确的门店？',
    input: '把下表按门店分开，分别看看每家有几笔、各有多少钱。',
    answer: '甲店 2 笔共 200 元，乙店 1 笔共 50 元。合计 3 笔 250 元。再把门店、日期和金额逐行与来源表对照。',
    code: 'print(detail.groupby("门店")["金额"].agg(["size", "sum"]))',
  },
  'py.export': {
    question: '再运行一次，怎样避免把上次的结果也读进来？',
    input: '假设脚本只读 inputs 文件夹里的工作簿。把合并后的三行明细存在哪里比较合适？',
    answer: '在 inputs 外新建输出文件。写出时设置 index=False，重新打开应仍是日期、门店、金额 3 列，3 行共 250 元。',
  },
}

// The same chapter can appear under several goals. Only the exact preset
// and topic pair determines the practice context. Never infer it from a title.
const sharedSteps: Record<string, Example> = {
  'sales-analysis/py.mask': {
    question: '刚好 50 元的那笔，应该留下吗？',
    input: '用 3 笔小练习试一下。金额分别为 40、50、60 元，条件是「至少 50 元」。先在纸上圈出符合条件的金额即可。',
    answer: '50 和 60 都符合。「至少」包含边界值。换成「大于 50 元」才会只留下 60。',
  },
  'sales-analysis/py.conditions': {
    question: '两个条件都满足，和满足任意一个，结果差多少？',
    input: '用 3 笔小练习作对照。甲店 40 元、乙店 50 元、甲店 60 元。分别看每笔是否属于甲店、金额是否至少 50 元。',
    answer: '两个条件都满足的只有甲店 60 元。满足任意一个条件的有 3 笔。核对完这两次的行数就可以停下。',
  },
  'python-fast/py.dict': {
    question: '字段换了顺序，还能按编号取金额吗？',
    input: '有两条记录，第一条先写编号，第二条先写金额。试着按键读取两笔金额。',
    answer: '编号 1 对应 12，编号 4 对应 0。按键读取和字段排列顺序无关，0 也是有效金额。',
    code: 'rows = [{"编号": 1, "金额": "12"}, {"金额": "0", "编号": 4}]\nfor row in rows:\n    print(row["编号"], row["金额"])',
  },
  'python-fast/py.function': {
    question: '为什么第二次调用要从零开始？',
    input: '先统计 12、空字符串、待核和 0，再给同一个函数传入空列表。第二次还应该有上一批的金额吗？',
    answer: '把笔数、总额和错误列表放在函数里面，每次调用都会重新创建。第一批有效 2 笔共 12 元，第二批 0 笔 0 元，错误列表也为空。',
  },
  'python-fast/py.records': {
    question: '一批记录里，有哪几笔金额能直接使用？',
    input: '1 到 4 号的金额依次是「12」、空字符串、「待核」和「0」。每条都有编号和金额两个键。',
    answer: '按键查找金额。1 号和 4 号都是有效记录，合计 12 元。2 号为空，3 号需要核对原始格式。',
  },
  'python-fast/py.errors': {
    question: '空值和格式错误应该放在一起吗？',
    input: '2 号没有填金额，3 号写着「待核」。要分开记录两条异常，又不影响后面的 0 元记录。',
    answer: '转换前单独处理空字符串。对非空的「待核」，整数转换会触发 ValueError，记下编号再继续。文件访问失败属于 OSError，要另查路径或权限。',
  },
  'file-organize/py.files': {
    question: '先预览副本，哪些文件改名会冲突？',
    input: '五个副本依次是 01_甲.xlsx、02_甲.xlsx、03_乙.xlsx、乙.xlsx、04_丙.xlsx。先在纸上去掉开头的两位数字和下划线。',
    answer: '两份甲会重名，乙.xlsx 已存在。仅 04_丙.xlsx 可以改成丙.xlsx。预览到这里就可以停下，不操作原件。',
  },
  'file-organize/py.naming': {
    question: '怎样只去掉开头的编号？',
    input: '比较副本「04_丙.xlsx」和「乙.xlsx」。规则只处理开头的两位数字和下划线，扩展名保留。',
    answer: '预览结果分别为丙.xlsx 和乙.xlsx。先生成目标清单，核对重名后再决定是否改名。',
    code: 'import re\nprint(re.sub(r"^[0-9]{2}_", "", "04_丙.xlsx"))  # 丙.xlsx',
  },
  'file-organize/py.conflicts': {
    question: '目标文件还不存在，就能改名吗？',
    input: '01_甲.xlsx 和 02_甲.xlsx 都会生成甲.xlsx。即使目录里还没有甲.xlsx，也要先比较两个目标名。',
    answer: '两份甲文件都要跳过。另一种冲突是乙.xlsx 已经存在，不能用 03_乙.xlsx 覆盖它。',
  },
  'file-organize/py.move': {
    question: '为什么第二次运行应该改名 0 份？',
    input: '先对照下面的五份副本清单，模拟运行两次。只看副本，不需要提供真实文件。',
    answer: '第一次只有 04_丙.xlsx 变为丙.xlsx。第二次它已不含编号，甲、乙的冲突仍存在，五份副本都保留。',
  },
  'file-organize/py.errors': {
    question: '预览后目标文件又出现了怎么办？',
    input: '预览时还没有丙.xlsx，执行前却发现了同名副本。先确认路径和文件清单。',
    answer: '跳过冲突项，不覆盖已有文件。遇到 OSError 时保留源文件名和失败原因，重新核对副本清单后再试。',
  },
  'html-tables/py.dict': {
    question: '怎样把网页表头和一行数据配成字典？',
    input: '离线示例的表头是「地点」「人数」，首行是「上海,浦东」「8」。地点里的英文逗号也属于这个字段。',
    answer: '先检查行宽与表头一致、表头没有重名。以表头为键，按列配对后就能用「地点」得到完整的「上海,浦东」。',
    code: 'row = dict(zip(["地点", "人数"], ["上海,浦东", "8"], strict=True))\nprint(row["地点"])',
  },
  'public-api/py.dict': {
    question: '怎样区分查询参数和返回的字段？',
    input: '离线样例中，查询词是「上海 浦东」，返回的记录编号为 7、数量为 0。只查看本地示例，无需发请求。',
    answer: '查询字典保存要查什么。响应字典保存返回了什么。用键判断字段是否存在，保留有效的 0。',
    code: 'params = {"q": "上海 浦东"}\nrow = {"id": 7, "count": 0}\nif "count" in row:\n    print(params["q"], row["count"])',
  },
}

export function shortExample(monthly: boolean, template: string | null | undefined, topic: string): Example | undefined {
  if (monthly) return Object.hasOwn(monthlySteps, topic) ? monthlySteps[topic] : undefined
  if (!template && topic === 'py.rename') return {
    question: '为什么金额少了 50 元？',
    input: '甲店的「金额」列有 120 和 80，乙店的「金额（元）」列有 50。直接拼接后，只加「金额」就只有 200 元。',
    answer: '两列含义相同，单位都是元。把乙店的「金额（元）」改为「金额」再拼接，3 笔合计 250 元。若两列含义或单位不一致，先核实再改名。',
    code: 'b = b.rename(columns={"金额（元）": "金额"}, errors="raise")',
  }
  if (topic === 'py.files' || topic === 'py.read') {
    const files = topic === 'py.files'
    if (template === 'sales-analysis') return {
      question: files ? '找出保留了每笔交易的工作簿' : '读进来的销售明细应该有几行？',
      input: '示例表有「门店」「金额」两列。甲店 75、25、空白，乙店 40、60、待核，丙店 35、0。每笔单独占一行。',
      answer: '选原始明细表，共 8 行。先保留空白、待核和零，方便下一步分别处理。',
    }
    if (template === 'sales-chart') return {
      question: files ? '找出适合直接画图的汇总表' : '读入的表里每家门店是否只出现一次？',
      input: '示例表有「门店」「销售额」两列。甲 100 元、乙 100 元、丙 35 元。',
      answer: '选一店一行的汇总表，共 3 行。调换行序后，店名仍应和原来的销售额对应。',
    }
  }
  return sharedSteps[template + '/' + topic]
}

const practiceSteps: Record<string, Example> = {
  'python-fast/py.lists': {
    question: '四个金额中，第二个和最后一个分别是什么？',
    input: '按顺序保留「12」、空字符串、「待核」、「0」。试试直接按位置取出它们。',
    answer: '下标从 0 开始。第二项是空字符串，末项是表示零的文本。删除空值会改变原始位置。',
    code: 'values = ["12", "", "待核", "0"]\nprint(repr(values[1]), repr(values[-1]))',
  },
  'python-fast/py.branch': {
    question: '怎么把空字符串和 0 分开？',
    input: '先看原始文本，去掉空格后为空才记为空值。其余内容尝试做整数转换。',
    answer: '第二条为空，第三条格式不对。第四条的文本是「0」，成功转换后要计一笔。',
    code: 'for raw in ["12", "", "待核", "0"]:\n    if not raw.strip():\n        print("空值")\n    else:\n        print("待转换", raw)',
  },
  'python-fast/py.loop': {
    question: '处理到第三条格式错误时，第四条还会读到吗？',
    input: '逐条读「12」、空字符串、「待核」、「0」。某条内容有问题时，跳过本条，继续下一条。',
    answer: '用 continue 跳过当前迭代，下一条 0 仍会进入统计。用 break 则会提前结束整个循环。',
    code: 'for n, raw in enumerate(["12", "", "待核", "0"], 1):\n    try:\n        amount = int(raw)\n    except ValueError:\n        continue\n    print(n, amount)',
  },
  'file-organize/py.text': {
    question: '如何只去掉名字开头的编号？',
    input: '对比「04_丙.xlsx」和「乙.xlsx」。先确认前两个字符是数字，第三个字符是下划线。',
    answer: '仅第一份符合规则，去掉开头三位后应为「丙.xlsx」。不应截掉乙的文件名。',
    code: 'name = "04_丙.xlsx"\nif name[:2].isdigit() and name[2:3] == "_":\n    print(name[3:])',
  },
  'file-organize/py.pathparts': {
    question: '怎样保证改名时保留原扩展名？',
    input: '取「04_丙.xlsx」的主文件名和扩展名，分别检查。',
    answer: '主文件名是 04_丙，扩展名是 .xlsx。只对主文件名使用改名规则，最后接回扩展名。',
    code: 'from pathlib import Path\np = Path("04_丙.xlsx")\nprint(p.stem, p.suffix)',
  },
  'file-organize/py.lists': {
    question: '为什么要先列出所有目标名？',
    input: '「01_甲.xlsx」和「02_甲.xlsx」都准备改为「甲.xlsx」。',
    answer: '保留目标列表中的重复项，才能发现两份副本指向同一个目标名。',
    code: 'targets = ["甲.xlsx", "甲.xlsx", "乙.xlsx", "乙.xlsx", "丙.xlsx"]\nprint(targets.count("甲.xlsx"))',
  },
  'file-organize/py.loop': {
    question: '遍历清单时，可以只预览而不改名吗？',
    input: '逐一打印原名和计划名称，等完整列表生成后再检查冲突。',
    answer: '可以。只生成文字预览，不调用改名函数。还要与其他副本的计划名和已有文件比较。',
    code: 'for name in ["03_乙.xlsx", "04_丙.xlsx"]:\n    print(name, "→", name[3:])',
  },
  'file-organize/py.branch': {
    question: '目标名称冲突时应走哪条分支？',
    input: '本来准备把「03_乙.xlsx」改为「乙.xlsx」，但目录里已经有一份乙。',
    answer: '跳过并标记冲突。只有原名与目标名不同、目标不存在、也没有其他副本指向同名时，才允许改名。',
    code: 'existing = {"03_乙.xlsx", "乙.xlsx"}\nif "乙.xlsx" in existing:\n    print("跳过，不覆盖")',
  },
}

// The preview and the reader share this inventory. A matched resource, the
// discovery card and a lesson with an example are three separate things.
export function lessonExample(templateId: string | null | undefined, topicId: string, s4 = false) {
  const monthly = templateId === 'excel-monthly'
  if (s4 && (templateId === 'html-tables' || templateId === 'public-api') && extensionGuide(templateId, topicId))
    return templateId
  if (s4 && templateId === 'sales-analysis' &&
    ['py.files', 'py.read', 'py.numeric', 'py.missing', 'py.mask', 'py.conditions', 'py.group'].includes(topicId))
    return 'analysis'
  if (s4 && templateId === 'sales-chart' && ['py.files', 'py.read', 'py.bar', 'py.figure'].includes(topicId))
    return 'chart'
  if (s4 && templateId && practiceSteps[templateId + '/' + topicId]) return practiceSteps[templateId + '/' + topicId]
  if (monthly && (topicId === 'py.read' || topicId === 'py.rename')) return 'monthly'
  if (!monthly && ['py.run', 'py.values'].includes(topicId)) return 'setup'
  if (templateId === 'python-basics' && ['py.text', 'py.lists', 'py.branch', 'py.loop'].includes(topicId))
    return 'basics'
  return shortExample(monthly, templateId, topicId)
}

export function hasLessonExample(templateId: string | null | undefined, topicId: string, s4 = false): boolean {
  return !!lessonExample(templateId, topicId, s4)
}
