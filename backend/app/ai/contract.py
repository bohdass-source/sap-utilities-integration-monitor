from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _storable(value: str) -> str:
    if "\x00" in value:  # PostgreSQL cannot store it
        raise ValueError("NUL characters are not allowed")
    return value


ShortText = Annotated[str, Field(min_length=3, max_length=400), AfterValidator(_storable)]


class ExplanationOut(BaseModel):
    """Public contract. Facts, permissions and the owner team always come from the server."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["rules", "model"]
    facts_de: list[str]
    hypothesis_de: str | None
    next_steps_de: list[str]
    evidence_ids: list[str]
    runbook_ids: list[str]
    auto_resend_allowed: Literal[False]
    owner_team: str


class ModelDraft(BaseModel):
    """The only fields a language model may fill. Anything else is rejected, not ignored."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_de: ShortText
    next_steps_de: Annotated[list[ShortText], Field(min_length=1, max_length=5)]
    evidence_ids: Annotated[list[str], Field(min_length=1, max_length=10)]
    runbook_ids: Annotated[list[str], Field(max_length=5)]
