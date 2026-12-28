"""Explanations. The rule template always works; a language model is optional and strictly checked."""

import asyncio
import logging
import re
import time
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.contract import ExplanationOut, ModelDraft
from app.ai.facts import CaseFacts, collect_facts
from app.ai.providers import Generation, ProviderError, build_provider
from app.ai.retrieval import Hit, search_runbooks, search_similar
from app.core import metrics
from app.core.logging import log
from app.domain.events import redact_text
from app.persistence.models import Explanation, Incident
from app.services.queries import Scope

logger = logging.getLogger(__name__)
PROMPT_VERSION = "2026-01"

QUESTIONS_DE = (
    "Warum ist der Lieferantenwechsel blockiert?",
    "Welche Nachricht fehlt und seit wann warten wir?",
    "Ist eine Wiederholung sinnvoll?",
    "Welche ähnlichen Fälle wurden bereits gelöst?",
)
_INTENTS = (
    ("SIMILAR", re.compile(r"ähnlich|gelöst|vergleichbar|früher", re.I)),
    ("RETRY", re.compile(r"wiederhol|erneut|nochmal|noch einmal|retry", re.I)),
    ("WAITING", re.compile(r"welche nachricht|fehlt|warte|seit wann|frist", re.I)),
    (
        "CAUSE",
        re.compile(r"warum|wieso|weshalb|ursache|blockier|grund|was ist (los|passiert|geschehen)", re.I),
    ),
)


_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
_IDENTIFIER = re.compile(r"\b(?=[\w./:#-]*\d)[A-Za-z]+(?:[-_:/#.][A-Za-z0-9]+)+\b")
_WHY = re.compile(r"^\W*(warum|wieso|weshalb)\b", re.I)
# An external service gets this sentence instead of the typed question, which may name people.
NEUTRAL_QUESTIONS = {
    "SIMILAR": "Welche ähnlichen Fälle wurden bereits gelöst?",
    "RETRY": "Ist eine Wiederholung sinnvoll?",
    "WAITING": "Welche Nachricht fehlt?",
    "CAUSE": "Was ist die wahrscheinliche Ursache?",
    None: "Was ist über diesen Fall bekannt?",
}
# A waiting request keeps its database connection, so only a few may wait for a model at the same time.
_model_slots = asyncio.Semaphore(3)


def anonymize(text: str) -> str:
    """Free text for a model: no credentials, contacts, metering numbers or identifiers of this system."""
    return _IDENTIFIER.sub("[ID entfernt]", _UUID.sub("[ID entfernt]", redact_text(text) or ""))


def questions_for(process_type: str | None) -> list[str]:
    """The first question names the supplier switch only where the case is one."""
    subject = "Lieferantenwechsel" if process_type == "Lieferantenwechsel" else "Vorgang"
    return [QUESTIONS_DE[0].replace("Lieferantenwechsel", subject), *QUESTIONS_DE[1:]]


def intent_of(question: str) -> str | None:
    matches = {name for name, pattern in _INTENTS if pattern.search(question)}
    if _WHY.match(question) and "RETRY" not in matches:
        return "CAUSE"
    return next((name for name, _ in _INTENTS if name in matches), None)


