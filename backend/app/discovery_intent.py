"""Local interpretation only. Opening a suggestion does not create a draft or goal."""

import re
from unicodedata import normalize

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection

from app.auth import Current
from app.browsing import pilot
from app.discovery import available_templates
from app.goal_candidate import conflicting_language, match_preset
from app.http import Database, Problem, Result
from app.route_planner import RouteOptions, route_scope
from app.s1 import require_write

router = APIRouter(prefix="/discovery", dependencies=[Depends(pilot, scope="function")])


class IntentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=1000)


_LOCATION = (
    r"(?:门店|店铺|分店|店|网点|门市|商铺|地点|地区|区域|片区|城市|省份|大区|仓库|分公司|营业点)"
)
_KEY = r"(?:工号|学号|编号|编码|姓名|名称|姓名拼音|员工号|客户号|订单号|手机号|身份证号|商品码|条码|id|主键|键值)"
_JOIN = r"(?:匹配|关联|连接|联接|查找|补|填入|对齐|带出|添加|新增|拼接)"
_MERGE = r"(?:合并|拼接|合成一张表)"
_NEGATED = re.compile(
    r"不想|不要|不用|不学|不是|别用|不打算|无需|不需要|并非|取消|别再|不按|不再|不(?:合并|分析|追加|汇总|分组|匹配|补列|拼接)"
)


def _positive_segments(text: str) -> tuple[str, bool]:
    # Drop rejected alternatives, preserving the affirmative part of “不是 A，而是 B”.
    # In particular, “不改变行数” describes a wanted shape, not a rejected operation.
    clauses = re.split(r"[,。.;:!?、]|而是|只想|只要|改为|改成|(?:但|只)把|(?<!不)是按", text)
    keep = []
    rejected = False
    for clause in clauses:
        negative = _NEGATED.search(clause)
        if negative:
            clause = clause[: negative.start()]
            rejected = True
        if clause:
            keep.append(clause)
    return "，".join(keep), rejected


def _operation(text: str, rejected: bool) -> str | None:
    merge = bool(re.search(_MERGE, text) and re.search(r"表|月报|excel|明细|报表", text))
    group = bool(
        re.search(rf"(?:每|各)(?:个|家)?{_LOCATION}.{{0,5}}(?:一|1)行", text)
        or re.search(rf"(?:一|1)行.{{0,5}}(?:一家|一个){_LOCATION}", text)
        or re.search(r"分组|按.{1,8}(?:汇总|求和|统计|合计|小计|总计|加总|归总)", text)
        or re.search(
            rf"(?:每|各|逐|按)(?:个|家)?{_LOCATION}[^，]{{0,10}}(?:小计|合计|加总|总计|总额|总和|总数)",
            text,
        )
        or (re.search(_LOCATION, text) and re.search(r"小计|分类合计|分项合计|加总|归总", text))
        or (re.search(_LOCATION, text) and re.search(r"汇总|求和|分店统计|统计各|各店合计", text))
    )
    match = bool(
        re.search(
            r"(?:补|添|加|拼|扩|增|填|多)(?:上|入|齐|充|加|一|1|几|两|2|新){0,3}(?:个)?列", text
        )
        or re.search(r"横向(?:合并|匹配|拼接|连接)|按.{1,10}(?:匹配|关联)|补入花名册", text)
        or re.search(rf"{_KEY}.{{0,10}}{_JOIN}|{_JOIN}.{{0,6}}{_KEY}", text)
        or (
            merge
            and re.search(
                r"行数.{0,6}(?:不变|相同|原样)|不(?:改变|增加|改变原来的)行数|几行.{0,8}几行", text
            )
        )
    )
    append = bool(
        re.search(
            r"纵向(?:追加|拼接|合并)|往下(?:追加|拼|接)|追加(?:明细|行)|明细追加|按行合并|上下拼接|逐行追加|保留每一笔",
            text,
        )
    )
    if sum((append, match, group)) > 1:
        return "clarify"
    if group and not re.search(r"画|绘|图表|柱状图|可视化", text):
        return "group"
    if match or (merge and re.search(rf"按(?:照)?[^，]{{0,8}}{_KEY}", text)):
        return "match"
    if append:
        return "append"
    if merge:
        if (
            rejected
            or group
            or re.search(r"汇总|统计|小计|总计|加总|归总|补充|按.{0,10}对照", text)
        ):
            return "clarify"
        return "append" if re.search(r"月报|明细", text) else "clarify"
    return None


def classify(original: str) -> tuple[str, str | None]:
    """Check the intended operation before keywords such as 'merge' or 'Excel'."""
    text = "".join(normalize("NFKC", original).lower().split())
    if not text or conflicting_language(original):
        return "unknown", None
    text, rejected = _positive_segments(text)
    if (
        "文件" in text
        and re.search(r"去掉|去除|删除|清理|移除", text)
        and re.search(r"编号|序号|数字前缀|前缀数字", text)
    ):
        return "files", "file-organize"
    if re.search(
        r"(?:少(?:了|算了?|掉了?)?(?:50|五十)|(?:只|才)(?:算出|有|剩下?)?(?:200|两百))"
        r"(?=元|块|$|[，。！!？?])"
        r"|(?:列名|表头).{0,8}(?:不同|不一|对不上|不匹配|错|问题|丢失|对齐|不统一|找不到)"
        r"|(?:统一|修改|调整|核对|对齐|重命名|找不到)(?:金额)?(?:列名|表头)"
        r"|(?:金额|销售额)列.{0,6}(?:不同|不一|对不上|错|丢了)|dataframe\.rename",
        text,
    ):
        return "rename", None
    operation = _operation(text, rejected)
    if operation:
        return operation, "excel-monthly" if operation == "append" else None
    if rejected:
        return "unknown", None
    code = match_preset(original)
    if code:
        return ("files" if code == "file-organize" else "preset"), code
    if re.fullmatch(
        r"(?:我|我想|想|想要|我要|准备|打算)?(?:学(?:习)?|了解|看看)?python[。.!！?？]*", text
    ) or ("python" in text and re.search(r"不知道|不清楚|能(?:干|做)什么|从哪.{0,2}开始", text)):
        return "python", None
    return "unknown", None


def _rename_available(db: Connection) -> bool:
    try:
        route_scope(
            db, RouteOptions(target_topic_ids=["py.rename"], focus_only=True), "python", None
        )
    except Problem as exc:
        if exc.code not in {"INVALID_REFERENCE", "DEPENDENCY_CYCLE"}:
            raise
        return False
    return True


@router.post("/intent")
def intent(body: IntentInput, request: Request, current: Current, db: Database) -> Result[dict]:
    require_write(db, current.user_id, "discovery_v2")
    kind, code = classify(body.text)
    topics = ["py.rename"] if kind == "rename" else []
    choices = available_templates(db, current.user_id) if code or kind == "group" else []
    related = "sales-analysis" if kind == "group" and "sales-analysis" in choices else None
    valid = _rename_available(db) if topics else code is not None and code in choices
    return Result(
        data={
            "text": body.text,
            "kind": kind,
            "template_id": code if valid else None,
            "target_topic_ids": topics if valid else [],
            "focus_only": valid and kind == "rename",
            "available": valid,
            "related_template_id": related,
        },
        trace_id=request.state.trace_id,
    )
