"""Local, editable draft contract. No network or persistence in M1."""

import re
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.catalog import Template

DraftText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
PRESET_CODES = (
    "excel-monthly",
    "python-basics",
    "python-fast",
    "file-organize",
    "sales-analysis",
    "sales-chart",
    "html-tables",
    "public-api",
)
OTHER_LANGUAGE = re.compile(
    r"(?<![a-z])(?:java(?:script)?|typescript|c\+\+|c#|go(?:lang)?|sql|rust|php|ruby|kotlin|"
    r"swift|vba|js|[cr](?!\s*[盘列:]))(?![a-z])"
)


class GoalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: DraftText
    direction: Literal["python"] | None = None


class GoalCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    criteria: DraftText | None
    missing: list[DraftText]


def conflicting_language(description: str) -> bool:
    """A prior language is fine when the current request clearly names Python."""
    text = normalize("NFKC", description).lower()
    if not OTHER_LANGUAGE.search(text):
        return False
    request = re.split(r"现在|这次|想要?|准备|打算|希望|改用|改学|改为|转向|换成", text)[-1]
    return "python" not in request or bool(OTHER_LANGUAGE.search(request))


def match_preset(description: str) -> str | None:
    """Only suggest a concrete local exercise. A bare language name needs clarification."""
    text = "".join(normalize("NFKC", description).lower().split())
    if re.search(r"不想|不要|不用|不学|不是|别用|无需|不需要|不打算|不合并|不分析", text):
        return None
    if conflicting_language(description):
        return None
    # The drawing exercise is specifically a bar chart. Do not silently switch
    # a different requested output to this exercise or to sales analysis.
    if re.search(r"折线|饼[状形]?图|扇形图|散点图|直方图|linechart|piechart", text):
        return None
    if "合并" in text and ("月报" in text or "excel" in text):
        return "excel-monthly"
    if "文件" in text and re.search(r"批量.{0,8}(整理|重命名|改名|分类)|整理文件夹", text):
        return "file-organize"
    if re.search(r"网页|html", text) and re.search(r"表格|公开网页数据", text):
        return "html-tables"
    if re.search(r"(公开|公共|开放)(的)?api", text):
        return "public-api"
    if re.search(r"销售|数据|python|pandas|matplotlib|可视化图表", text) and re.search(
        r"可视化|绘图|画图|图表|柱状图|柱形图", text
    ):
        return "sales-chart"
    sales = re.search(r"销售(额|量|数据|情况|报表|明细)|销量|门店销售", text)
    if (sales and re.search(r"分析|汇总|统计", text)) or re.search(
        r"分析销售$|销售分析|(python|pandas)(的|做|进行|学习)?(数据分析|分析数据)", text
    ):
        return "sales-analysis"
    if "python" in text:
        if re.search(r"零基础|从零|没(有)?编程(基础|经验)|不会编程", text):
            return "python-basics"
        if re.search(
            r"快速入门|快速上手|速成|有编程基础|会编程|有编程经验|快速学(习)?python", text
        ):
            return "python-fast"
        if re.search(
            r"python(的)?语法|基础语法|基本语法|python入门|入门python|python基础|变量.{0,8}循环",
            text,
        ):
            return "python-basics"
    return None


def local_candidate(draft: GoalInput, template: Template) -> GoalCandidate:
    if match_preset(draft.description) == template.code:
        return GoalCandidate(title=template.title, criteria=template.criteria, missing=[])
    return GoalCandidate(
        title=draft.description[:200], criteria=None, missing=["你希望独立完成什么任务？"]
    )
