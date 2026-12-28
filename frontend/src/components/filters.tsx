"use client";

import { FunnelXIcon, MagnifyingGlassIcon, XIcon } from "@phosphor-icons/react";
import { type FormEvent, useState } from "react";

import { Button, Field } from "@/components/ui";
import { type Schemas, useApi } from "@/lib/api";
import { API_KEYS, PRESETS } from "@/lib/filter-query";
import { formatDateTime, fromBerlinInput, toBerlinInput } from "@/lib/format";
import { businessStatus, deadlineState, incidentStatus, type Label, marketRoles, priority, technicalStatus } from "@/lib/labels";
import { useUrlState } from "@/lib/url-state";

type Name =
  | "period"
  | "source"
  | "interface"
  | "team"
  | "process_type"
  | "partner"
  | "sender"
  | "receiver"
  | "incident_status"
  | "business_status"
  | "technical_status"
  | "deadline_status"
  | "priority"
  | "code"
  | "q";

const fromLabels = (labels: Record<string, Label>): [string, string][] =>
  Object.entries(labels).map(([code, label]) => [code, label.text]);

/** ``complete``: the list knows no other filter than these fields, so any other one in the address has no effect. */
export function FilterBar({
  fields,
  searchHint,
  complete = false,
}: {
  fields: Name[];
  searchHint?: string;
  complete?: boolean;
}) {
  const { values, set } = useUrlState();
  const { data: meta } = useApi<Schemas["MetaOut"]>("/meta", {}, { revalidateOnFocus: false });
  const refs = (items: Schemas["Ref"][] | undefined): [string, string][] =>
    (items ?? []).map((item) => [item.key, item.name === item.key ? item.key : `${item.key} · ${item.name}`]);
  const same = (items: string[] | undefined): [string, string][] => (items ?? []).map((item) => [item, item]);

  const selects: Partial<Record<Name, { label: string; key: string; options: [string, string][] }>> = {
    source: { label: "Quelle", key: "source", options: refs(meta?.sources) },
    interface: { label: "Schnittstelle", key: "interface", options: refs(meta?.interfaces) },
    team: { label: "Team", key: "team", options: same(meta?.teams) },
    process_type: { label: "Prozess", key: "process_type", options: same(meta?.process_types) },
    partner: { label: "Marktpartner", key: "partner", options: refs(meta?.partners) },
    sender: { label: "Absender", key: "sender", options: Object.entries(marketRoles) },
    receiver: { label: "Empfänger", key: "receiver", options: Object.entries(marketRoles) },
    incident_status: {
      label: "Störungsstatus",
      key: "status",
      options: [["ACTIVE", "Alle aktiven"], ...fromLabels(incidentStatus)],
    },
    business_status: { label: "Fachlicher Status", key: "status", options: fromLabels(businessStatus) },
    technical_status: { label: "Technischer Status", key: "status", options: fromLabels(technicalStatus) },
    deadline_status: {
      label: "Fristenstatus",
      key: "status",
      options: [
        ["OVERDUE", "Überfällig, Antwort fehlt"],
        ["VIOLATED", "Alle Verletzungen"],
        ...fromLabels(deadlineState).filter(([code]) => code !== "BREACHED"),
      ],
    },
    priority: { label: "Priorität", key: "priority", options: fromLabels(priority) },
    code: { label: "Fehlerart", key: "code", options: (meta?.rules ?? []).map((r) => [r.key, r.name]) },
  };
  const [resets, setResets] = useState(0);
  const shown = new Set(
    fields.flatMap((name) => (name === "period" ? ["from", "to", "period"] : [selects[name]?.key ?? name])),
  );
  const acting = [...API_KEYS, "period"].filter((key) => values[key] && (shown.has(key) || !complete));
  // A link from another view can carry a filter that has no field here. It must not act unseen.
  const hidden = acting.filter((key) => !shown.has(key));
  const describe = (key: string): string => {
    const value = values[key] ?? "";
    if (key === "period") return PRESETS.find(([name]) => name === value)?.[1] ?? value;
    if (key === "from" || key === "to") return `${key === "from" ? "Ab" : "Bis"} ${formatDateTime(value)}`;
    const candidates = Object.values(selects).filter((select) => select.key === key);
    const option = candidates.flatMap((select) => select.options).find(([code]) => code === value);
    return `${key === "q" ? "Suche" : key === "status" ? "Status" : candidates[0]?.label}: ${option?.[1] ?? value}`;
  };

  return (
    <section
      aria-label="Filter"
      className="mb-4 grid grid-cols-2 items-end gap-3 rounded-lg border border-line bg-surface p-3 sm:grid-cols-[repeat(auto-fill,minmax(11rem,1fr))]"
    >
      {fields.map((name) => {
        if (name === "q") return <Search key={`q-${values.q ?? ""}`} hint={searchHint} />;
        if (name === "period") return <Period key={`period-${resets}`} />;
        const select = selects[name];
        if (!select) return null;
        return (
          <Field key={name} label={select.label}>
            {(props) => (
              <select
                {...props}
                value={values[select.key] ?? ""}
                onChange={(event) => set({ [select.key]: event.target.value, page: null })}
              >
                <option value="">Alle</option>
                {select.options.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            )}
          </Field>
        );
      })}
      {hidden.map((key) => (
        <Button
          key={key}
          className="justify-self-start"
          aria-label={`Filter entfernen: ${describe(key)}`}
          onClick={() => set({ [key]: null, page: null })}
        >
          <XIcon aria-hidden size={14} />
          {describe(key)}
        </Button>
      ))}
      {acting.length > 0 && (
        <Button
          variant="quiet"
          className="justify-self-start"
          onClick={() => {
            set(Object.fromEntries([...API_KEYS, "period", "page"].map((key) => [key, null])));
            setResets(resets + 1);
          }}
        >
          <FunnelXIcon aria-hidden size={16} />
          Filter zurücksetzen
        </Button>
      )}
    </section>
  );
}

function Search({ hint }: { hint?: string }) {
  const { values, set } = useUrlState();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    set({ q: String(new FormData(event.currentTarget).get("q")).trim(), page: null });
  };
  return (
    <form onSubmit={submit} role="search" className="col-span-2">
      <Field label={hint ?? "Suche nach exakter ID"}>
        {(props) => (
          <div className="flex gap-2">
            <input {...props} name="q" type="search" defaultValue={values.q ?? ""} maxLength={120} />
            <Button type="submit" aria-label="Suchen">
              <MagnifyingGlassIcon aria-hidden size={16} />
            </Button>
          </div>
        )}
      </Field>
    </form>
  );
}

