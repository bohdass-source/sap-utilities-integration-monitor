from typing import Any

import httpx

from app.adapters.base import Capabilities, FetchError, Page, RawItem, get_json
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.persistence.models import Source, Workspace


def simulator_client() -> httpx.AsyncClient:
    settings = get_settings()
    return httpx.AsyncClient(
        base_url=settings.simulator_url,
        headers={"Authorization": f"Bearer {settings.simulator_token.get_secret_value()}"},
        timeout=settings.collect_timeout_seconds,
    )


async def fetch_manifest(client: httpx.AsyncClient, profile: str, seed: int) -> dict[str, Any]:
    manifest: dict[str, Any] = await get_json(client, f"/v1/profiles/{profile}/manifest", {"seed": seed})
    return manifest


class DemoAdapter:
    """Reads the local simulator. The workspace supplies time, seed and released scenario steps."""

    def __init__(self, client: httpx.AsyncClient, workspace: Workspace, source: Source) -> None:
        self.client = client
        self.source_key = source.source_key
        self.path = f"/v1/{workspace.id}/{workspace.profile}/sources/{source.source_key}/events"
        self.params: dict[str, Any] = {
            "seed": workspace.seed,
            "as_of": workspace_now(workspace).isoformat(),
            "released": ",".join(workspace.demo_releases),
            "limit": get_settings().collect_page_size,
        }
        if workspace.seeded_at:
            self.params["since"] = workspace.seeded_at.isoformat()

    def capabilities(self) -> Capabilities:
        return Capabilities(True, True, True, "position", "Lokale Simulation mit vollständigen Testdaten.")

    async def check(self) -> bool:
        try:
            return (await self.client.get("/health")).status_code == 200
        except httpx.TransportError:
            return False

    async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
        overlap = get_settings().collect_overlap
        after = int(cursor) if cursor else max(0, high_water - overlap)
        body = await get_json(self.client, self.path, {**self.params, "after": after})
        try:
            items = [RawItem(int(i["position"]), dict(i["event"])) for i in body["items"]]
            last = items[-1].position if items else after
            return Page(items, str(last) if body["has_more"] else None)
        except (KeyError, TypeError, ValueError) as error:
            raise FetchError("INVALID_PAGE", 200) from error
