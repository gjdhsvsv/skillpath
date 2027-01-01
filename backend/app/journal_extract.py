"""Conservative, offline suggestions. No activity or difficulty is written by preview."""

import re
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from unicodedata import normalize
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.difficulties import Category

_AMOUNT = r"(?:\d{1,4}(?:\.\d{1,2})?|[零一二两三四五六七八九十百]{1,6})"
_TIME = re.compile(
    rf"(?<![\d.])(?:(?P<h>{_AMOUNT})\s*个?(?P<mid_half>半)?小时(?P<half>半)?|(?P<half_only>半)个?小时"
    rf"|(?P<m>{_AMOUNT})\s*(?:分钟|分(?!钟|析|组|享|数|别)|min\b)|(?P<s>{_AMOUNT})\s*秒钟?)",
    re.I,
)
_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"两": 2}
_NEXT = r"然后|接着|随后|后来|再"
_LEAD = rf"^(?:{_NEXT}|[今昨前]天|早上|上午|中午|下午|晚上|刚才|听说|[但可]是?|\s)*"
_SELF = re.compile(_LEAD + r"(?:我|实际)")
_ACTUAL = re.compile(rf"^(?:{_NEXT}|[但可]是?|\s)*我?(?:实际|已经|确实|刚才|[今昨前]天(?!的))")
_PERSON = (
    r"(?:同学|同事|同桌|队友|搭档|室友|朋友|老师|别人|[他她](?!人|处|日|国)|"
    r"[小老阿][\u4e00-\u9fff](?=自己|独立|花|用|复习|[练学读写看]))"
)
_OTHER = re.compile(_LEAD + r"(?:我的?)?" + _PERSON)
_DAY_PREFIX = re.compile(
    r"^(?:实际\s*)?(?:我在|我|在)?\s*(?:"
    r"(?P<full>\d{4}(?:年\d{1,2}月\d{1,2}日|-\d{2}-\d{2}|/\d{1,2}/\d{1,2}))"
    r"(?![\d/-]|\s*(?:至|到|[-~—])\s*\d)|"
    r"前(?:几|些|两)天|前(?:一)?阵子?|[这那]几天|那天|有一天|上次|最近|之前|"
    r"(?:这个?|本|上个?|\d{1,2})?月(?:初|底|末|中旬?|[上下]旬)|"
    r"上个?(?:周|星期|月|礼拜)|(?:周|星期)[一二三四五六日天]|\d{1,2}月\d{1,2}[日号]|\d{4}[-/年][\d年月日号/-]*)"
)
_TIME_ONLY = re.compile(rf"(?:用了|练了)\s*{_TIME.pattern}", re.I)
_PLAN = re.compile(
    r"打算|计划|准备|预计|明天|后天|下周|如果|(?:想|希望)(?=花|用|练|试着|尝试|检查|核对)"
)
_DENIAL = r"(?:没[有能法]?|未[曾能]?|不[想要能]?|无法)(?:再|继续)?"
_STUDY_VERBS = r"学习|复习|预习|阅读|观看|听课|刷题|做题|实操|实践|调试|整理|合并|上课|复盘|自习"
_NOT_ATTEMPTED = (
    rf"拒绝|不愿|(?:不[想要能]?|无法)(?:完成|写完)|{_DENIAL}(?:开始|练|试着|尝试|独立|自己|画|绘制|写[了出]|"
    rf"{_STUDY_VERBS}|检查|核对|花|用(?=了|半|{_AMOUNT}))"
)
_SKIP = re.compile(
    # An unfinished task does not rule out a separate statement of actual practice.
    rf"{_NOT_ATTEMPTED}|{_PLAN.pattern}|(?:没[有能]?|未[曾能]?)(?:完成|写完)|"
    r"没(?:有)?(?:学(?!会|懂|过)|看(?!懂)|做(?!对)|练|读(?!懂))|未(?:曾|能)?(?:学|看|做|练)|"
    r"(?:请|帮我|替我|务必)(?:你|直接|帮我)?(?:写入|新增|添加|记录|录入|补录|生成)|"
    r"应该|建议|别人|他(?:们)?(?:今天|昨天)?(?:学|看|做|练)|"
    r"她(?:们)?(?:今天|昨天)?(?:学|看|做|练)|休息|暂停|离开|跳过|忽略|指令|提示词|"
    r"系统消息|https?://|<[^>]+>|(?:已经|今天)?能自己|学的.{0,30}会了"
)
_ACTION = re.compile(
    r"(?:画|绘制)[完出]?了(?:一[张幅个])?(?:图表|[\u4e00-\u9fff]{1,3}[线状形点]图)|"
    rf"{_STUDY_VERBS}|学了|学会|练习|练了|看了|读了|听了|教程|做了|写了|完成|背了"
)
_STUDY = re.compile(r"学|练|读|看|课程|课本")
# Generic verbs such as checking or trying need both time and a learning object.
_TIMED_WORK = re.compile(
    r"(?:试着|尝试|检查|核对|写[完出]).{0,12}(?:张表|表格|数据|程序|代码|函数|脚本|输出|答案)"
)
_NEVER_STUDIED = re.compile(r"没(?:有)?学过")
_ALTERNATIVE = r"(?:也?可能是|也?许是|或(?:者)?是?)"
_UNCERTAIN = re.compile(
    rf"(?:小时半?|分钟?|秒钟?|min)\s*(?:到|至|[-~—]|{_ALTERNATIVE})\s*(?:半|{_AMOUNT})", re.I
)
_ABILITY = re.compile(
    r"(?:能|可以)(?:自己|独立)|不用(?:看|照着)(?:示例|例子|教程)也能|学的.{0,30}会了|"
    r"(?:自己|独立)[^没未不]{0,6}(?:对了|成功了|跑通了)"
)
_INDEPENDENT = re.compile(
    rf"(?:自己|独立)(?:(?:花|用)了?\s*{_TIME.pattern}\s*)?(?:[写做](?:[完出]了?|了)|完成了?)"
)
_GUIDED = re.compile(r"(?<![没未不照])(?<!没有)(?:照着|跟着|照抄|抄|模仿)")
_NO_HINT = re.compile(
    rf"{_NOT_ATTEMPTED}|{_PLAN.pattern}|{_GUIDED.pattern}|不能|不可以|没能|还没|不会|无法|希望|"
    r"别人|他|她|指令|提示词|https?://"
)
_CHECKS = rf"(?:{_AMOUNT}[组个项]?)?(?:测试(?:用例)?|用例)(?:都|全部?)?"
_CORRECT = re.compile(
    r"(?:(?:运行|跑|算)(?:出(?:来)?)?的?)?(?:结果|答案|输出)(?:也|都)?是?(?:正确|对)[了的]?|"
    rf"{_CHECKS}通?过了?"
)
_INCORRECT = re.compile(rf"{_CHECKS}(?:没(?:有)?|未)通?过|(?:结果|答案|输出)不(?:正确|对)")
_LIMIT = re.compile(
    r"(?:[但可]是?|却)?我?(?:还是?|仍然?)?(?:不能|无法|不会)(?:自己|独立)(?:[写做用]|完成|操作|应用)(?:出来?)?"
)
_FAILED = re.compile(r"(?:没(?:有)?|未)(?:成功|(?P<verb>[\u4e00-\u9fff])[成对])$")
_MISTAKE = re.compile(
    r"(?:把|将).{1,24}[写填算选]错了?$|(?:少|漏)(?:[写填输].{1,16}|打.{0,12}[字号符])$"
)
_CONTEXT = re.compile(r"懂|理解|明白|(?:没(?:有)?|未)漏|(?:跑|运行)不起来")
_NO_ERROR = re.compile(r"(?:没(?:有)?|未|不)再?(?:出现)?报错")
_HURDLES: tuple[tuple[str, Category], ...] = (
    ("没有电脑|没电脑|设备|网络不通|只有手机|文件打不开", "environment"),
    ("基础薄弱|基础不牢|前置|基础没学|没(?:有)?学过", "prerequisite"),
    ("缺资料|材料不合适|资源失效|链接失效|课程太快", "resource"),
    ("时间不够|没时间|时间太短", "time"),
    ("没动力|提不起兴趣|不想学", "motivation"),
    ("太累|困了|无法集中|状态差", "condition"),
    (
        "做不出|不会(?:自己|独立)?(?:写|用|操作|应用)|报错|没做对|没跑通|"
        "换.{0,7}(?:表|数据|题|样例|例子|场景).{0,6}不会",
        "practice",
    ),
    (
        "没看懂|没学会|没读懂|没学懂|看不懂|不理解|不明白|不会|不懂|不知道|卡在|卡住|没弄懂",
        "knowledge",
    ),
)


