"""Datasets, manifests and the independent expectation files."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from simulator.full import count_messages, full_scenarios
from simulator.model import AS_OF, PHASE_ONE, SEED, Delivery, Release, Scenario, iso
from simulator.quick import isolated_scenarios, quick_scenarios
from simulator.reference import INTERFACES, OWNER_TEAMS, PARTNERS, SOURCES

PROFILES: dict[str, Callable[[int], list[Scenario]]] = {
    "quick": lambda seed: quick_scenarios(),
    "isolated": lambda seed: isolated_scenarios(),
    "full": full_scenarios,
}


@dataclass(frozen=True)
class Dataset:
    profile: str
    seed: int
    scenarios: tuple[Scenario, ...]
    feeds: dict[str, tuple[Delivery, ...]]
    releases: dict[str, Release]


@lru_cache
def load(profile: str, seed: int = SEED) -> Dataset:
    scenarios = PROFILES[profile](seed)
    feeds: dict[str, list[Delivery]] = {}
    for scenario in scenarios:
        for delivery in scenario.deliveries:
            feeds.setdefault(delivery.source, []).append(delivery)
    return Dataset(
        profile=profile,
        seed=seed,
        scenarios=tuple(scenarios),
        feeds={source: tuple(sorted(items, key=lambda d: d.available_at)) for source, items in feeds.items()},
        releases={release.key: release for s in scenarios for release in s.releases},
    )


def manifest(data: Dataset) -> dict[str, Any]:
    interfaces = [i for i in INTERFACES if i["source_id"] in data.feeds]
    return {
        "profile": data.profile,
        "seed": data.seed,
        "as_of": iso(AS_OF),
        "phases": [
            {"as_of": iso(PHASE_ONE), "actions": [a for s in data.scenarios for a in s.actions]},
            {"as_of": iso(AS_OF), "actions": []},
        ],
        "sources": [s for s in SOURCES if s["source_id"] in data.feeds],
        "interfaces": interfaces,
        "partners": PARTNERS,
        "releases": [
            {
                "scenario": r.scenario,
                "step": r.step,
                "label_de": r.label_de,
                "clock": iso(r.clock),
                "sources": sorted({d.source for d in r.deliveries}),
                "process_id": next(iter(next(s for s in data.scenarios if s.id == r.scenario).processes)),
            }
            for r in data.releases.values()
        ],
    }


REPLY_TO = {
    "MALO_IDENT_REQUEST": "MALO_IDENT_RESPONSE",
    "LIEFERBEGINN_SUBMIT": "LIEFERBEGINN_CONFIRM",
    "STAMMDATEN_SUBMIT": "STAMMDATEN_CONFIRM",
    "MESSWERT_EXPECTED": "MESSWERT_RECEIVED",
}
TIME_LIMIT = timedelta(minutes=15)


def first_versions(scenario: Scenario) -> list[dict[str, Any]]:
    """A later copy with the same id has no effect, whether it is identical or contradicts the first."""
    known: dict[tuple[str, str], dict[str, Any]] = {}
    for delivery in sorted(scenario.deliveries, key=lambda d: d.available_at):
        known.setdefault((delivery.source, delivery.event["event_id"]), delivery.event)
    return sorted(known.values(), key=lambda event: str(event["occurred_at"]))


def message_statuses(data: Dataset) -> dict[str, int]:
    last: dict[tuple[str, str], str] = {}
    for scenario in data.scenarios:
        for event in first_versions(scenario):
            if event.get("message_id"):
                last[event["source_id"], event["message_id"]] = event["technical_status"]
    return dict(sorted(Counter(last.values()).items()))


def replies(data: Dataset) -> tuple[list[str], list[str]]:
    """Processes whose reply is overdue now, and those with any wait longer than the limit."""
    overdue, violated = set(), set()
    for scenario in data.scenarios:
        events = first_versions(scenario)
        for request in events:
            process, answer = request.get("process_id"), REPLY_TO.get(request["step"])
            if not process or not answer or request["technical_status"] in ("FAILED", "RETRY"):
                continue
            if scenario.processes[process] == "UNKNOWN":
                continue  # the source cannot be read, so nobody knows whether a reply is missing
            start = datetime.fromisoformat(request["occurred_at"])
            later = [
                datetime.fromisoformat(event["occurred_at"])
                for event in events
                if (event["step"], event.get("operation_id")) == (answer, request["operation_id"])
                and event["occurred_at"] >= request["occurred_at"]
            ]
            if min(later, default=AS_OF) - start >= TIME_LIMIT:
                violated.add(process)
                if not later:
                    overdue.add(process)
    return sorted(overdue), sorted(violated)


def expected(data: Dataset) -> dict[str, Any]:
    """Derived only from the scenario specifications, never from the monitor under test."""
    problems = [s for s in data.scenarios if s.code]
    partners = Counter(p["role"] for p in PARTNERS)
    overdue, violated = replies(data)
    return {
        "generated_by": "python -m simulator.dataset",
        "profile": data.profile,
        "seed": data.seed,
        "as_of": iso(AS_OF),
        "totals": {
            "messages": count_messages(list(data.scenarios)),
            "processes": sum(len(s.processes) for s in data.scenarios),
            "interfaces": len(manifest(data)["interfaces"]),
            "suppliers": partners["LF"],
            "grid_operators": partners["NB"],
            "problem_scenarios": len(problems),
            "problem_codes": len({s.code for s in problems}),
        },
        "processes": {pid: status for s in data.scenarios for pid, status in s.processes.items()},
        "incidents": [
            {"scenario": s.id, **asdict(i), "owner_team": OWNER_TEAMS[i.code]}
            for s in data.scenarios
            for i in s.incidents
        ],
        "message_statuses": message_statuses(data),
        "overdue_replies": overdue,
        "violated_deadlines": violated,
        "unassigned": sorted(e for s in data.scenarios for e in s.unassigned),
        "quarantined": sorted(e for s in data.scenarios for e in s.quarantined),
        "redelivered": sorted(e for s in data.scenarios for e in s.redelivered),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Write or check the independent expectation files")
    parser.add_argument("--out", type=Path, default=Path("fixtures"))
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for profile in PROFILES:
        path = options.out / profile / "expected.json"
        content = json.dumps(expected(load(profile)), ensure_ascii=False, indent=1) + "\n"
        if options.check:
            if path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"{path} does not match the scenario specification")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        print(profile, json.dumps(expected(load(profile))["totals"]))


if __name__ == "__main__":
    main()
