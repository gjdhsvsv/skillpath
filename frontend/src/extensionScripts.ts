// Static downloads only. No private data, URL or executable input is interpolated.
const prelude = `"""SkillPath 离线合成练习 · Python 3.10+，只使用标准库。"""
import csv
import io
from pathlib import Path
`

const exportCsv = String.raw`

def write_and_check(name, fields, records):
    """按指定列顺序导出，再逐行核对。只写新文件，重复运行可复查同一份结果。"""
    output = Path(__file__).with_name(name)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(records)
    data = buffer.getvalue().encode("utf-8")
    try:
        with output.open("xb") as f:
            f.write(data)
    except FileExistsError:
        if output.read_bytes() != data:
            raise ValueError(f"{name} 已有不同内容。请换新文件夹练习，原文件未改动。")

    with output.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != fields or len(set(fields)) != len(fields):
            raise ValueError("列名或顺序有误")
        saved = list(reader)
    expected = [{key: str(row[key]) for key in fields} for row in records]
    if saved != expected:
        raise ValueError("读回后内容、行数或顺序不符")
    print(f"{name} 读回核对通过，共 {len(saved)} 行数据")
    for row in saved:
        print(row)
`

const start = `

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f"本次未完成，{error}") from None
`

export const htmlScript = prelude + `from html.parser import HTMLParser
` + exportCsv + String.raw`

# 只针对练习里的简单静态表。按 id 定位，核对表题和表头，不合并跨行或跨列的格子。
class Visitors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.found = False
        self.rows = []
        self.caption = ""
        self.tag = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if self.inside:
                raise ValueError("目标表中嵌套了表格")
            self.inside = attrs.get("id") == "visitors"
            if self.inside:
                if self.found:
                    raise ValueError("重复的目标表")
                self.found = True
        if not self.inside:
            return
        if tag == "tr":
            self.row = []
        if tag in ("caption", "th", "td"):
            if "rowspan" in attrs or "colspan" in attrs:
                raise ValueError("请改用没有合并单元格的表")
            self.tag, self.cell = tag, ""

    def handle_data(self, data):
        if self.inside and self.tag:
            self.cell += data

    def handle_endtag(self, tag):
        if not self.inside:
            return
        if tag == self.tag:
            if tag == "caption":
                self.caption = self.cell.strip()
            else:
                self.row.append(self.cell.strip())
            self.tag = ""
        elif tag == "tr":
            self.rows.append(self.row)
        elif tag == "table":
            self.inside = False


def main():
    page = Path(__file__).with_name("venues.html").read_text(encoding="utf-8")
    table = Visitors()
    table.feed(page)
    table.close()
    if table.inside or not table.rows or table.caption != "到访人数":
        raise ValueError("找不到完整的到访人数表")
    fields = table.rows[0]
    if fields != ["地点", "人数"]:
        raise ValueError("请检查表头、重名或列序")

    records = []
    total = 0
    for n, cells in enumerate(table.rows[1:], 2):
        if cells == fields:
            print(f"跳过第 {n} 行，重复表头")
        elif len(cells) != len(fields):
            print(f"跳过第 {n} 行，列数不符")
        else:
            row = dict(zip(fields, cells, strict=True))
            if not row["地点"] or not row["人数"].isdecimal():
                raise ValueError(f"请核对第 {n} 行的地点和人数")
            total += int(row["人数"])
            records.append(row)

    print(f"{len(records)} 个地点，共 {total} 人")
    write_and_check("venues.csv", fields, records)
` + start

export function apiScript(mode: '404' | 'offline' | 'success') {
  return prelude + `import json
import sys
from urllib.parse import parse_qs, urlencode
` + exportCsv + String.raw`

def main():
    # 只编码再解码，不发送任何请求。
    word = " 上海 浦东 ".strip()
    query = urlencode({"q": word})
    print(query)
    if parse_qs(query).get("q") != [word]:
        raise ValueError("还原的查询词有误")
    print("查询词", word)

    # 无参数时复现下载时的情境。也可用 python response.py 404 或 offline。
    mode = sys.argv[1] if len(sys.argv) > 1 else "` + mode + String.raw`"
    if mode not in ("success", "404", "offline"):
        raise ValueError("情境可选 success、404 或 offline")
    status = {"success": 200, "404": 404, "offline": None}[mode]
    if status is None:
        raise ValueError("无响应，模拟超时，不解析")
    if status != 200:
        raise ValueError(f"HTTP {status}，不解析")

    body = Path(__file__).with_name("response.json").read_text(encoding="utf-8")
    if not body.strip():
        raise ValueError("HTTP 200 但正文为空，不解析")
    try:
        obj = json.loads(body)
    except json.JSONDecodeError as error:
        raise ValueError(f"JSON 格式错误，行 {error.lineno}") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("rows"), list):
        raise ValueError("缺少 rows 或 rows 不是列表")

    source = obj["rows"]
    if not source:
        print("查询成功，0 条结果，仅导出表头")
    records, missed = [], []
    total = 0
    for n, row in enumerate(source, 1):
        if not isinstance(row, dict) or type(row.get("id")) is not int:
            raise ValueError(f"第 {n} 条缺少有效编号")
        if "count" not in row:
            missed.append(row["id"])
            print(f'编号 {row["id"]} 缺少 count')
            continue
        if type(row["count"]) is not int:
            raise ValueError(f"第 {n} 条数量类型不符")
        total += row["count"]
        records.append({"id": row["id"], "count": row["count"]})

    if len(records) + len(missed) != len(source):
        raise ValueError("输入和输出条数不符")
    print(f"导出 {len(records)} 条，缺字段 {len(missed)} 条，输入 {len(source)} 条，数量合计 {total}")
    write_and_check("response.csv", ["id", "count"], records)
` + start
}
