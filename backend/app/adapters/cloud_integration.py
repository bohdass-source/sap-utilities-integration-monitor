"""Read-only reader for SAP Cloud Integration Message Processing Logs (OData V2).

Built from the public documentation listed in docs/sources.md and tested against recorded-style fixtures,
never against a real tenant. The log holds technical metadata only: no MaLo-ID, no business reply, no HTTP
status of the partner. Those fields stay empty instead of being guessed. See docs/source-mapping.md.
"""

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx

from app.adapters.base import Capabilities, FetchError, Page, RawItem, get_json
from app.core.config import get_settings
from app.domain.enums import TechnicalStatus

RESOURCE = "MessageProcessingLogs"
FIELDS = "MessageGuid,CorrelationId,IntegrationFlowName,Status,LogStart,LogEnd"
STEP = "CPI_MESSAGE"
OVERLAP_MS = 15 * 60 * 1000
# These can still change; the log itself is not told to us again, so the reader has to ask.
UNFINISHED = (TechnicalStatus.PROCESSING, TechnicalStatus.RETRY, TechnicalStatus.ABANDONED)
FOLLOW_UP = "follow-up"
_DATE = re.compile(r"^/Date\((-?\d+)(?:[+-]\d{4})?\)/$")
_GUID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9._:#/-]{1,120}$")


def cloud_integration_client() -> httpx.AsyncClient:
    settings = get_settings()
    return httpx.AsyncClient(
        base_url=settings.cpi_base_url.rstrip("/") + "/",
        headers={
            "Authorization": f"Bearer {settings.cpi_bearer_token.get_secret_value()}",
            "Accept": "application/json",
        },
        timeout=settings.collect_timeout_seconds,
    )


class CloudIntegrationLogReader:
    """Finds messages by their start time, which never changes, so pages stay stable while new ones arrive.

    ``unfinished`` holds the messages whose last known status is not final. They are read again one by one,
    because their start time may lie far before the overlap window.
    """

    def __init__(self, client: httpx.AsyncClient, source_key: str, unfinished: list[str]) -> None:
        self.client = client
        self.source_key = source_key
        self.unfinished = [guid for guid in unfinished if _GUID.match(guid)]

    def capabilities(self) -> Capabilities:
        return Capabilities(
            provides_business_outcome=False,
            provides_process_reference=False,
            provides_http_status=False,
            paging="skiptoken",
            notes_de="Nur technische Metadaten. Fachliche Antworten und MaLo-Angaben fehlen.",
        )

    async def check(self) -> bool:
        try:
            await self._read({"$format": "json", "$select": "MessageGuid", "$top": "1"})
        except FetchError:
            return False
        return True

    async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
        if cursor == FOLLOW_UP:
            return Page([item for guid in self.unfinished for item in await self._message(guid)])
        if cursor:
            body = await get_json(self.client, cursor)
        else:
            since = datetime.fromtimestamp(max(0, high_water - OVERLAP_MS) / 1000, UTC)
            body = await self._read(
                {
                    "$format": "json",
                    "$select": FIELDS,
                    # The service reads every literal as UTC and does not understand a zone suffix.
                    "$filter": f"LogStart ge datetime'{since:%Y-%m-%dT%H:%M:%S}'",
                    "$orderby": "LogStart asc",
                }
            )
        items, following = self._parse(body)
        return Page(items, following or (FOLLOW_UP if self.unfinished else None))

    async def _message(self, guid: str) -> list[RawItem]:
        query = {"$format": "json", "$select": FIELDS, "$filter": f"MessageGuid eq '{guid}'"}
        # No entry means that the log was deleted after its retention time. The last known status stays.
        return self._parse(await self._read(query))[0]

    async def _read(self, query: dict[str, str]) -> Any:
        return await get_json(self.client, RESOURCE, query)

    def _parse(self, body: Any) -> tuple[list[RawItem], str | None]:
        try:
            data = body["d"]
            items = [self._item(entry) for entry in data["results"]]
            following = data.get("__next")
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise FetchError("INVALID_PAGE", 200) from error
        return items, self._trusted(following) if following else None

    def _trusted(self, link: object) -> str:
        """The credentials go with every request, so a link may only lead to the same resource again."""
        base = str(self.client.base_url)
        target, own = urlsplit(urljoin(base, str(link))), urlsplit(urljoin(base, RESOURCE))
        if "@" in target.netloc or _origin(target) != _origin(own) or target.path != own.path:
            raise FetchError("UNTRUSTED_NEXT_LINK", 200)
        return target.geturl()

    def _item(self, entry: dict[str, Any]) -> RawItem:
        guid = str(entry["MessageGuid"])
        started = _milliseconds(entry["LogStart"])
        ended = _milliseconds(entry["LogEnd"]) if entry.get("LogEnd") else started
        raw = str(entry["Status"])
        known = raw in TechnicalStatus.__members__
        return RawItem(
            started,
            {
                "schema_version": 1,
                "source_id": self.source_key,
                # One log entry changes its status in place. Every state becomes an event of its own.
                "event_id": f"{guid}:{ended}:{raw}"[:120],
                "message_id": guid,
                "correlation_id": _reference(entry.get("CorrelationId")),
                "interface_id": _reference(entry.get("IntegrationFlowName")),
                "step": STEP,
                "occurred_at": datetime.fromtimestamp(ended / 1000, UTC),
                "technical_status": raw if known else TechnicalStatus.UNKNOWN,
                "raw_status": raw[:60],
            },
        )


def _origin(url: SplitResult) -> tuple[str, str | None, int | None]:
    """The default port and capital letters in the host name make no difference."""
    try:
        port = url.port
    except ValueError as error:
        raise FetchError("UNTRUSTED_NEXT_LINK", 200) from error
    return url.scheme, url.hostname, port or {"https": 443, "http": 80}.get(url.scheme)


def _milliseconds(value: object) -> int:
    match = _DATE.match(str(value))
    if match is None:
        raise ValueError("not an OData V2 date")
    return int(match.group(1))


def _reference(value: object) -> str | None:
    text = str(value) if value else ""
    return text if _REFERENCE.match(text) else None
