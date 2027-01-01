import { firstPack } from './lessonContent'

export type PracticeGroup = '01' | '02' | '03' | '04'
export type PackFile = { path: string; label: string; names: string[] }
export type InputSheet = (typeof firstPack.books)[number] & { reordered?: boolean }
function book(store: string, values: number[], header = '金额', reordered = false): InputSheet {
  return {
    file: store + (store.startsWith('新') ? '月报.xlsx' : '店月报.xlsx'), header, reordered,
    rows: values.map((amount, i) => ({ day: '2026-11-0' + (i + 1), store, amount })),
  }
}
const a = book('新甲', [75, 25])
const b = book('新乙', [40, 60], '销售额', true)
function pack(name: string, label: string, sheets: InputSheet[]): PackFile {
  return { path: '/exercises/' + name + '.zip', label, names: sheets.map(s => s.file) }
}
const original = firstPack.books
const reorder = [a, book('新乙', [40, 60], '金额', true)]
const rename = [a, b]
const extra = [book('丙', [35])]
const thirdPack = pack('rename', '下载 03 · 销售额', rename)
export const exercises = {
  '01': {
    name: '对齐表头', sheets: original as InputSheet[], downloads: [pack('practice', '下载甲乙练习表', original)],
    instruction: '只用 01。甲乙两张表的金额单位相同，列名略有不同。',
    clue: '只加「金额」得到 200 元。乙店的 50 元还在「金额（元）」里。',
  },
  '02': {
    name: '列换了顺序', sheets: reorder, downloads: [pack('reorder', '下载 02 · 换列序', reorder)],
    instruction: '只用 02。新乙把金额放在第一列，怎样让每笔钱仍属于原来的门店？',
    clue: '新乙第一列是金额。按列名选取日期、门店、金额，别直接按位置盖上新表头。',
  },
  '03': {
    name: '换成销售额', sheets: rename, downloads: [thirdPack],
    instruction: '只用 03。新乙把第一列改成了「销售额」。这次约定它和金额口径一致，单位为元。',
    clue: '先将「销售额」映射为「金额」，再按列名选列。不能把 02 和 03 的同名文件混放。',
  },
  '04': {
    name: '追加丙店', sheets: [...rename, ...extra], downloads: [thirdPack, pack('extra', '下载 04 · 丙店', extra)],
    instruction: '先解压 03，再把 04 的丙店月报放进同一个输入目录。04 单独只有丙店一笔。',
    clue: '沿用 03 的两份输入，再读丙店的 35 元。上次的输出不要放进输入目录。',
  },
} satisfies Record<PracticeGroup, { name: string; sheets: InputSheet[]; downloads: PackFile[]; instruction: string; clue: string }>

export const groups = Object.keys(exercises) as PracticeGroup[]

export function exerciseTitle(code:string, available?:readonly string[]) {
  const group = groups.find(g => g === code)
  if (!group || (available && !available.includes(code))) return '原练习组暂不可用，可查看旧记录'
  return group + ' ' + exercises[group].name
}

export function practiceResult(group: PracticeGroup) {
  const sheets = exercises[group].sheets
  const rows = sheets.flatMap(book => book.rows)
  const stores = sheets.map(book => ({
    store: book.rows[0].store, count: book.rows.length, amount: book.rows.reduce((sum, row) => sum + row.amount, 0),
  }))
  return { rows, stores, total: stores.reduce((sum, row) => sum + row.amount, 0) }
}

export interface Guide {
  question: string
  purpose: string
  focus: string
  minutes: number
  hints: [string, string]
  questionHelp: string
  remedy: string
  snippet: string
}

