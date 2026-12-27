import { defineConfig, devices } from "@playwright/test";

/** Runs against an already started system. See docs/testing.md for the environment variables. */
export default defineConfig({
  testDir: "./specs",
  globalSetup: "./setup.ts",
  // The main story is one long chain of decisions, so nothing runs in parallel and nothing is retried.
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    locale: "de-DE",
    timezoneId: "Europe/Berlin",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 1000 } } }],
});
