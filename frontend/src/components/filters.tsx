"use client";

import { FunnelXIcon, MagnifyingGlassIcon } from "@phosphor-icons/react";
import { type FormEvent, useState } from "react";

import { Button, Field } from "@/components/ui";
import { type Query, type Schemas, useApi } from "@/lib/api";
import { fromBerlinInput, toBerlinInput } from "@/lib/format";
import { businessStatus, deadlineState, incidentStatus, type Label, marketRoles, priority, technicalStatus } from "@/lib/labels";
import { useSession } from "@/lib/session";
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

const API_KEYS = [
  "from", "to", "source", "interface", "team", "process_type", "partner", "sender", "receiver",
  "status", "priority", "code", "q",
] as const; // prettier-ignore

/** The part of the address that the API understands as filter. */
export function filterQuery(values: Record<string, string>): Query {
  return Object.fromEntries(API_KEYS.filter((key) => values[key]).map((key) => [key, values[key]]));
}

export function listQuery(values: Record<string, string>): Query {
  const { page, sort, direction } = values;
  return { ...filterQuery(values), page, sort, direction };
}

const PRESETS: [string, string, number][] = [
  ["24h", "Letzte 24 Stunden", 24],
  ["7d", "Letzte 7 Tage", 24 * 7],
  ["30d", "Letzte 30 Tage", 24 * 30],
];

const fromLabels = (labels: Record<string, Label>): [string, string][] =>
  Object.entries(labels).map(([code, label]) => [code, label.text]);

export function FilterBar({ fields, searchHint }: { fields: Name[]; searchHint?: string }) {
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
  const active = API_KEYS.some((key) => values[key]);

  return (
    <section
      aria-label="Filter"
      className="mb-4 grid grid-cols-2 items-end gap-3 rounded-lg border border-line bg-surface p-3 sm:grid-cols-[repeat(auto-fill,minmax(11rem,1fr))]"
    >
      {fields.map((name) => {
        if (name === "q") return <Search key={`q-${values.q ?? ""}`} hint={searchHint} />;
        if (name === "period") return <Period key="period" />;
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
      {active && (
        <Button
          variant="quiet"
          className="justify-self-start"
          onClick={() => set(Object.fromEntries([...API_KEYS, "page"].map((key) => [key, null])))}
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
  const { me } = useSession();
  const { values, set } = useUrlState();
  const [custom, setCustom] = useState(false);
  const start = (hours: number) => new Date(new Date(me.now).getTime() - hours * 3_600_000).toISOString();
  const preset = values.to ? undefined : PRESETS.find(([, , hours]) => values.from === start(hours));
  const selected = custom ? "custom" : preset ? preset[0] : values.from || values.to ? "custom" : "";
  return (
    <>
      <Field label="Zeitraum">
        {(props) => (
          <select
            {...props}
            value={selected}
            onChange={(event) => {
              const choice = PRESETS.find(([key]) => key === event.target.value);
              setCustom(event.target.value === "custom");
              if (event.target.value === "custom") return;
              set({ from: choice ? start(choice[2]) : null, to: null, page: null });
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
          <Field key={key} label={key === "from" ? "Von (einschließlich)" : "Bis (ausschließlich)"}>
            {(props) => (
              <input
                {...props}
                type="datetime-local"
                defaultValue={values[key] ? toBerlinInput(values[key]) : ""}
                onChange={(event) => set({ [key]: fromBerlinInput(event.target.value), page: null })}
              />
            )}
          </Field>
        ))}
    </>
  );
}