function Period() {
  const { values, set } = useUrlState();
  const [incomplete, setIncomplete] = useState<string[]>([]);
  const [custom, setCustom] = useState(false);
  const preset = PRESETS.find(([key]) => key === values.period);
  const selected = custom ? "custom" : preset ? preset[0] : values.from || values.to ? "custom" : "";
  return (
    <>
      <Field label="Zeitraum">
        {(props) => (
          <select
            {...props}
            value={selected}
            onChange={(event) => {
              setCustom(event.target.value === "custom");
              setIncomplete([]);
              if (event.target.value === "custom") return set({ period: null, page: null });
              set({ period: event.target.value, from: null, to: null, page: null });
            }}
          >
            <option value="">Gesamter Zeitraum</option>
            {PRESETS.map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
            <option value="custom">Eigener Zeitraum</option>
          </select>
        )}
      </Field>
      {selected === "custom" &&
        (["from", "to"] as const).map((key) => (
          <Field
            key={key}
            label={key === "from" ? "Von (einschließlich)" : "Bis (ausschließlich)"}
            error={incomplete.includes(key) ? "Bitte geben Sie ein vollständiges, gültiges Datum ein." : null}
          >
            {(props) => (
              <input
                {...props}
                type="datetime-local"
                defaultValue={values[key] ? toBerlinInput(values[key]) : ""}
                // Chromium sends no change event for some partial edits, but always an input or key event.
                onInput={(event) => {
                  setCustom(true);
                  const field = event.currentTarget;
                  // An empty value with badInput is a half-typed or impossible date, not a removed bound.
                  // So is a year that is still being typed, such as 0002.
                  const partial = field.validity.badInput || field.value.startsWith("0");
                  setIncomplete((keys) => [...keys.filter((other) => other !== key), ...(partial ? [key] : [])]);
                  if (!partial) set({ [key]: fromBerlinInput(field.value), page: null });
                }}
              />
            )}
          </Field>
        ))}
    </>
  );
}
