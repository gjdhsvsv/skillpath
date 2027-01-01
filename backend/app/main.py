import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from app import (
    accounts,
    activity_v2,
    advice,
    analyses,
    auth,
    browsing,
    case_cards,
    chart_trial,
    difficulties,
    discovery,
    discovery_intent,
    drafts,
    fragment_activities,
    goal_management,
    goals,
    history_search,
    history_summary,
    history_timeline,
    journals,
    knowledge,
    knowledge_admin,
    learning_history,
    lessons,
    library,
    material_feedback,
    plans,
    practice,
    privacy,
    records,
    reuse,
    review_jobs,
    route_v2,
    routes,
    services,
    study_sessions,
    task_edits,
    workspace,
)
from app.config import Settings
from app.http import Problem
from app.model_access import key_loader

logger = logging.getLogger("skillpath")


def failure(request: Request, error: Problem) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content={
            "error": {
                "code": error.code,
                "message": error.message,
                "retryable": error.retry_after is not None or error.code == "SERVICE_UNAVAILABLE",
                **({"details": error.details} if error.details else {}),
            },
            "trace_id": request.state.trace_id,
        },
        headers={"Retry-After": str(error.retry_after)} if error.retry_after else {},
    )


def create_app(settings: Settings) -> FastAPI:
    engine = settings.engine(web=True)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        engine.dispose()

    production = settings.environment == "prod"
    api = FastAPI(
        title="SkillPath",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if production else "/api/v1/docs",
        redoc_url=None,
        openapi_url=None if production else "/api/v1/openapi.json",
    )
    api.state.settings = settings
    api.state.engine = engine
    api.state.cookie = settings.cookie_name
    api.state.login_limit = auth.LoginLimit()
    try:
        api.state.goal_provider = settings.goal_provider()
    except ValueError:
        logger.warning("Invalid goal provider configuration. Using local previews only.")
        api.state.goal_provider = None
    api.state.goal_parser = analyses.configured_parser(settings, api.state.goal_provider)
    api.state.review_enabled = (
        key_loader(settings, api.state.goal_provider, "SP_DIFFICULTY_AI") is not None
    )
    api.include_router(review_jobs.router, prefix="/api/v1")
    api.include_router(activity_v2.router, prefix="/api/v2")
    api.include_router(route_v2.router, prefix="/api/v2")
    api.include_router(knowledge.s1_router, prefix="/api/v2")
    api.include_router(learning_history.router, prefix="/api/v2")
    api.include_router(lessons.router, prefix="/api/v2")
    api.include_router(reuse.router, prefix="/api/v2")
    api.include_router(history_timeline.router, prefix="/api/v2")
    api.include_router(advice.router, prefix="/api/v2")
    api.include_router(chart_trial.router, prefix="/api/v2")
    api.include_router(case_cards.router, prefix="/api/v2")
    api.include_router(history_search.router, prefix="/api/v2")
    api.include_router(history_summary.router, prefix="/api/v2")
    api.include_router(practice.router, prefix="/api/v2")
    api.include_router(fragment_activities.router, prefix="/api/v2")
    api.include_router(discovery.router, prefix="/api/v2")
    api.include_router(discovery_intent.router, prefix="/api/v2")
    api.include_router(browsing.router, prefix="/api/v2")
    api.include_router(material_feedback.router, prefix="/api/v2")
    for module in (
        auth,
        accounts,
        workspace,
        goal_management,
        knowledge,
        knowledge_admin,
        journals,
        services,
        library,
        task_edits,
        drafts,
        goals,
        routes,
        analyses,
        plans,
        privacy,
        study_sessions,
        records,
        difficulties,
    ):
        api.include_router(module.router, prefix="/api/v1")

    @api.middleware("http")
    async def trace(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request.state.trace_id = uuid4().hex
        try:
            response = await call_next(request)
        except SQLAlchemyError as error:
            logger.error("Database error %s %s", request.state.trace_id, type(error).__name__)
            response = failure(
                request, Problem(503, "SERVICE_UNAVAILABLE", "数据库暂不可用，请稍后重试。")
            )
        except Exception as error:
            logger.error("Request error %s %s", request.state.trace_id, type(error).__name__)
            response = failure(request, Problem(500, "INTERNAL_ERROR", "处理失败，请稍后重试。"))
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request.state.trace_id
        return response

    @api.exception_handler(Problem)
    async def problem(request: Request, error: Problem) -> JSONResponse:
        return failure(request, error)

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, _: RequestValidationError) -> JSONResponse:
        return failure(request, Problem(422, "VALIDATION_FAILED", "请检查输入内容。"))

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        if error.status_code == 404:
            return failure(request, Problem(404, "NOT_FOUND", "没有找到请求的内容。"))
        return failure(request, Problem(error.status_code, "INVALID_REQUEST", "请检查请求格式。"))

    return api


app = create_app(Settings.load())
