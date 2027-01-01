from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.config import GoalProvider, Settings


def active_goal_provider(request: Request) -> GoalProvider | None:
    """A deployment change invalidates old suggestions until the service is restarted."""
    config: GoalProvider | None = request.app.state.goal_provider
    settings: Settings = request.app.state.settings
    if config and settings.environment == "demo":
        try:
            if settings.goal_provider() != config:
                return None
        except ValueError:
            return None
    return config


class Result[T](BaseModel):
    data: T
    trace_id: str


class Problem(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        retry_after: int | None = None,
        *,
        details: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.details = details


def transaction(request: Request) -> Iterator[Connection]:
    engine: Engine = request.app.state.engine
    with engine.begin() as connection:
        yield connection


Database = Annotated[Connection, Depends(transaction, scope="function")]