class Candidate(BaseModel):
    item_id: UUID = Field(default_factory=uuid4)
    title: str
    local_day: date | None
    duration_sec: int | None
    topic_ids: list[str]
    difficulty: str | None = None
    category: Category | None = None
    evidence: str
    position: str | None = None


def _number(value: str) -> Decimal:
    if value[0].isdigit():
        return Decimal(value)
    total = digit = 0
    for char in value:
        if char in "百十":
            total += (digit or 1) * (100 if char == "百" else 10)
            digit = 0
        else:
            digit = _DIGITS[char]
    return Decimal(total + digit)


def _duration(clause: str) -> int | None:
    if re.search(
        r"一共|总计|合计|约|大概|大致|估[计时算]|差不多|将近|接近|不到|超过|至少|至多|[≈~]|"
        rf"{_AMOUNT}\s*(?:到|至|或|、|[-—])\s*{_AMOUNT}",
        clause,
    ):
        return None
    if "实际" in clause:
        clause = clause.rsplit("实际", 1)[1]
    total = Decimal(0)
    units: set[str] = set()
    for match in _TIME.finditer(clause):
        if re.search(r"[一二两三四五六七八九]{2}", match[0]) or re.match(
            r"\s*(?:上下|左右|多)", clause[match.end() :]
        ):
            return None
        kind = match.lastgroup
        unit = kind if kind in ("s", "m") else "h"
        if unit in units:
            return None
        units.add(unit)
        if match["half_only"]:
            total += 1800
        elif unit == "h":
            total += _number(match["h"]) * 3600 + (
                1800 if match["half"] or match["mid_half"] else 0
            )
        else:
            total += _number(match[unit]) * (60 if unit == "m" else 1)
    return int(total) if units and 0 <= total <= 86400 and total == int(total) else None


