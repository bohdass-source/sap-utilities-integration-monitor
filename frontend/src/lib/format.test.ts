import { describe, expect, it } from "vitest";

import {
  countOf,
  formatDateTime,
  formatDuration,
  formatFull,
  formatPercent,
  fromBerlinInput,
  toBerlinInput,
} from "./format";
import { safeTarget } from "./safe-target";

describe("Berlin time", () => {
  it("shows winter and summer time with the offset", () => {
    expect(formatFull("2026-01-15T09:04:00Z")).toBe("15.01.2026, 10:04:00 (UTC+01:00)");
    expect(formatFull("2026-07-15T09:04:00Z")).toBe("15.07.2026, 11:04:00 (UTC+02:00)");
  });

  it("survives a damaged address", () => {
    expect(toBerlinInput("gestern")).toBe("");
    expect(formatDateTime("gestern")).toBe("gestern");
  });

  it.each([
    ["2026-01-15T10:15", "2026-01-15T09:15:00.000Z"],
    ["2026-07-15T10:15", "2026-07-15T08:15:00.000Z"],
    ["2026-03-29T01:59", "2026-03-29T00:59:00.000Z"],
    ["2026-03-29T03:00", "2026-03-29T01:00:00.000Z"],
    ["2026-10-25T03:30", "2026-10-25T02:30:00.000Z"],
  ])("reads %s independently of the computer's zone", (input, instant) => {
    expect(fromBerlinInput(input)).toBe(instant);
    expect(toBerlinInput(instant)).toBe(input);
  });

  it("ignores an incomplete field", () => {
    expect(fromBerlinInput("")).toBeNull();
  });
});

describe("figures", () => {
  it("never shows missing data as zero", () => {
    expect(formatPercent(null)).toBe("Keine Daten");
    expect(formatDuration(undefined)).toBe("Keine Daten");
    expect(formatDateTime(null)).toBe("Keine Daten");
    expect(formatPercent(0)).toMatch(/^0,0\s%$/);
  });

  it("uses the right number and unit", () => {
    expect(countOf(1, "Störung", "Störungen")).toBe("1 Störung");
    expect(countOf(1200, "Störung", "Störungen")).toBe("1.200 Störungen");
    expect(formatDuration(59 * 60)).toBe("59 Min.");
    expect(formatDuration(90 * 60)).toBe("1 Std. 30 Min.");
    expect(formatDuration(3 * 86_400)).toBe("3 Tage");
  });
});

describe("target after signing in", () => {
  it.each([
    ["/fristen?status=OVERDUE", "/fristen?status=OVERDUE"],
    [null, "/"],
    ["https://example.org", "/"],
    ["//example.org/x", "/"],
    ["/\\example.org", "/"],
    ["javascript:alert(1)", "/"],
    ["/.//evil.example", "/"],
    ["/..//evil.example/x", "/"],
    ["/%2e//evil.example", "/"],
  ])("%s leads to %s", (value, target) => {
    expect(safeTarget(value)).toBe(target);
  });
});
