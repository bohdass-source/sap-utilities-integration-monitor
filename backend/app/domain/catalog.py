"""Versioned problem catalogue: category, priority, owner team and wording for every known code."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.enums import Priority, Team

UNKNOWN_CAUSE = "UNKNOWN_CAUSE"


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    category: str
    priority: Priority
    owner: Team
    title_de: str
    finding_de: str
    hypothesis_de: str | None
    next_steps_de: list[str]
    read_retry_allowed: bool
    retry_text_de: str
    runbook_id: str
    trigger: Literal["event", "deadline", "source", "quarantine", "queue", "counter"]


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    rules: list[Rule]


@lru_cache
def load_catalog() -> Catalog:
    path = Path(__file__).with_name("problem_catalog.json")
    return Catalog.model_validate_json(path.read_text(encoding="utf-8"))


@lru_cache
def rules_by_code() -> dict[str, Rule]:
    return {rule.code: rule for rule in load_catalog().rules}


def get_rule(code: str) -> Rule:
    """Unknown codes degrade to 'Ursache ungeklärt' instead of guessing a cause."""
    rules = rules_by_code()
    return rules.get(code) or rules[UNKNOWN_CAUSE]
