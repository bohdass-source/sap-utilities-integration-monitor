import { expect, type Locator, test } from "@playwright/test";

import { api, password, read, signIn, work } from "../helpers";

test("sign-in form leads back to the requested page @smoke", async ({ page }) => {
  await page.goto("/fristen?status=OVERDUE");
  await expect(page).toHaveURL(/anmelden\?ziel=/);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByText("Bitte geben Sie den Benutzernamen ein.")).toBeVisible();
  await page.getByLabel("Benutzername").fill("support");
  await page.getByLabel("Kennwort").fill("definitely-wrong");
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByText("Benutzername oder Kennwort ist falsch.")).toBeVisible();
  await page.getByLabel("Kennwort").fill(password());
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page).toHaveURL(/fristen\?status=OVERDUE/);
  await expect(page.getByTestId("role")).toBeVisible();
});

const PAGES: [string, string][] = [
  ["/", "Übersicht"],
  ["/stoerungen", "Störungsmanagement"],
  ["/prozesse", "Prozessmonitor"],
  ["/nachrichten", "Nachrichtenmonitor"],
  ["/marktkommunikation", "Marktkommunikation"],
  ["/fristen", "Fristen"],
  ["/fehleranalyse", "Fehleranalyse"],
  ["/assistent", "Assistent"],
  ["/schnittstellen", "Schnittstellen"],
  ["/berichte", "Berichte"],
  ["/audit", "Audit"],
  ["/benutzer", "Benutzer"],
  ["/mitteilungen", "Mitteilungen"],
];

test("every section renders without errors, on desktop and phone", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  await signIn(page, "admin", read());
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [path, heading] of PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }), path).toContainText(heading);
      await expect(page.getByTestId("simulation"), path).toBeVisible();
      await expect(page.getByTestId("loading"), path).toHaveCount(0);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `${path} at ${width}px`).toBeLessThanOrEqual(0);
    }
  }
  expect(problems).toEqual([]);
});

test("figures on the overview equal the lists behind them", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/");
  const active = await api<{ total: number }>(page, "/incidents?status=ACTIVE");
  await expect(page.getByTestId("figure-active").getByTestId("value")).toHaveText(String(active.total));
  await page.getByTestId("figure-active").click();
  await expect(page.getByTestId("total")).toContainText(String(active.total));
});

test("business role sees only its team", async ({ page }) => {
  await signIn(page, "fachbereich", read());
  await page.goto("/stoerungen");
  await expect(page.getByRole("link", { name: "Schnittstellen" })).toHaveCount(0);
  const { items } = await api<{ items: { owner_team: string }[] }>(page, "/incidents?page_size=100");
  expect(new Set(items.map((item) => item.owner_team))).toEqual(new Set(["Marktkommunikation"]));
  const denied = await page.request.get("/api/v1/interfaces");
  expect(denied.status()).toBe(403);
});

test("a change of another person appears without reloading", async ({ page, browser }) => {
  await signIn(page, "support", read());
  await page.goto("/prozesse/PROC-2026-00107");
  await expect(page.getByTestId("layer-incident")).toContainText("Offen");
  const other = await (await browser.newContext()).newPage();
  await signIn(other, "beratung", read());
  await other.goto("/prozesse/PROC-2026-00107");
  await other.getByRole("button", { name: "Störung annehmen" }).click();
  await expect(page.getByTestId("layer-incident")).toContainText("Angenommen", { timeout: 10_000 });
  await other.context().close();
});

test("filters that change in quick succession are all kept", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/stoerungen");
  await expect(page.getByTestId("total")).toBeVisible();
  // Both changes happen in one task, faster than any person and before the page can render again.
  await page.evaluate(() => {
    for (const [name, value] of [
      ["Prozess", "Lieferantenwechsel"],
      ["Fehlerart", "MISSING_MALO_ID"],
    ]) {
      const label = [...document.querySelectorAll("label")].find((item) => item.textContent?.startsWith(name ?? ""));
      const field = label?.control as HTMLSelectElement;
      field.value = value ?? "";
      field.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  await expect(page).toHaveURL(/process_type=Lieferantenwechsel/);
  await expect(page).toHaveURL(/code=MISSING_MALO_ID/);
});

test("the main case works with the keyboard alone", async ({ page }) => {
  await signIn(page, "admin", work());
  await page.goto("/prozesse/PROC-2026-00482");
  await expect(page.getByTestId("process-id")).toBeVisible();
  /** Moves on with Tab only, so a control that the keyboard cannot reach makes the test fail. */
  const reach = async (target: Locator) => {
    await expect(target).toBeEnabled();
    for (let step = 0; step < 90; step++) {
      if (await target.evaluate((node) => node === document.activeElement)) return;
      await page.keyboard.press("Tab");
    }
    throw new Error("The control was not reached with 90 steps");
  };
  const press = async (name: string | RegExp) => {
    await reach(page.getByRole("button", { name }));
    await page.keyboard.press("Enter");
  };
  const layer = page.getByTestId("layer-incident");

  await reach(page.getByRole("tab", { name: "Verlauf" }));
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Nachweise" })).toHaveAttribute("aria-selected", "true");

  await press("Zuweisen");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.getByRole("button", { name: "Zuweisen" })).toBeFocused();

  await press("Störung annehmen");
  await expect(layer).toContainText("Angenommen");
  await press("Bearbeitung beginnen");
  await expect(layer).toContainText("In Bearbeitung");
  await press(/korrigierte/i);
  await expect(page.getByTestId("layer-business")).toContainText("Wartet auf Antwort");
  await press(/bestätigung simulieren/i);
  await expect(page.getByTestId("layer-business")).toContainText("Abgeschlossen");

  for (const [open, save, text, status] of [
    ["Lösung dokumentieren", "Als gelöst markieren", "Zuordnung ergänzt und geprüft.", "Gelöst"],
    ["Prüfen und schließen", "Störung schließen", "Die Bestätigung liegt vor.", "Geschlossen"],
  ] as const) {
    await press(open);
    await reach(page.getByRole("dialog").getByRole("textbox"));
    await page.keyboard.type(text);
    await press(save);
    await expect(layer).toContainText(status);
  }

});
