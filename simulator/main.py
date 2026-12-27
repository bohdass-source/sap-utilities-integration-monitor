"""Local HTTP simulator. All state except the transient-fault counters comes from the request itself."""

from __future__ import annotations

import hmac
import os
from collections import Counter
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response

from simulator import live
from simulator.dataset import PROFILES, load, manifest
from simulator.model import FAULTS_FROM, SEED

app = FastAPI(title="Küstenstrom Demo · Local source simulator", version="0.1.0")
TOKEN = os.environ.get("SIMULATOR_TOKEN", "")
_transient: Counter[tuple[str, str]] = Counter()

TRANSIENT_FAILURES = {"sim-cpi-01": 2}  # S05: two times 503, then success
PERMANENT_FAULTS = {"sim-msb-02": 401, "sim-nb-02": 503}  # S06 and the long outage of the full profile


def authorize(authorization: Annotated[str, Header()] = "") -> None:
    if not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401, "invalid simulator token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/profiles/{profile}/manifest", dependencies=[Depends(authorize)])
def get_manifest(profile: str, seed: int = SEED) -> dict[str, Any]:
    if profile == "live":
        return manifest(load("quick", seed)) | {"profile": "live", "phases": [], "releases": []}
    if profile not in PROFILES:
        raise HTTPException(404, "unknown profile")
    return manifest(load(profile, seed))


@app.get("/v1/{scope}/{profile}/sources/{source}/events", dependencies=[Depends(authorize)])
def events(
    response: Response,
    scope: str,
    profile: str,
    source: str,
    as_of: datetime,
    seed: int = SEED,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    released: Annotated[str, Query(max_length=500)] = "",
    since: datetime | None = None,
) -> dict[str, Any]:
    if profile == "live":
        entries = live.feed(source, after, since or as_of, as_of, limit)
        return _page(entries, limit)
    if profile not in PROFILES:
        raise HTTPException(404, "unknown profile")

    data = load(profile, seed)
    base = [d for d in data.feeds.get(source, ()) if d.available_at <= as_of]
    for key in filter(None, released.split(",")):
        if key not in data.releases:
            raise HTTPException(422, "unknown release")
        base += [d for d in data.releases[key].deliveries if d.source == source]
    entries = [(position, d) for position, d in enumerate(base, start=1) if position > after]

    if as_of >= FAULTS_FROM:
        failures = TRANSIENT_FAILURES.get(source, 0)
        if _transient[(scope, source)] < failures:
            _transient[(scope, source)] += 1
            response.headers["Retry-After"] = "0"
            response.status_code = 503
            return {"detail": "simulated maintenance"}
        fault = PERMANENT_FAULTS.get(source)
        if fault:
            # The first page is still readable; the outage starts while the collector reads on.
            if after >= len(base):
                response.status_code = fault
                return {"detail": "simulated fault"}
            return _page(entries, limit) | {"has_more": True}
    return _page(entries, limit)


def _page(entries: list[tuple[int, Any]], limit: int) -> dict[str, Any]:
    page = entries[:limit]
    return {
        "items": [{"position": position, "event": delivery.event} for position, delivery in page],
        "next_after": page[-1][0] if page else None,
        "has_more": len(entries) > limit,
    }