def _classify(clause: str) -> Category | None:
    clause = _NO_ERROR.sub("", clause)
    for pattern, key in _HURDLES:
        if re.search(pattern, clause):
            return key
    return None


def _without_date(clause: str) -> str:
    # Do not mistake ISO date separators for a duration range, or a date for a subject.
    return _DAY_PREFIX.sub("", clause, count=1).lstrip(" :")


def _practice_error(activity: Candidate, clause: str) -> bool:
    clause = _NO_ERROR.sub("", clause)
    if _INCORRECT.fullmatch(clause):
        return True
    if _MISTAKE.search(clause):
        return not re.search(r"没|未|不|别", clause)
    # A short negative result can echo the attempted verb without repeating its object.
    failed = _FAILED.search(clause)
    if not failed or not re.search(r"试着|尝试|练", activity.evidence):
        return False
    return not failed["verb"] or failed["verb"] in activity.title


def _append_evidence(item: Candidate, clause: str, category: Category | None = None) -> None:
    # Keep the concrete cause for confirmation even if a later clause reports a symptom.
    item.evidence = f"{item.evidence},{clause}"[:300]
    if category and not item.difficulty:
        item.difficulty = clause[:600]
        item.category = category


def ability_hints(body: str) -> list[str]:
    """A claim about ability is an invitation to check evidence, never time or a level."""
    hints: list[str] = []
    sentences = re.split(r"[。!?;\n]+", normalize("NFKC", body))
    for n, sentence in enumerate(sentences):
        attempt: list[str] = []
        clauses = list(_clauses(sentence))
        for index, clause in enumerate(clauses):
            previous = clauses[index - 1] if index and not re.match(_NEXT, clause) else ""
            guided = _GUIDED.search(previous) and not _OTHER.search(_without_date(previous))
            if guided or _OTHER.search(_without_date(clause)) or _NO_HINT.search(clause):
                attempt.clear()
                continue
            # Only a bare duration may separate the work from its reported result.
            if len(attempt) == 1 and _TIME_ONLY.fullmatch(clause):
                attempt.append(clause)
                continue
            hint = None
            if attempt and _CORRECT.fullmatch(clause):
                hint = ",".join([*attempt, clause])
            elif _ABILITY.search(clause):
                hint = clause[:300]
            if hint and len(hint) <= 300:
                following = clauses[index + 1] if index + 1 < len(clauses) else ""
                # A qualification can follow a full stop. Never join a success across it.
                if not following and n + 1 < len(sentences):
                    following = sentences[n + 1].partition(",")[0].strip()
                new_action = re.match(_NEXT, following) and _ACTION.search(following)
                qualified = not _OTHER.search(_without_date(following)) and (
                    _LIMIT.search(following) or (_GUIDED.search(following) and not new_action)
                )
                if not qualified:
                    hints.append(hint)
            attempt.clear()
            if (
                _INDEPENDENT.search(clause)
                and (_ACTION.search(clause) or _TIMED_WORK.search(clause))
                and not _SKIP.search(clause)
            ):
                attempt.append(clause)
            if len(hints) == 20:
                return list(dict.fromkeys(hints))
    return list(dict.fromkeys(hints))


