"""Datasets, manifests and the independent expectation files."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from simulator.full import count_messages, full_scenarios
from simulator.model import AS_OF, PHASE_ONE, SEED, Delivery, Release, Scenario, iso
from simulator.quick import isolated_scenarios, quick_scenarios
from simulator.reference import INTERFACES, PARTNERS, SOURCES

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


def expected(data: Dataset) -> dict[str, Any]:
    """Derived only from the scenario specifications, never from the monitor under test."""
    problems = [s for s in data.scenarios if s.code]
    partners = Counter(p["role"] for p in PARTNERS)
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
        "incidents": [{"scenario": s.id, **asdict(i)} for s in data.scenarios for i in s.incidents],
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
