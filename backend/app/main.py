import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select, text
from starlette.exceptions import HTTPException

from app import __version__
from app.api import admin, demo, events, incidents, monitoring, reports, session, stream
from app.api.schemas import ErrorOut
from app.core import metrics
from app.core.config import ROOT, get_settings
from app.core.logging import log, setup_logging, trace_id_var
from app.domain.enums import ACTIVE_INCIDENT_STATUSES
from app.domain.errors import AppError
from app.persistence.db import dispose_engine, transaction
from app.persistence.models import Incident, Job, Source

logger = logging.getLogger(__name__)
MAX_BODY = 64 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging(get_settings().log_level)
    log(logger, "api.started", version=__version__, demo_mode=get_settings().demo_mode)
    yield
    await dispose_engine()


def _error(status: int, code: str, message: str, details: dict[str, object] | None = None) -> JSONResponse:
    content = {"code": code, "message_de": message, "trace_id": trace_id_var.get(), "details": details or {}}
    return JSONResponse({"error": content}, status_code=status)


async def _app_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, AppError)
    return _error(error.status_code, error.code, error.message_de, error.details)


async def _invalid(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    # Only positions and error types: the rejected values may contain personal data.
    fields = [{"field": ".".join(str(p) for p in e["loc"]), "type": e["type"]} for e in error.errors()]
    return _error(422, "INVALID_REQUEST", "Die Anfrage enthält ungültige Angaben.", {"fields": fields})


async def _http_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    if error.status_code == 404:
        return _error(404, "NOT_FOUND", "Diese Adresse gibt es nicht.")
    return _error(error.status_code, "HTTP_ERROR", "Die Anfrage konnte nicht verarbeitet werden.")


async def _observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    trace_id = uuid.uuid4().hex[:16]
    token = trace_id_var.set(trace_id)
    started = time.perf_counter()
    try:
        if "transfer-encoding" in request.headers:
            return _error(411, "LENGTH_REQUIRED", "Die Größe der Anfrage muss angegeben sein.")
        length = request.headers.get("content-length", "0")
        if request.method in ("POST", "PATCH", "PUT") and (not length.isdigit() or int(length) > MAX_BODY):
            return _error(413, "BODY_TOO_LARGE", "Die Anfrage ist zu groß.")
        if "\x00" in request.scope["path"] or b"%00" in request.scope["query_string"]:
            return _error(400, "INVALID_CHARACTER", "Die Anfrage enthält ein ungültiges Zeichen.")
        try:
            response = await call_next(request)
        except Exception:
            # Handled here and not by an exception handler, which would run without the trace id.
            logger.exception("http.unhandled")
            response = _error(500, "INTERNAL_ERROR", "Es ist ein unerwarteter Fehler aufgetreten.")
        response.headers["X-Trace-Id"] = trace_id
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        duration = time.perf_counter() - started
        metrics.HTTP_SECONDS.labels(request.method, path, str(response.status_code)).observe(duration)
        if path not in ("/health", "/ready", "/metrics"):
            log(
                logger,
                "http.request",
                method=request.method,
                route=path,
                status=response.status_code,
                duration_ms=round(duration * 1000),
            )
        return response
    finally:
        trace_id_var.reset(token)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="SAP Utilities Integration Monitor",
        version=__version__,
        description=(
            "Independent portfolio application. All codes, formats and time limits belong to a local "
            "simulator. No conformity with GPKE, WiM, EDIFACT, AS4 or a SAP release is claimed."
        ),
        lifespan=lifespan,
        responses={"4XX": {"model": ErrorOut}},
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(HTTPException, _http_error)
    app.middleware("http")(_observe)
    routers = [session, events, monitoring, incidents, reports, admin, stream]
    if settings.demo_mode:
        routers.append(demo)
    for module in routers:
        app.include_router(module.router, prefix="/api/v1")
    app.get("/health", tags=["Betrieb"])(health)
    app.get(
        "/ready",
        tags=["Betrieb"],
        responses={503: {"description": "Datenbank nicht erreichbar oder Migration ausstehend"}},
    )(ready)
    app.get("/metrics", tags=["Betrieb"], include_in_schema=False)(prometheus)
    return app


async def health() -> dict[str, str]:
    return {"status": "ok"}


async def ready() -> JSONResponse:
    """Ready means: database reachable and schema at the newest migration."""
    config = Config()
    config.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    head = ScriptDirectory.from_config(config).get_current_head()
    try:
        async with transaction() as db:
            current = await db.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception:
        return JSONResponse({"status": "unavailable", "database": False}, status_code=503)
    ok = current == head
    return JSONResponse(
        {"status": "ready" if ok else "migration_required", "schema": current}, 200 if ok else 503
    )


async def prometheus() -> Response:
    async with transaction() as db:
        for state in ("PENDING", "LEASED", "DEAD"):
            number = await db.scalar(select(func.count()).select_from(Job).where(Job.status == state))
            metrics.QUEUE_DEPTH.labels(state).set(number or 0)
        age = await db.scalar(
            select(func.extract("epoch", func.now() - func.min(Job.run_at))).where(
                Job.status == "PENDING", Job.run_at <= func.now()
            )
        )
        metrics.OLDEST_JOB.set(float(age or 0))
        metrics.ACTIVE_INCIDENTS.clear()
        for priority, number in await db.execute(
            select(Incident.priority, func.count())
            .where(Incident.status.in_(ACTIVE_INCIDENT_STATUSES))
            .group_by(Incident.priority)
        ):
            metrics.ACTIVE_INCIDENTS.labels(priority).set(number)
        paused = select(func.count()).select_from(Source).where(Source.collection_state == "PAUSED")
        metrics.PAUSED_SOURCES.set(await db.scalar(paused) or 0)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app = create_app()
