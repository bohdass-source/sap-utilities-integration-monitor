"use client";

import { type FormEvent, useState } from "react";

import { Status } from "@/components/status";
import { Button, Card, Empty, Field, Loaded, PageHeader, TextLink } from "@/components/ui";
import { Explanation, Sources } from "@/features/explanation";
import { type Schemas, useApi } from "@/lib/api";
import { useUrlState } from "@/lib/url-state";

export function Assistant() {
  const { values, set } = useUrlState();
  const status = useApi<Schemas["AssistantStatus"]>("/assistant");
  const queue = useApi<Schemas["IncidentPage"]>("/incidents", { status: "ACTIVE", page_size: 25 });
  const [first, setFirst] = useState<string>();
  const top = queue.data?.items[0]?.incident_key;
  if (!first && top) setFirst(top);
  const chosen = values.fall ?? first;
  const detail = useApi<Schemas["IncidentDetail"]>(chosen ? `/incidents/${encodeURIComponent(chosen)}` : null);
  const pick = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    set({ fall: String(new FormData(event.currentTarget).get("fall")).trim() });
  };
  return (
    <>
      <PageHeader
        title="KI-Assistent"
        intro={
          status.data?.model_available
            ? `Antworten entstehen aus Regeln und Anleitungen. Auf Wunsch formuliert ein ${status.data.external ? "externes" : "lokales"} Modell Vermutung und Prüfschritte.`
            : "Antworten entstehen aus Regeln, Meldungen und Anleitungen. Es ist kein Sprachmodell eingerichtet."
        }
      />
      <div className="grid items-start gap-4 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="Fall auswählen" flush>
            <form onSubmit={pick} key={chosen} className="px-4 pb-3">
              <Field label="Störung oder ihre ID">
                {(props) => (
                  <div className="flex gap-2">
                    <input {...props} name="fall" defaultValue={chosen ?? ""} required maxLength={60} />
                    <Button type="submit">Öffnen</Button>
                  </div>
                )}
              </Field>
            </form>
            <Loaded result={queue} rows={4}>
              {(page) =>
                page.items.length === 0 ? (
                  <Empty title="Keine aktiven Störungen" />
                ) : (
                  <ul className="max-h-96 divide-y divide-line overflow-y-auto border-t border-line">
                    {page.items.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          aria-pressed={item.incident_key === chosen}
                          onClick={() => set({ fall: item.incident_key })}
                          className="w-full px-4 py-2 text-left hover:bg-raised aria-pressed:bg-accent-soft"
                        >
                          <span className="font-medium">{item.incident_key}</span> {item.title}
                          <span className="block text-xs text-muted">{item.process_id ?? item.source}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )
              }
            </Loaded>
          </Card>
          <RunbookSearch />
        </div>
        {chosen ? (
          <Loaded result={detail}>
            {(data) => (
              <Card
                title={`${data.incident.incident_key}: ${data.incident.title}`}
                action={<Status kind="incident" code={data.incident.status} />}
              >
                <p className="mb-3">
                  {data.finding_de}{" "}
                  <TextLink href={`/stoerungen/${data.incident.incident_key}`}>Zur Störung</TextLink>
                </p>
                {data.can_explain ? (
                  <Explanation
                    key={data.incident.incident_key}
                    incident={data.incident.incident_key}
                    questions={data.questions}
                  />
                ) : (
                  <p className="text-muted">Mit Ihrer Rolle können Sie keine neuen Erklärungen anfordern.</p>
                )}
              </Card>
            )}
          </Loaded>
        ) : (
          <Card>
            <Empty title="Kein Fall ausgewählt">Wählen Sie links eine Störung aus.</Empty>
          </Card>
        )}
      </div>
    </>
  );
}

function RunbookSearch() {
  const [query, setQuery] = useState("");
  const result = useApi<Schemas["SearchOut"]>(query ? "/runbooks/search" : null, { q: query });
  return (
    <Card title="Anleitungen durchsuchen">
      <form
        role="search"
        className="mb-3"
        onSubmit={(event) => {
          event.preventDefault();
          setQuery(String(new FormData(event.currentTarget).get("text")).trim());
        }}
      >
        <Field label="Stichworte">
          {(props) => (
            <div className="flex gap-2">
              <input {...props} name="text" type="search" maxLength={200} />
              <Button type="submit">Suchen</Button>
            </div>
          )}
        </Field>
      </form>
      {query && (
        <Loaded result={result} rows={3}>
          {(found) =>
            found.hits.length ? (
              <Sources title={`${found.hits.length} Treffer`} hits={found.hits} />
            ) : (
              <p className="text-muted">Keine passende Anleitung gefunden.</p>
            )
          }
        </Loaded>
      )}
    </Card>
  );
}