export const monthlyGuides: Record<string, Guide> = {
  'py.files': {
    question: '这次要读哪几份工作簿？',
    purpose: '先单独放好这次的输入，避免重复计算上次的结果。',
    focus: '只列出 inputs 下的 .xlsx 文件。', minutes: 3,
    hints: ['先数一数本组应该收到几家店的文件。', '跳过以 ~$ 开头的临时文件。输入和输出分开存放。'],
    questionHelp: '文件数量怎么变多了？',
    remedy: '先关闭正在编辑的表格，再看 inputs 是否混入了上次的汇总或其他练习。不要直接删除原件。',
    snippet: 'files = [p for p in folder.glob("*.xlsx")\n         if p.is_file() and not p.name.startswith("~$")]',
  },
  'py.read': {
    question: '工作簿里一共有几笔销售？',
    purpose: '读出每家店的「销售明细」，在合并前确认没有漏表或漏行。',
    focus: '按工作表名读取，分别检查列名和行数。', minutes: 5,
    hints: ['先找工作表标签。表头那一行不算销售记录。', '用 sheet_name 指定「销售明细」，再用 columns 看列名、len 数明细。'],
    questionHelp: '找不到文件或工作表怎么办？',
    remedy: '核对脚本同级的 inputs 目录、文件扩展名和底部标签。用 pd.ExcelFile(path).sheet_names 查看实际名称。缺少 openpyxl 时，在运行脚本的同一环境里安装它。',
    snippet: 'table = pd.read_excel(path, sheet_name="销售明细")\nprint(table.columns.tolist(), len(table))',
  },
  'py.dict': {
    question: '怎样让几种写法指向同一个字段？',
    purpose: '用一张对照表保存原名和统一后的列名，方便下一步复用。',
    focus: '冒号左边是原名，右边是目标名。', minutes: 3,
    hints: ['先找金额列的不同写法。', '多个键可以对应同一个值。不要给不认识的字段套默认值。'],
    questionHelp: '为什么按名字查不到？',
    remedy: '原名要逐字匹配。全角括号、空格、单位都会影响结果。先看 columns 的原样输出，再决定是否补充规则。',
    snippet: 'names = {"金额（元）": "金额", "销售额": "金额"}\nprint(names["销售额"])  # 金额',
  },
  'py.rename': {
    question: '为什么合计只有 200 元？',
    purpose: '先确认销售金额的含义和单位，再把不同写法改成同一个列名。',
    focus: '用 rename 统一字段，保留原始工作簿。', minutes: 5,
    hints: ['对照两张表中表示钱的那一列，括号也算列名的一部分。', '拼接按列名对齐。先把同义同单位的列改为「金额」，检查有无重名。'],
    questionHelp: '金额为什么分成了两列？',
    remedy: '拼接时，同名列才放在一起。如果两列含义不同或一个用万元、一个用元，先核实口径和换算规则。遇到从未见过的字段，停下核对，不要直接改名。',
    snippet: 'names = {"金额（元）": "金额", "销售额": "金额"}\ntable = table.rename(columns=names)',
  },
  'py.select': {
    question: '表头一样，顺序不同怎么办？',
    purpose: '先按列名取出统一的三列，防止把门店和金额放错位置。',
    focus: '用列名列表指定顺序，不要重新覆盖列名。', minutes: 3,
    hints: ['确定输出需要的列名及其顺序。', '缺列、重复列或未知列都要先核对。统一名称后再按列名取列。'],
    questionHelp: '为什么选列时报 KeyError？',
    remedy: '用 table.columns.tolist() 对照表头。若仍为「销售额」，先确认含义并改名，再按日期、门店、金额选列。',
    snippet: 'columns = ["日期", "门店", "金额"]\ntable = table[columns]',
  },
  'py.concat': {
    question: '怎样把每家店的明细接在一起？',
    purpose: '保留每笔交易，把同一结构的表逐张向下追加。',
    focus: '使用 concat 逐行合并，并重新编号。', minutes: 4,
    hints: ['各店明细的行数相加，就是合并后应该得到的行数。', '按行追加时使用 axis=0。合计另算，不要把它追加为一笔明细。'],
    questionHelp: '为什么多出一列或多出几行？',
    remedy: '多一列时先比对原始列名。多几行时核对文件清单和每张表的行数，别靠去重删掉可能相同的真实交易。',
    snippet: 'detail = pd.concat(parts, axis=0, ignore_index=True)',
  },
  'py.check': {
    question: '合计对了，门店也对吗？',
    purpose: '分别核对每家店的笔数、日期和金额，发现总额掩盖的错位。',
    focus: '按门店分组，同看笔数与金额。', minutes: 5,
    hints: ['先把同一门店的记录放在一起，分别数行和求和。', '总数相同也可能归属有误。逐行对照来源工作表，保留金额为零的记录。'],
    questionHelp: '笔数和原表对不上怎么办？',
    remedy: '返回每店输入逐一对照日期和金额，检查是否漏读、重复读、空门店或金额格式出错。先查明原因再输出。',
    snippet: 'totals = detail.groupby("门店")["金额"].agg(["size", "sum"])\nprint(totals)',
  },
  'py.export': {
    question: '再运行一遍，会把结果也加进去吗？',
    purpose: '把明细和分店汇总分开导出，重新打开检查，确保下次只读原始输入。',
    focus: 'outputs 与 inputs 并列，写表时不导出行号。', minutes: 4,
    hints: ['先看看输出路径是不是位于 inputs 里面。', '把结果写到同级 outputs。每次新建结果文件，重新读取明细核对笔数。'],
    questionHelp: '第二次的结果翻倍了怎么办？',
    remedy: '检查输入目录里是否混入了上次结果，脚本每次运行前都要从空列表开始收集原表。保持原始输入不变，再对照两次输出。',
    snippet: 'with pd.ExcelWriter(target) as writer:\n    detail.to_excel(writer, sheet_name="明细", index=False)\n    totals.to_excel(writer, sheet_name="门店汇总", index=False)\n\ncheck = pd.read_excel(target, sheet_name="明细")\nprint(len(check), check["金额"].sum())',
  },
}

