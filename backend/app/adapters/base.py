"""Common read-only source interface. Adapters never send business messages."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import httpx

from app.core.config import get_settings

RETRYABLE = {429, 502, 503, 504}


@dataclass(frozen=True)
class Capabilities:
    provides_business_outcome: bool
    provides_process_reference: bool
    provides_http_status: bool
    paging: str
    notes_de: str


@dataclass(frozen=True)
class RawItem:
    position: int
    payload: dict[str, Any]


@dataclass(frozen=True)
class Page:
    items: list[RawItem]
    next_cursor: str | None = None


@dataclass
class FetchError(Exception):
    code: str
    http_status: int | None = None
    retry_after: float | None = None
    retryable: bool = field(default=False)

    def __str__(self) -> str:
        return f"{self.code} ({self.http_status})"


class SourceAdapter(Protocol):
    def capabilities(self) -> Capabilities: ...

    async def check(self) -> bool: ...

    async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
        """``cursor`` continues the current run; without one the run starts at the overlap window."""
        ...


async def get_json(client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> Any:
    """GET with a response size limit and uniform error mapping. Redirects are never followed."""
    limit = get_settings().collect_max_response_bytes
    try:
        async with client.stream("GET", url, params=params, follow_redirects=False) as response:
            status = response.status_code
            if status in (401, 403):
                raise FetchError("UNAUTHORIZED", status)
            if status in RETRYABLE:
                raise FetchError("UNAVAILABLE", status, _retry_after(response), retryable=True)
            if status != 200:
                raise FetchError("UNEXPECTED_STATUS", status)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise FetchError("RESPONSE_TOO_LARGE", status)
    except httpx.TransportError as error:
        raise FetchError("NETWORK", retryable=True) from error
    try:
        return httpx.Response(200, content=bytes(body)).json()
    except ValueError as error:
        raise FetchError("INVALID_JSON", 200) from error


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds to wait. The header holds either a number or a date."""
    value = response.headers.get("retry-after", "")
    if value.isdigit():
        return float(value)
    try:
        at = parsedate_to_datetime(value)
    except ValueError:
        return None
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return max(0.0, (at - datetime.now(UTC)).total_seconds())
