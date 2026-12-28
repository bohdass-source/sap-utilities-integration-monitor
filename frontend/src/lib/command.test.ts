import { describe, expect, it } from "vitest";

import { ApiError } from "./api";
import { isDefinite, prepare } from "./command";

const refusal = (status: number) => new ApiError(status, "X", "x", "", {});

describe("a command without an answer", () => {
  const first = prepare(undefined, "POST", "/incidents/INC-1/comments", { text: "Geprüft", expected_version: 2 });

  it("goes out again unchanged, even if the screen shows a newer version by now", () => {
    const again = prepare(first, "POST", "/incidents/INC-1/comments", { text: "Geprüft", expected_version: 3 });
    expect(again).toBe(first);
    expect(again.body?.expected_version).toBe(2);
  });

  it.each([
    ["POST", "/incidents/INC-1/comments", { text: "Anderer Text", expected_version: 2 }],
    ["POST", "/incidents/INC-2/comments", { text: "Geprüft", expected_version: 2 }],
    ["PATCH", "/incidents/INC-1/comments", { text: "Geprüft", expected_version: 2 }],
  ])("is not confused with another command: %s %s %o", (method, path, body) => {
    expect(prepare(first, method, path, body).key).not.toBe(first.key);
  });

  it("does not turn the next demo step into a repetition of the previous one", () => {
    const step = prepare(undefined, "POST", "/demo/scenarios/MAIN/advance", { expected_step: 1 });
    expect(prepare(step, "POST", "/demo/scenarios/MAIN/advance", { expected_step: 2 }).key).not.toBe(step.key);
  });

  it("stays the same command while a relative period moves with the clock", () => {
    const report = (from: string, format = "pdf") =>
      [{ format, filters: { from } }, { format, filters: { period: "24h" } }] as const;
    const asked = prepare(undefined, "POST", "/reports", ...report("2026-01-14T09:15:00.000Z"));
    const again = prepare(asked, "POST", "/reports", ...report("2026-01-14T09:16:00.000Z"));
    expect(again).toBe(asked);
    expect(again.body).toEqual(report("2026-01-14T09:15:00.000Z")[0]);
    expect(prepare(asked, "POST", "/reports", ...report("2026-01-14T09:15:00.000Z", "csv"))).not.toBe(asked);
  });

  it("is told apart from a refusal", () => {
    expect(isDefinite(refusal(409))).toBe(true);
    expect(isDefinite(refusal(502))).toBe(false);
    expect(isDefinite(new TypeError("Failed to fetch"))).toBe(false);
  });
});
