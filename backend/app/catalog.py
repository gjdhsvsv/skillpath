"""Validate the small, flat, single-domain content pack before opening a database."""

import json
from datetime import date
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, model_validator

from app.config import ROOT

PACK = ROOT / "data/seed/python"
PYTHON_V1 = ROOT / "data/seed/python-v1"
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9.-]{0,63}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Source = Annotated[str, StringConstraints(pattern=r"^https://[^/\s]+/\S+$")]


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Topic(Entry):
    code: Code
    name: Label
    description: Label
    minutes: PositiveInt
    difficulty: int = Field(ge=1, le=5)


class Edge(Entry):
    from_code: Code
    to_code: Code
    kind: Literal["required"]


class Resource(Entry):
    code: Code
    title: Label
    kind: Literal["tutorial", "reference"]
    url: Source
    language: Literal["zh-CN", "en"]
    cost: Literal[0]
    currency: Literal["CNY"]
    checked_on: date
    status: Literal["preview"]


class Item(Entry):
    code: Code
    resource_code: Code
    title: Label
    position: PositiveInt
    minutes: PositiveInt
    device: Literal["computer", "any"]
    url: Source


class Mapping(Entry):
    item_code: Code
    topic_code: Code
    coverage: Literal["concept", "practice"]
    guidance: Label


class Stage(Entry):
    title: Label
    topics: list[Code] = Field(min_length=1)
    milestone: Label


class Template(Entry):
    code: Code
    title: Label
    criteria: Label
    stages: list[Stage] = Field(min_length=1)


def unique[T](values: list[T], name: str) -> set[T]:
    if len(values) != len(set(values)):
        raise ValueError(f"{name} 含有重复项。")
    return set(values)


class ContentPack(Entry):
    version: Code
    topics: list[Topic] = Field(min_length=1)
    dependencies: list[Edge]
    resources: list[Resource] = Field(min_length=1)
    items: list[Item] = Field(min_length=1)
    mappings: list[Mapping] = Field(min_length=1)
    goals: list[Template] = Field(min_length=1)

    @classmethod
    def load(cls, path: Path = PACK) -> Self:
        def read(name: str):
            return json.loads((path / f"{name}.json").read_text(encoding="utf-8"))

        return cls(
            version=(path / "version.txt").read_text(encoding="utf-8").strip(),
            topics=read("topics"),
            dependencies=read("dependencies"),
            resources=read("resources"),
            items=read("resource-items"),
            mappings=read("mappings"),
            goals=read("goals"),
        )


class Catalog(ContentPack):
    """A complete graph. Additions can reference prerequisites from the original pack."""

    def additions(self, path: Path = PYTHON_V1) -> ContentPack:
        extra = ContentPack.load(path)
        # A new, separately reviewed package cannot extend a previously reviewed resource.
        resources = {r.code for r in extra.resources}
        items = {i.code for i in extra.items}
        if any(i.resource_code not in resources for i in extra.items) or any(
            m.item_code not in items for m in extra.mappings
        ):
            raise ValueError("新章节与映射必须来自本次新增的资料。")
        merged = {
            name: [*getattr(self, name), *getattr(extra, name)]
            for name in ContentPack.model_fields
            if name != "version"
        }
        Catalog.model_validate({"version": extra.version, **merged})
        return extra

    @model_validator(mode="after")
    def check_references(self) -> Self:
        topics = unique([t.code for t in self.topics], "知识点")
        items = unique([i.code for i in self.items], "章节")
        unique([r.code for r in self.resources], "资源")
        unique([g.code for g in self.goals], "目标模板")
        unique([(i.resource_code, i.position) for i in self.items], "章节位置")
        unique([(m.item_code, m.topic_code) for m in self.mappings], "知识覆盖")
        unique([(e.from_code, e.to_code) for e in self.dependencies], "前置关系")
        graph: TopologicalSorter[str] = TopologicalSorter()
        for edge in self.dependencies:
            if {edge.from_code, edge.to_code} - topics:
                raise ValueError(f"未知前置知识 {edge.from_code} → {edge.to_code}")
            graph.add(edge.to_code, edge.from_code)
        try:
            graph.prepare()
        except CycleError as error:
            raise ValueError(f"前置关系成环 {error.args[1]}") from error

        hosts = {r.code: urlsplit(r.url).netloc for r in self.resources}
        for item in self.items:
            if hosts.get(item.resource_code) != urlsplit(item.url).netloc:
                raise ValueError(f"章节来源不匹配 {item.code}")
        covered = set()
        for link in self.mappings:
            if link.item_code not in items or link.topic_code not in topics:
                raise ValueError(f"未知章节或知识点 {link.item_code} → {link.topic_code}")
            covered.add(link.topic_code)
        for goal in self.goals:
            order = [code for stage in goal.stages for code in stage.topics]
            missing = unique(order, goal.code) - covered
            if missing:
                raise ValueError(f"缺少材料 {sorted(missing)}")
            for edge in self.dependencies:
                if edge.to_code in order and (
                    edge.from_code not in order
                    or order.index(edge.from_code) > order.index(edge.to_code)
                ):
                    raise ValueError(f"目标前置顺序不符 {edge.from_code} → {edge.to_code}")
        return self
