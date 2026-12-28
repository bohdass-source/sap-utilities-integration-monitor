from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse

from app.api.db import DbSession
from app.api.schemas import ErrorOut, IngestOut
from app.auth.principal import service_source
from app.core.clock import workspace_now
from app.core.logging import trace_id_var
from app.domain.errors import Forbidden
from app.domain.events import EventIn
from app.persistence.models import Source, Workspace
from app.services.ingestion import Delivery, IngestResult, ingest

router = APIRouter(tags=["Ereigniseingang"])


@router.post(
    "/events",
    status_code=202,
    responses={
        200: {"model": IngestOut, "description": "Wiederholte Zustellung mit gleichem Inhalt"},
        409: {"model": ErrorOut, "description": "Gleiche Ereignis-ID mit anderem Inhalt, Quarantäne"},
        422: {
            "model": ErrorOut,
            "description": "Ungültige Form. Ein fachlicher Fehler im Ereignis ist dagegen gültig.",
        },
    },
)
async def receive_event(
    event: EventIn,
    response: Response,
    session: DbSession,
    source: Annotated[Source, Depends(service_source)],
) -> IngestOut:
    if event.source_id != source.source_key:
        raise Forbidden("Die source_id gehört nicht zu diesem Dienstschlüssel.")
    workspace = await session.get_one(Workspace, source.workspace_id)
    [result] = await ingest(session, workspace, source, [Delivery(event)])
    source.last_attempt_at = source.last_success_at = workspace_now(workspace)
    if result is IngestResult.CONFLICT:
        # Returned, not raised: the quarantine entry has to be committed.
        return JSONResponse(  # type: ignore[return-value]
            status_code=409,
            content={
                "error": {
                    "code": "EVENT_CONFLICT",
                    "message_de": "Unter dieser Ereignis-ID ist bereits ein anderer Inhalt gespeichert.",
                    "trace_id": trace_id_var.get(),
                    "details": {},
                }
            },
        )
    if result is IngestResult.DUPLICATE:
        response.status_code = 200
        return IngestOut(result="DUPLICATE", event_id=event.event_id)
    return IngestOut(result="ACCEPTED", event_id=event.event_id)


@router.post("/events/heartbeat", status_code=204)
async def heartbeat(session: DbSession, source: Annotated[Source, Depends(service_source)]) -> Response:
    """Everything that happened so far has been sent.

    Without events nobody can tell a quiet sender from a broken one. A deadline is judged only while the
    source has reported within the last five minutes, by an event or by this call.
    """
    workspace = await session.get_one(Workspace, source.workspace_id)
    source.last_attempt_at = source.last_success_at = workspace_now(workspace)
    return Response(status_code=204)
