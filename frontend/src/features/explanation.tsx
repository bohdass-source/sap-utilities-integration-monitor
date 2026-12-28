"use client";

import { type FormEvent, useState } from "react";

import { Badge, Button, ErrorNotice, Field, Notice, TextLink } from "@/components/ui";
import { type Schemas, send, useApi } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

type Result = Schemas["ExplainOut"];

const FALLBACKS: Record<string, string> = {
  PROVIDER_NOT_CONFIGURED: "Es ist kein Modell eingerichtet.",
  MODEL_BUSY: "Das Modell ist gerade ausgelastet.",
  TIMEOUT: "Das Modell hat nicht rechtzeitig geantwortet.",
  PROVIDER_UNAVAILABLE: "Das Modell war nicht erreichbar.",
  INVALID_OUTPUT: "Die Antwort des Modells entsprach nicht dem erlaubten Format.",
  UNKNOWN_REFERENCE: "Das Modell nannte einen Nachweis, den es nicht gibt.",
  NO_EVIDENCE: "Es liegen keine Nachweise für eine Modellanfrage vor.",
};

export function Explanation({ incident, questions }: { incident: string; questions: string[] }) {
  const { data: assistant } = useApi<Schemas["AssistantStatus"]>("/assistant", {}, { revalidateOnFocus: false });
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [useModel, setUseModel] = useState(false);

  async function ask(question: string) {
    setBusy(true);
    setError(undefined);
    try {
      setResult(
        await send<Result>("POST", `/incidents/${incident}/explain`, { question, use_model: useModel }),
      );
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  }

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const question = String(new FormData(event.currentTarget).get("question")).trim();
    if (question.length >= 3) void ask(question);
  };

  return (
    <div className="space-y-3">
      <ul className="flex flex-col items-start gap-1">
        {questions.map((question) => (
          <li key={question}>
            <button
              type="button"
              disabled={busy}
              onClick={() => void ask(question)}
              className="rounded-md border border-field px-2 py-1 text-left hover:bg-raised disabled:opacity-50"
            >
              {question}
            </button>
          </li>
        ))}
      </ul>
      <form onSubmit={submit}>
        <Field label="Eigene Frage zu diesem Fall">
          {(props) => (
            <div className="flex gap-2">
              <input {...props} name="question" minLength={3} maxLength={300} />
              <Button type="submit" busy={busy}>
                Fragen
              </Button>
            </div>
          )}
        </Field>
        {assistant?.model_available && (
          <label className="mt-2 flex items-start gap-2 text-xs">
            <input
              type="checkbox"
              checked={useModel}
              onChange={(event) => setUseModel(event.target.checked)}
              className="mt-0.5"
            />
            {assistant.external
              ? "Externes Modell verwenden. Es erhält nur anonymisierte Fakten und Ihre Frage."
              : "Lokales Modell verwenden."}
          </label>
        )}
      </form>
      <div aria-live="polite">
        {error !== undefined && <ErrorNotice error={error} />}
        {result && <Answer result={result} />}
      </div>
    </div>
  );
}

function Answer({ result }: { result: Result }) {
  const { explanation } = result;
  return (
    <article data-testid="explanation" className="space-y-3 border-t border-line pt-3">
      <Badge label={{ text: result.label_de, tone: "neutral", icon: "eye" }} />
      <p className="font-medium">{result.answer_de}</p>
      {result.fallback_reason && (
        <Notice tone="warning">
          {FALLBACKS[result.fallback_reason] ?? "Das Modell lieferte keine verwendbare Antwort."} Angezeigt wird
          die regelbasierte Erklärung.
        </Notice>
      )}
      <Part title="Belegte Fakten" items={explanation.facts_de} />
      <div>
        <h3 className="text-xs font-semibold text-muted">{result.cause_label_de}</h3>
        <p>{explanation.hypothesis_de ?? "Die vorhandenen Meldungen belegen keine Ursache."}</p>
      </div>
      {result.missing_evidence_de.length > 0 && (
        <Part title="Fehlende Nachweise" items={result.missing_evidence_de} />
      )}
      <Part title="Nächste Prüfschritte" items={explanation.next_steps_de} />
      {explanation.evidence_ids.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-muted">Nachweise</h3>
          <ul className="flex flex-wrap gap-2">
            {explanation.evidence_ids.map((id) => (
              <li key={id}>
                <TextLink href={`/nachrichten?q=${encodeURIComponent(id)}`} className="font-mono text-xs">
                  {id}
                </TextLink>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Sources title="Anleitungen" hits={result.sources} />
      <Sources title="Ähnliche gelöste Fälle" hits={result.similar} />
      <p className="text-xs text-muted">
        Erstellt {formatDateTime(result.created_at)}
        {result.model ? `, Modell ${result.model}` : ""}. Prüfen Sie die Nachweise, bevor Sie handeln.
      </p>
    </article>
  );
}

function Part({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3 className="text-xs font-semibold text-muted">{title}</h3>
      <ul className="list-disc space-y-0.5 pl-4">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function Sources({ title, hits }: { title: string; hits: Schemas["HitOut"][] }) {
  if (hits.length === 0) return null;
  return (
    <div>
      <h3 className="text-xs font-semibold text-muted">{title}</h3>
      <ul className="space-y-2">
        {hits.map((hit) => (
          <li key={hit.id}>
            <SourceLink hit={hit} />
            <span className="ml-2 text-xs text-muted">
              {hit.id}
              {hit.version !== null && `, Version ${hit.version}`}
            </span>
            <p className="text-xs text-muted">{hit.excerpt}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function SourceLink({ hit }: { hit: Schemas["HitOut"] }) {
  if (hit.kind === "RUNBOOK") return <TextLink href={`/anleitungen/${hit.id}`}>{hit.title}</TextLink>;
  if (hit.kind === "INCIDENT") return <TextLink href={`/stoerungen/${hit.id}`}>{hit.title}</TextLink>;
  return <span className="font-medium">{hit.title} (Archiv)</span>;
}