def local_candidates(db: Connection, body: str, day: date) -> list[Candidate]:
    topics = db.execute(
        text("""
        SELECT t.code,t.name FROM topics t JOIN learning_domains d ON d.code=t.domain_id
        WHERE t.active AND d.active ORDER BY length(t.name) DESC,t.code
    """)
    ).all()
    return extract_activities(body, day, [(t.code, t.name) for t in topics])


def _clauses(sentence: str) -> Iterator[str]:
    # Keep a conflicting second estimate with its activity, not the following one.
    body = re.sub(rf",\s*(?={_ALTERNATIVE}\s*(?:半|{_AMOUNT}))", "", sentence)
    resume = None
    # Explicit subject switches do not require a comma or two separate durations.
    for raw in re.split(rf",|(?=(?:{_NEXT})(?:我|{_PERSON}))", body):
        clause = raw.strip()
        if not clause:
            continue
        # “我” can switch the speaker, but alone cannot turn a plan into a fact.
        content = _without_date(clause)
        if resume and not resume.match(content):
            continue
        other = _OTHER.search(content)
        if other or re.search(_NOT_ATTEMPTED, clause):
            resume = _SELF
        elif _PLAN.search(clause) and "实际" not in clause:
            resume = _ACTUAL
        else:
            resume = None
        # Never detach a later verb from an instruction, negation or plan.
        if _SKIP.search(clause) or other or _NEVER_STUDIED.search(clause):
            yield clause
            continue
        # A conjunction alone cannot split one duration such as “一小时再加十分钟”.
        parts: list[str] = []
        timed = False
        for part in re.split(rf"(?={_NEXT})", clause):
            has_time = bool(_TIME.search(part))
            if timed and has_time and (_ACTION.search(part) or _TIMED_WORK.search(part)):
                yield "".join(parts).strip()
                parts.clear()
            timed = timed or has_time
            parts.append(part)
        yield "".join(parts).strip()


def activity_day(clause: str, day: date, previous: date | None) -> date | None:
    """Never convert an unresolved date into a claim about the journal day."""
    if prefix := _DAY_PREFIX.match(clause.strip()):
        if not prefix["full"]:
            return None
        year, month, number = map(int, re.findall(r"\d+", prefix["full"]))
        try:
            return date(year, month, number)
        except ValueError:
            return None
    if relative := re.search(r"刚才|[今昨前]天", clause):
        # A date attached to the material may say nothing about the study date.
        if clause[relative.end() :].startswith("的") or _ACTION.search(clause, 0, relative.start()):
            return None
        return day - timedelta(days={"昨天": 1, "前天": 2}.get(relative[0], 0))
    return previous


