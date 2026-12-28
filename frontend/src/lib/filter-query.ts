import type { Query } from "./api";

export const API_KEYS = [
  "from", "to", "source", "interface", "team", "process_type", "partner", "sender", "receiver",
  "status", "priority", "code", "q",
] as const; // prettier-ignore

/** Periods that end now. The address keeps the name, so the window moves with the clock. */
export const PRESETS: [key: string, text: string, hours: number][] = [
  ["24h", "Letzte 24 Stunden", 24],
  ["7d", "Letzte 7 Tage", 24 * 7],
  ["30d", "Letzte 30 Tage", 24 * 30],
];

const pick = (keys: readonly string[], values: Record<string, string>): Query =>
  Object.fromEntries(keys.filter((key) => values[key]).map((key) => [key, values[key]]));

/** The part of the address that the API understands as filter. */
export function filterQuery(values: Record<string, string>, now: string): Query {
  const query = pick(API_KEYS, values);
  const hours = PRESETS.find(([key]) => key === values.period)?.[2];
  // Whole minutes, so that the query stays the same between two reloads.
  if (hours) query.from = new Date((Math.floor(Date.parse(now) / 60_000) - hours * 60) * 60_000).toISOString();
  return query;
}

/** The filter as it stands in the address, for links between the views. */
export const filterLink = (values: Record<string, string>): Query => pick([...API_KEYS, "period"], values);

export function listQuery(values: Record<string, string>, now: string): Query {
  const { page, sort, direction } = values;
  return { ...filterQuery(values, now), page, sort, direction };
}
