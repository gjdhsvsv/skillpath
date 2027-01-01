"""Bounded local catalog inputs. URLs are validated as text and never fetched."""

import ipaddress
import re
from decimal import Decimal
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)


def safe_url(value: str) -> str:
    """Accept ordinary HTTP links only. No credentials, local hosts or parser ambiguities."""
    if len(value) > 2048 or any(not c.isprintable() or c.isspace() or c == "\\" for c in value):
        raise ValueError("请填写有效的网址。")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if (
        parsed.scheme not in {"https", "http"}
        or parsed.username is not None
        or not host
        or parsed.port == 0
        or parsed.netloc.endswith(":")
        or (
            "[" in parsed.netloc
            and not re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", parsed.netloc)
        )
        or "%" in parsed.netloc
        or re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)", value, re.I)
    ):
        raise ValueError("请使用不含登录信息的 http 或 https 网址。")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        labels = host.rstrip(".").lower().split(".")
        if (
            len(labels) < 2
            or len(host) > 253
            or labels[-1] in {"localhost", "local", "internal"}
            or not re.fullmatch(r"[a-z][a-z0-9-]+", labels[-1])
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels)
        ):
            raise ValueError("请检查材料域名。") from None
    else:
        if not address.is_global or address.is_multicast:
            raise ValueError("不支持本机或内网地址。")
    return value


Url = Annotated[str, AfterValidator(safe_url)]
Kind = Literal["course", "video", "book", "document", "project", "tutorial", "reference"]
Label = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Minutes = Annotated[int, Field(strict=True, ge=1, le=100000)]
Version = Annotated[int, Field(strict=True, ge=1)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    @field_validator("*")
    @classmethod
    def valid_text(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("内容含无效字符。")
        return value


class Metadata(Input):
    source: Label | None = None
    author: Label | None = None
    audience: Label | None = None
    language: str | None = Field(default=None, min_length=1, max_length=32)
    difficulty: int | None = Field(default=None, ge=1, le=5, strict=True)
    cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    minutes: Minutes | None = None


class Mapping(Input):
    topic_id: Code
    coverage: Literal["concept", "practice"]
    guidance: str = Field(min_length=1, max_length=600)


class Item(Input):
    id: Code | None = None
    title: Label
    location: Label | None = None
    minutes: Minutes | None = None
    device: Literal["any", "computer"] = "any"
    url: Url | None = None
    topics: list[Mapping] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def unique_topics(self) -> Self:
        if len(self.topics) != len({m.topic_id for m in self.topics}):
            raise ValueError("同一章节不能重复关联知识点。")
        return self


class Material(Input):
    title: Label
    kind: Kind
    url: Url | None = None
    metadata: Metadata = Field(default_factory=Metadata)
    items: list[Item] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def check_material(self) -> Self:
        ids = [item.id for item in self.items if item.id]
        if len(set(ids)) != len(ids):
            raise ValueError("章节标识不能重复。")
        if self.metadata.cost and not self.metadata.currency:
            raise ValueError("收费资料需要标明币种。")
        if not self.items:
            self.items = [Item(title=self.title, minutes=self.metadata.minutes)]
        return self

    def links(self) -> tuple[str | None, ...]:
        return (self.url, *(item.url for item in self.items))


class Personal(Material):
    goal_ids: list[UUID] = Field(default_factory=list, max_length=100)
    verified: bool = Field(default=False, strict=True)


class Edit(Input):
    title: Label | None = None
    kind: Kind | None = None
    url: Url | None = None
    metadata: Metadata | None = None
    items: list[Item] | None = Field(default=None, max_length=200)
    goal_ids: list[UUID] | None = Field(default=None, max_length=100)
    verified: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set - {"url"}
        ):
            raise ValueError("请明确要修改的内容。")
        return self


class Bookmark(Input):
    position: str = Field(max_length=240)


class Deletion(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    current_password: SecretStr = Field(min_length=1, max_length=256)
    version: Version
    confirm: bool = Field(strict=True)


class Proposal(Input):
    operation: Literal["create", "update", "withdraw"]
    target_id: Code | None = None
    base_version: Version | None = None
    items: list[Material] = Field(default_factory=list, max_length=25)

    @model_validator(mode="after")
    def operation_size(self) -> Self:
        if self.operation == "create":
            if not self.items or self.target_id is not None or self.base_version is not None:
                raise ValueError("新建审核单请提供一至二十五份材料。")
        elif (
            not self.target_id
            or not self.base_version
            or len(self.items) != int(self.operation == "update")
        ):
            raise ValueError("修改或下架需指明公共材料和基准版本。")
        return self


class Correction(Input):
    items: list[Material] = Field(min_length=1, max_length=25)


class Decision(Input):
    version: Version
    decision: Literal["publish", "reject"]
    reason: str | None = Field(default=None, max_length=400)