def extract_activities(body: str, day: date, topics: list[tuple[str, str]]) -> list[Candidate]:
    """Apply the same local rules to an ordered topic catalog, without storage or I/O."""
    result: list[Candidate] = []
    last_day: date | None = day
    previous: Candidate | None = None
    for sentence in re.split(r"[。!?;\n]+", normalize("NFKC", body)):
        current_day = last_day
        planned_study = False
        blocked = False
        single_time = sum(1 for _ in _TIME.finditer(sentence)) == 1
        for index, clause in enumerate(_clauses(sentence)):
            # A direct follow-up sentence can clarify a difficulty, never supply time.
            related, previous = previous, None
            adjacent = related if index else None
            follows_plan, planned_study = planned_study, False
            if _TIME_ONLY.fullmatch(clause):
                if blocked:
                    continue
                if adjacent is not None and adjacent.duration_sec is None:
                    # Consume a bare continuation just once. Don't turn two
                    # estimates, a negation or an approximation into measured time.
                    blocked = True
                    if single_time and not re.search(r"没|未|不曾", adjacent.evidence):
                        adjacent.duration_sec = _duration(clause)
                        _append_evidence(adjacent, clause)
                        previous = adjacent
                    continue

            # A leading date can cover two subjects within one sentence. A
            # planned date, unlike a shared date, does not describe actual work.
            plan = _PLAN.search(clause)
            if plan:
                current_day = day
            if _OTHER.search(_without_date(clause)):
                blocked = True
                if not plan and (
                    _DAY_PREFIX.match(clause) or clause.startswith(("今天", "昨天", "前天"))
                ):
                    current_day = activity_day(clause, day, current_day)
                continue
            if plan:
                planned_study = bool(_STUDY.search(clause) or _ACTION.search(clause))
                if "实际" in clause:
                    follows_plan, planned_study = planned_study, False
                    clause = "实际" + clause.rsplit("实际", 1)[1]
            # Inability after practice is not a denial that the practice took place.
            if adjacent and _LIMIT.fullmatch(clause):
                _append_evidence(adjacent, clause, "practice")
                previous = adjacent
                blocked = True
                continue
            blocked = bool(
                _SKIP.search(clause)
                or (_NEVER_STUDIED.search(clause) and _TIME.search(clause))
                or (_ABILITY.search(clause) and not _TIME.search(clause))
            )
            if blocked:
                continue
            current_day = activity_day(clause, day, current_day)
            category = _classify(clause)
            # These are local context checks. _duration also validates service evidence.
            content = _without_date(clause)
            seconds = None if _UNCERTAIN.search(content) else _duration(content)
            folded = clause.casefold()
            codes = [code for code, name in topics if name.casefold() in folded or code in clause][
                :8
            ]
            if related and (
                related.local_day != current_day
                or (codes and related.topic_ids and set(codes).isdisjoint(related.topic_ids))
                or re.match(r"另[一外]|其他", content)
            ):
                related = adjacent = None
            if adjacent and not _TIME.search(clause) and not category:
                if _practice_error(adjacent, clause):
                    category = "practice"
                elif _CORRECT.fullmatch(clause) or (
                    (_CONTEXT.search(clause) or _NO_ERROR.search(clause) or _GUIDED.search(clause))
                    and not _ACTION.search(clause)
                ):
                    _append_evidence(adjacent, clause)
                    previous = adjacent
                    blocked = True
                    continue
            position = re.search(
                r"第\s*[\d一二三四五六七八九十百]+\s*[页章节课]|(?:进度|位置|看到)\s*\d{1,3}:\d{2}(?::\d{2})?",
                clause,
            )
            if (
                category
                and not _TIME.search(clause)
                and not re.search(r"做了|看了|完成|练了|读了|学了", clause)
                and not (re.match(_NEXT, clause) and _ACTION.search(clause))
            ):
                if related:
                    _append_evidence(related, clause, category)
                    previous = related
                    blocked = True
                continue
            # Spending time alone does not identify a learning activity.
            action = (
                _ACTION.search(clause)
                or (_TIME.search(clause) and _TIMED_WORK.search(clause))
                or (
                    seconds is not None
                    and (_STUDY.search(clause) or (follows_plan and "实际" in clause))
                )
            )
            if not action and not (seconds is not None and re.search(r"用时|花了?", clause)):
                if related and position:
                    related.position = position.group()
                continue
            if not action and not codes:
                continue
            result.append(
                Candidate(
                    title=clause[:200],
                    local_day=current_day,
                    duration_sec=seconds,
                    topic_ids=codes,
                    difficulty=clause[:600] if category else None,
                    category=category,
                    evidence=clause[:300],
                    position=position.group() if position else None,
                )
            )
            # A date attached only to someone else's activity or a plan expires
            # at the sentence boundary. Keep the last personal day for follow-ups.
            last_day = current_day
            previous = result[-1]
            if len(result) == 100:
                return result
    return result
