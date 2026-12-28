/** German formats. All instants arrive in UTC and are shown in Europe/Berlin. */

const ZONE = "Europe/Berlin";

const dateTime = new Intl.DateTimeFormat("de-DE", {
  timeZone: ZONE,
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const full = new Intl.DateTimeFormat("de-DE", {
  timeZone: ZONE,
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZoneName: "longOffset",
});
const time = new Intl.DateTimeFormat("de-DE", { timeZone: ZONE, hour: "2-digit", minute: "2-digit" });
const day = new Intl.DateTimeFormat("de-DE", { timeZone: ZONE, day: "2-digit", month: "2-digit" });
const integer = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
const percent = new Intl.NumberFormat("de-DE", {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export const NO_DATA = "Keine Daten";
export const UNKNOWN = "Unbekannt";

const isInstant = (value: string): boolean => !Number.isNaN(Date.parse(value));

/** The value can come from the address, so it is not necessarily a date. */
export const formatDateTime = (value: string | null | undefined): string =>
  value ? (isInstant(value) ? dateTime.format(new Date(value)) : value) : NO_DATA;

/** With seconds and offset, for details: "15.01.2026, 10:04:00 (UTC+01:00)". */
export function formatFull(value: string | null | undefined): string {
  if (!value) return NO_DATA;
  const parts = full.formatToParts(new Date(value));
  const offset = parts.find((part) => part.type === "timeZoneName")?.value.replace("GMT", "UTC") ?? "UTC";
  const text = parts
    .filter((part) => part.type !== "timeZoneName")
    .map((part) => part.value)
    .join("")
    .trim();
  return `${text} (${offset})`;
}

export const formatTime = (value: string): string => time.format(new Date(value));
export const formatDay = (value: string): string => day.format(new Date(value));
export const formatNumber = (value: number): string => integer.format(value);
export const countOf = (value: number, one: string, many: string): string =>
  `${formatNumber(value)} ${value === 1 ? one : many}`;
export const formatPercent = (value: number | null | undefined): string =>
  value === null || value === undefined ? NO_DATA : percent.format(value);

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return NO_DATA;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} Min.`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 48) return rest ? `${hours} Std. ${rest} Min.` : `${hours} Std.`;
  return `${integer.format(Math.round(hours / 24))} Tage`;
}

/** "2026-01-15T10:15" in Berlin wall-clock time, the format of a datetime-local field. */
export function toBerlinInput(value: string): string {
  if (!isInstant(value)) return "";
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: ZONE,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(new Date(value))
      .map((part) => [part.type, part.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

/** Reads a wall-clock value as Berlin time, independent of the time zone of the computer. */
export function fromBerlinInput(value: string): string | null {
  // Checked by pattern: browsers also accept fragments such as ":00Z" and read them as the year 2000.
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return null;
  const asUtc = new Date(`${value}:00Z`);
  if (Number.isNaN(asUtc.getTime())) return null;
  let guess = asUtc.getTime();
  for (let round = 0; round < 2; round += 1) {
    const shown = new Date(`${toBerlinInput(new Date(guess).toISOString())}:00Z`).getTime();
    guess += asUtc.getTime() - shown;
  }
  return new Date(guess).toISOString();
}
