import { describe, expect, it } from "vitest";

import { filterLink, filterQuery, listQuery } from "./filter-query";
import { openAnswer } from "./labels";

describe("filters in the address", () => {
  const values = { period: "24h", team: "Marktkommunikation", page: "3", ansicht: "offen" };

  it("moves a preset period with the clock and keeps it stable within a minute", () => {
    expect(filterQuery(values, "2026-01-15T09:15:40Z").from).toBe("2026-01-14T09:15:00.000Z");
    expect(filterQuery(values, "2026-01-15T09:15:59Z").from).toBe("2026-01-14T09:15:00.000Z");
    expect(filterQuery(values, "2026-01-15T10:15:00Z").from).toBe("2026-01-14T10:15:00.000Z");
  });

  it("hands the name of the period on to other views, not its present start", () => {
    expect(filterLink(values)).toEqual({ period: "24h", team: "Marktkommunikation" });
  });

  it("sends only what the API knows", () => {
    expect(Object.keys(filterQuery(values, "2026-01-15T09:15:00Z")).sort()).toEqual(["from", "team"]);
    expect(listQuery(values, "2026-01-15T09:15:00Z").page).toBe("3");
  });
});

it("calls an answer missing only after its deadline", () => {
  expect(["BREACHED", "RUNNING", "WARNING", "CANCELLED", "OBSERVATION_GAP"].map(openAnswer)).toEqual([
    "Fehlt",
    "Steht aus",
    "Steht aus",
    "Entfallen",
    "Unbekannt",
  ]);
});