// The verification script reads this exact string and executes it only with
// the application's own synthetic inputs. The app itself never runs Python.
export const referencePython = `from pathlib import Path
import pandas as pd

# 1. 只收集本次练习目录里的工作簿，不读输出目录。
root = Path(__file__).resolve().parent
folder = root / "inputs"
files = sorted(p for p in folder.glob("*.xlsx")
               if p.is_file() and not p.name.startswith("~$"))
if not files:
    raise ValueError("请把本组练习表解压到脚本旁的 inputs 文件夹")

# 2–5. 按表名读取。此映射只适用于本练习中已确认同义、同单位的列。
names = {"金额（元）": "金额", "销售额": "金额"}
columns = ["日期", "门店", "金额"]
raw = []
for path in files:
    table = pd.read_excel(path, sheet_name="销售明细")
    print(path.name, table.columns.tolist(), len(table))
    raw.append(table)

# 在 01 组先重现漏算。直接堆叠原表，不同列名会各占一列。
before = pd.concat(raw, ignore_index=True)
if {"金额", "金额（元）"} <= set(before):
    print(f"直接合并，只看金额列 {before['金额'].sum():g} 元")
    print(f"漏掉的金额（元）列 {before['金额（元）'].sum():g} 元")

parts = []
for path, table in zip(files, raw):
    table = table.rename(columns=names)
    if not table.columns.is_unique or set(table) != set(columns):
        raise ValueError(f"{path.name} 有缺列、重名或未知列，请先核对含义和单位")
    table = table[columns].copy()
    table["金额"] = pd.to_numeric(table["金额"], errors="raise")
    if table.isna().any().any():
        raise ValueError(f"{path.name} 有空值，请先核对原表")
    parts.append(table)

# 6–7. 按行合并。合计和分组结果都不混入明细。
detail = pd.concat(parts, axis=0, ignore_index=True)
totals = (detail.groupby("门店", as_index=False)
          .agg(笔数=("金额", "size"), 销售额=("金额", "sum")))
print(detail)
print(totals)
print(len(detail), "行，合计", detail["金额"].sum(), "元")
if len(detail) != sum(len(table) for table in raw):
    raise ValueError("明细笔数与原表不符")

# 8. 输出到独立目录，不覆盖以前的练习结果。
out = root / "outputs"
out.mkdir(exist_ok=True)
target = out / "合并明细.xlsx"
number = 2
while target.exists():
    target = out / f"合并明细_{number}.xlsx"
    number += 1
with pd.ExcelWriter(target, engine="openpyxl") as writer:
    detail.to_excel(writer, sheet_name="明细", index=False)
    totals.to_excel(writer, sheet_name="门店汇总", index=False)
check = pd.read_excel(target, sheet_name="明细")
by_store = pd.read_excel(target, sheet_name="门店汇总")

# 逐列逐行核对，连同日期、门店一起比较。日期精度等存储类型可以不同。
pd.testing.assert_frame_equal(check, detail, check_dtype=False, check_exact=True)
pd.testing.assert_frame_equal(by_store, totals, check_dtype=False, check_exact=True)
print(target.name, "重新打开后", len(check), "行", check["金额"].sum(), "元")
print("明细逐笔一致，门店汇总逐店一致")`
