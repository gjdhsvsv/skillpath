"""Review an entire public catalog change before publishing it in one transaction."""

from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from app.accounts import audit
from app.auth import Admin, lock_current
from app.catalog import Code, Topic
from app.http import Database, Problem, Result
from app.writes import begin_write, fingerprint

router = APIRouter(prefix="/admin/knowledge")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT UPDATE(version,group_minimum) ON catalog_revision TO skillpath_app;
        GRANT INSERT,UPDATE(title,active) ON learning_domains TO skillpath_app;
        GRANT INSERT,UPDATE(name,description,minutes,difficulty,active,merged_into) ON topics TO skillpath_app;
        GRANT INSERT,DELETE ON topic_edges TO skillpath_app;
    """)
    )


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Domain(Input):
    code: Code
    title: Label
    active: bool = True


class Entry(Topic):
    domain_id: Code
    active: bool = True
    name: Label
    description: str = Field(min_length=1, max_length=1200)
    minutes: int = Field(strict=True, ge=1, le=1440)


class Link(Input):
    source: Code
    target: Code
    kind: Literal["required", "related", "shared", "contains"]
    remove: bool = False


class Merge(Input):
    source: Code
    target: Code


class Batch(Input):
    version: int = Field(ge=1, strict=True)
    domains: list[Domain] = Field(default_factory=list, max_length=50)
    topics: list[Entry] = Field(default_factory=list, max_length=500)
    edges: list[Link] = Field(default_factory=list, max_length=2000)
    merges: list[Merge] = Field(default_factory=list, max_length=100)
    group_minimum: int | None = Field(default=None, ge=5, le=100000, strict=True)


class Publish(Input):
    batch: Batch
    input_revision: str = Field(min_length=64, max_length=64)


def _catalog(db: Connection, *, lock: bool = False) -> dict:
    cfg = db.execute(
        text("SELECT version,group_minimum FROM catalog_revision" + (" FOR UPDATE" if lock else ""))
    ).one()

    def rows(sql: str):
        return [dict(row) for row in db.execute(text(sql)).mappings()]

    return {
        "version": cfg.version,
        "group_minimum": cfg.group_minimum,
        "domains": rows("SELECT code,title,active FROM learning_domains ORDER BY code"),
        "topics": rows("""SELECT code,name,description,minutes,difficulty,domain_id,active,merged_into
                         FROM topics ORDER BY code"""),
        "edges": rows("""SELECT from_code AS source,to_code AS target,kind FROM topic_edges
                        ORDER BY from_code,to_code,kind"""),
    }


def invalid(group: str, n: int, reason: str) -> Problem:
    return Problem(422, "INVALID_REFERENCE", f"{group}第 {n} 行，{reason}")


def _review(
    db: Connection, body: Batch, *, lock: bool = False
) -> tuple[dict, set[tuple[str, str, str]]]:
    current = _catalog(db, lock=lock)
    if body.version != current["version"]:
        raise Problem(409, "VERSION_MISMATCH", "公共知识库已经更新，请读取新版本后重新核对。")
    if not any(
        (
            body.topics,
            body.domains,
            body.edges,
            body.merges,
            "group_minimum" in body.model_fields_set,
        )
    ):
        raise Problem(422, "VALIDATION_FAILED", "请至少提供一项修改。")
    domains = {d["code"]: d for d in current["domains"]}
    topics = {t["code"]: t for t in current["topics"]}
    edges = {(e["source"], e["target"], e["kind"]) for e in current["edges"]}
    for group, items in (("领域", body.domains), ("知识点", body.topics)):
        seen: set[str] = set()
        for n, item in enumerate(items, 1):
            if item.code in seen:
                raise invalid(group, n, "编号重复。")
            seen.add(item.code)
    for d in body.domains:
        if d.code == "python" and not d.active:
            raise Problem(422, "INVALID_REFERENCE", "当前预设依赖 Python 领域，请保留该领域。")
        domains[d.code] = d.model_dump()
    for n, topic in enumerate(body.topics, 1):
        old = topics.get(topic.code)
        if old and (old["domain_id"] != topic.domain_id or old.get("merged_into")):
            raise invalid("知识点", n, "不能改变已有领域或覆盖已合并的编号。")
        if topic.domain_id not in domains or (
            topic.active and not domains[topic.domain_id]["active"]
        ):
            raise invalid("知识点", n, "领域不存在或已停用。")
        topics[topic.code] = topic.model_dump()

    def active(code: str):
        return (
            code in topics
            and topics[code]["active"]
            and domains[topics[code]["domain_id"]]["active"]
        )

    for n, edge in enumerate(body.edges, 1):
        a, b = edge.source, edge.target
        if edge.remove:
            if (a, b, edge.kind) not in edges:
                raise invalid("关系", n, "待移除的关系不存在。")
            edges.remove((a, b, edge.kind))
        else:
            if a == b or not active(a) or not active(b):
                raise invalid("关系", n, "起点和终点应是不同且有效的知识点。")
            if edge.kind == "required" and topics[a]["domain_id"] != topics[b]["domain_id"]:
                raise invalid("关系", n, "必要前置须在同一领域内。跨领域可使用相关或共享关系。")
            edges.add((a, b, edge.kind))
    targets: set[str] = set()
    for n, merge in enumerate(body.merges, 1):
        a, b = merge.source, merge.target
        if (
            a == b
            or a in targets
            or not active(a)
            or not active(b)
            or topics[a]["domain_id"] != topics[b]["domain_id"]
        ):
            raise invalid("合并", n, "请选择同领域的两个有效知识点，不允许连锁合并。")
        if any(t.get("merged_into") == a for t in topics.values()):
            raise invalid("合并", n, "此知识点已有历史别名，请保留原目标。")
        targets.add(b)
        topics[a].update(active=False, merged_into=b)
        edges = {
            (b if left == a else left, b if right == a else right, k)
            for left, right, k in edges
            if {left, right} != {a, b}
        }
    # The same validation runs under the catalog lock when publishing.
    protected = db.scalars(
        text("""
        SELECT DISTINCT jsonb_array_elements_text(stage->'topics')
        FROM goal_templates CROSS JOIN LATERAL jsonb_array_elements(stages) AS stage
    """)
    )
    blocked = sorted(code for code in protected if not active(code))
    if blocked:
        raise Problem(
            422,
            "INVALID_REFERENCE",
            "预设路线仍使用这些知识点，请保留原编号：" + "、".join(blocked),
        )
    for code, t in topics.items():
        if not t["active"] and any(
            x == code and kind == "required" and active(y) for x, y, kind in edges
        ):
            raise Problem(422, "INVALID_REFERENCE", f"请先移除或替换 {code} 的有效前置关系。")
    for kind in ("required", "contains"):
        graph: TopologicalSorter[str] = TopologicalSorter()
        for a, b, k in sorted(edges):
            if kind == k:
                graph.add(b, a)
        try:
            graph.prepare()
        except CycleError as exc:
            cycle = " → ".join(exc.args[1])
            raise Problem(422, "DEPENDENCY_CYCLE", "关系成环，冲突路径为 " + cycle) from None
    if any(not active(a) and active(b) and k == "required" for a, b, k in edges):
        raise Problem(422, "INVALID_REFERENCE", "在用的前置知识不能随领域一起停用。")
    minimum = (
        body.group_minimum if "group_minimum" in body.model_fields_set else current["group_minimum"]
    )
    review = {
        "domains": len(body.domains),
        "topics": len(body.topics),
        "merges": len(body.merges),
        "edges": len(edges),
        "group_minimum": minimum,
        "input_revision": fingerprint([current, body.model_dump(exclude_unset=True)]),
        "warnings": (
            ["被合并或停用知识点的历史记录保留。新路线只使用有效知识点，相关材料需核对映射。"]
            if body.merges or any(not t.active for t in body.topics)
            else []
        ),
    }
    return review, edges


@router.get("")
def catalog(request: Request, current: Admin, db: Database) -> Result[dict]:
    return Result(data=_catalog(db), trace_id=request.state.trace_id)


@router.post("/previews")
def preview(body: Batch, request: Request, current: Admin, db: Database) -> Result[dict]:
    review, _ = _review(db, body)
    return Result(data=review, trace_id=request.state.trace_id)


@router.post("/decisions")
def publish(
    body: Publish, request: Request, response: Response, current: Admin, db: Database
) -> Result[dict]:
    lock_current(db, request, current)
    write = begin_write(request, response, db, current.user_id, body)
    if not write.replay:
        batch = body.batch
        result, edges = _review(db, batch, lock=True)
        if result["input_revision"] != body.input_revision:
            raise Problem(409, "PLAN_STALE", "候选已修改，请重新预览。")
        if batch.domains:
            db.execute(
                text("""
                INSERT INTO learning_domains(code,title,active) VALUES(:code,:title,:active)
                ON CONFLICT(code) DO UPDATE SET title=EXCLUDED.title,active=EXCLUDED.active
            """),
                [d.model_dump() for d in batch.domains],
            )
        if batch.topics:
            db.execute(
                text("""
                INSERT INTO topics(code,name,description,minutes,difficulty,domain_id,active)
                VALUES (:code,:name,:description,:minutes,:difficulty,:domain_id,:active)
                ON CONFLICT(code) DO UPDATE SET name=EXCLUDED.name,description=EXCLUDED.description,
                    minutes=EXCLUDED.minutes,difficulty=EXCLUDED.difficulty,active=EXCLUDED.active
            """),
                [t.model_dump() for t in batch.topics],
            )
        if batch.merges:
            db.execute(
                text("UPDATE topics SET merged_into=:target,active=false WHERE code=:source"),
                [m.model_dump() for m in batch.merges],
            )
        if batch.edges or batch.merges:
            previous = set(
                db.execute(text("SELECT from_code,to_code,kind FROM topic_edges")).tuples()
            )
            for diff, sql in [
                (
                    previous - edges,
                    "DELETE FROM topic_edges WHERE from_code=:a AND to_code=:b AND kind=:k",
                ),
                (
                    edges - previous,
                    "INSERT INTO topic_edges(from_code,to_code,kind) VALUES (:a,:b,:k)",
                ),
            ]:
                if diff:
                    db.execute(text(sql), [{"a": a, "b": b, "k": k} for a, b, k in diff])
        db.execute(
            text("UPDATE catalog_revision SET version=version+1,group_minimum=:minimum"),
            {"minimum": result["group_minimum"]},
        )
        audit(db, request, current.user_id, "knowledge_published")
        write.remember(str(batch.version + 1))
    return Result(data=_catalog(db), trace_id=request.state.trace_id)
