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

  it("is told apart from a refusal", () => {
    expect(isDefinite(refusal(409))).toBe(true);
    expect(isDefinite(refusal(502))).toBe(false);
    expect(isDefinite(new TypeError("Failed to fetch"))).toBe(false);
  });
});