async def explain(
    session: AsyncSession,
    incident: Incident,
    *,
    scope: Scope,
    question: str,
    use_model: bool,
    user_id: uuid.UUID,
    now: datetime,
) -> dict[str, Any]:
    started = time.perf_counter()
    case = await collect_facts(session, incident)
    text = f"{case.rule.title_de} {case.rule.finding_de} {question}"
    runbooks = await search_runbooks(session, text, as_of=now, rule_code=case.rule.code)
    similar = await search_similar(
        session, scope, text, as_of=now, rule_code=case.rule.code, exclude=incident.id
    )
    primary = [hit.id for hit in runbooks if hit.id == case.rule.runbook_id]
    output = ExplanationOut(
        mode="rules",
        facts_de=case.facts,
        hypothesis_de=case.hypothesis,
        next_steps_de=case.next_steps,
        evidence_ids=case.evidence_ids,
        runbook_ids=primary,
        auto_resend_allowed=False,
        owner_team=incident.owner_team,
    )
    provider_name, model, fallback = "rules", None, None
    generation: Generation | None = None
    if use_model:
        provider = build_provider()
        if provider is None:
            fallback = "PROVIDER_NOT_CONFIGURED"
        elif _model_slots.locked():
            fallback = "MODEL_BUSY"
        else:
            provider_name, model = provider.name, provider.model
            try:
                async with _model_slots:
                    draft, generation = await _ask_model(provider, case, runbooks, question)
                output = output.model_copy(
                    update={
                        "mode": "model",
                        # Without enough facts the cause stays unknown, whatever a model suggests.
                        "hypothesis_de": draft.hypothesis_de if case.hypothesis else None,
                        "next_steps_de": draft.next_steps_de,
                        "evidence_ids": draft.evidence_ids,
                        "runbook_ids": draft.runbook_ids,
                    }
                )
            except ProviderError as error:
                fallback = error.code
        if fallback:
            log(logger, "explanation.fallback", reason=fallback, provider=provider_name)
    sources = [asdict(hit) for hit in runbooks]
    row = Explanation(
        id=uuid.uuid4(),
        workspace_id=incident.workspace_id,
        incident_id=incident.id,
        question=question,
        mode=output.mode,
        provider=provider_name,
        model=model,
        prompt_version=PROMPT_VERSION,
        output=output.model_dump(),
        source_ids=[
            *output.evidence_ids,
            *(f"{h.id}@{h.version}" for h in runbooks),
            *(h.id for h in similar),
        ],
        fallback_reason=fallback,
        latency_ms=round((time.perf_counter() - started) * 1000),
        tokens_in=generation.tokens_in if generation else None,
        tokens_out=generation.tokens_out if generation else None,
        created_by=user_id,
        created_at=now,
    )
    session.add(row)
    metrics.EXPLANATIONS.labels(output.mode, fallback or "none").inc()
    return {
        "id": str(row.id),
        "label_de": "Regelbasierte Erklärung" if output.mode == "rules" else "Modellgestützte Erklärung",
        "question": question,
        "answer_de": _answer(question, case, similar, output),
        "explanation": output.model_dump(),
        "cause_label_de": "Mögliche Ursache" if output.hypothesis_de else "Ursache unbekannt",
        "missing_evidence_de": case.missing,
        "retry_text_de": case.rule.retry_text_de,
        "sources": sources,
        "similar": [asdict(hit) for hit in similar],
        "provider": provider_name,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "fallback_reason": fallback,
        "latency_ms": row.latency_ms,
        "tokens_in": row.tokens_in,
        "tokens_out": row.tokens_out,
        "created_at": now.isoformat(),
    }


def _answer(question: str, case: CaseFacts, similar: list[Hit], output: ExplanationOut) -> str:
    """The direct answer is always rule based, so permissions and waiting times are never generated."""
    intent = intent_of(question)
    if intent == "RETRY":
        return case.retry_text
    if intent == "WAITING":
        return case.waiting_text
    if intent == "SIMILAR":
        if not similar:
            return "Es gibt keinen dokumentierten gelösten Fall, der dazu passt."
        listed = "; ".join(f"{hit.id}: {hit.title}. {hit.excerpt}" for hit in similar)
        count = "Ein gelöster Fall passt" if len(similar) == 1 else f"{len(similar)} gelöste Fälle passen"
        return f"{count} dazu. {listed}"
    if intent == "CAUSE":
        cause = output.hypothesis_de or "Die Ursache ist unbekannt."
        return " ".join([*case.facts[:2], cause])
    return (
        "Dazu liegen keine belegten Informationen vor. Die Übersicht unten zeigt die vorhandenen Fakten "
        "und die nächsten Prüfschritte."
    )


async def _ask_model(
    provider: Any, case: CaseFacts, runbooks: list[Hit], question: str
) -> tuple[ModelDraft, Generation]:
    """External identifiers are replaced by aliases before anything leaves the server."""
    aliases = {f"E{index}": event for index, event in enumerate(case.evidence_ids, start=1)}
    # Runbooks that merely share words mix foreign causes into the hypothesis of a small model.
    runbooks = [hit for hit in runbooks if hit.id == case.rule.runbook_id] or runbooks
    allowed_runbooks = {hit.id for hit in runbooks}
    payload = {
        "frage": NEUTRAL_QUESTIONS[intent_of(question)] if provider.external else anonymize(question),
        "prozessart": case.process_type,
        "fehlerart": case.rule.category,
        "fakten": [anonymize(fact) for fact in case.facts],
        "fehlende_nachweise": [anonymize(item) for item in case.missing],
        "erlaubte_nachweise": sorted(aliases),
        "anleitungen": [{"id": hit.id, "titel": hit.title, "auszug": hit.excerpt} for hit in runbooks],
    }
    if not aliases:
        raise ProviderError("NO_EVIDENCE")
    draft, generation = await provider.generate(payload)
    if not set(draft.evidence_ids) <= aliases.keys() or not set(draft.runbook_ids) <= allowed_runbooks:
        raise ProviderError("UNKNOWN_REFERENCE")
    evidence = [aliases[alias] for alias in dict.fromkeys(draft.evidence_ids)]

    def readable(text: str) -> str:
        return re.sub(r"\bE\d+\b", lambda match: aliases.get(match[0], match[0]), text)

    texts = {
        "hypothesis_de": readable(draft.hypothesis_de),
        "next_steps_de": [readable(step) for step in draft.next_steps_de],
    }
    return draft.model_copy(update={"evidence_ids": evidence, **texts}), generation
