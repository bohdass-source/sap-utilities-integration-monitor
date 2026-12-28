import { expect, type Page, test } from "@playwright/test";

import { api, command, read, signIn, story, work } from "../helpers";

interface Item {
  incident_key: string;
  process_id: string | null;
  owner_team: string;
  assignee_id?: string | null;
  status: string;
  version: number;
}
interface Detail {
  incident: Item;
  events: { kind: string; comment: string | null }[];
}

/** Another case for each test, so that they do not depend on each other. */
async function anyCase(page: Page, position: number): Promise<Item> {
  const { items } = await api<{ items: Item[] }>(page, "/incidents?status=OPEN&page_size=100");
  const found = items.filter((item) => item.process_id && item.process_id !== "PROC-2026-00482")[position];
  if (!found) throw new Error("The demo data has too few open incidents");
  return found;
}

/** The router of Next.js has an alert of its own on every page, which says nothing about a failure. */
const failure = (page: Page) => page.locator("[role=alert]:not(#__next-route-announcer__)");
const live = (page: Page) => expect(page.getByText("Live verbunden")).toBeVisible();

test("a workspace switch in another tab closes the open dialog", async ({ page, context }) => {
  await signIn(page, "support", read());
  const incident = await anyCase(page, 0);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  await page.getByRole("button", { name: "Kommentieren" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill("Gehört in den ersten Arbeitsbereich");

  const other = await context.newPage();
  await other.goto("/");
  await other.getByLabel("Arbeitsbereich").selectOption(work());
  await expect(other.getByLabel("Arbeitsbereich")).toHaveValue(work());
  await other.close();

  await page.bringToFront();
  await expect(page.getByRole("dialog")).toBeHidden({ timeout: 30_000 });
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByLabel("Arbeitsbereich")).toHaveValue(work());
  // The cookie now belongs to the other workspace, so later tests have to sign in again.
  await page.getByLabel("Arbeitsbereich").selectOption(read());
  await expect(page.getByLabel("Arbeitsbereich")).toHaveValue(read());
});

test("a case disappears as soon as the server refuses it", async ({ page }) => {
  const csrf = await signIn(page, "support", work());
  const incident = await anyCase(page, 0);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  await expect(page.getByTestId("process-id")).toBeVisible();
  await live(page);
  await page.route(/\/api\/v1\/(incidents|processes)\//, (route) =>
    route.fulfill({
      status: 404,
      json: { error: { code: "NOT_FOUND", message_de: "Störung wurde nicht gefunden.", trace_id: "", details: {} } },
    }),
  );
  // Any change makes the page read again. This request does not pass the route above.
  const path = `/incidents/${incident.incident_key}/comments`;
  const changed = await command(page, csrf, path, { text: "Hinweis", expected_version: incident.version });
  expect(changed.status()).toBe(200);
  await expect(failure(page).first()).toBeVisible();
  await expect(page.getByTestId("process-id")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Zuweisen" })).toHaveCount(0);
});

test("a failed request is not reported as 'no incident'", async ({ page }) => {
  await signIn(page, "support", read());
  await page.route("**/api/v1/incidents/*", (route) => route.fulfill({ status: 502, body: "" }));
  await page.goto("/prozesse/PROC-2026-00482");
  await expect(failure(page).first()).toBeVisible();
  await expect(page.getByTestId("layer-incident")).toContainText("INC-");
  await expect(page.getByTestId("layer-incident")).not.toContainText("ohne Störung");
});

test("an unreadable source leaves the state of a process unknown", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/prozesse/PROC-2026-00106");
  const layer = page.getByTestId("layer-incident");
  await expect(layer).toContainText("Quelle gestört");
  await expect(layer).not.toContainText("ohne Störung");
  await page.getByRole("tab", { name: "Fristen" }).click();
  await expect(page.getByText("Nicht verletzt")).toHaveCount(0);
  await page.goto("/fristen?status=OBSERVATION_GAP");
  await expect(page.getByRole("row").nth(1)).toContainText("Unbekannt");
  await expect(page.getByRole("row").nth(1)).not.toContainText("Fehlt");
});

test("an open dialog does not overwrite the decision of a colleague", async ({ page, browser }) => {
  await signIn(page, "support", work());
  const incident = await anyCase(page, 1);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  await live(page);
  await page.getByRole("button", { name: "Zuweisen" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();

  const other = await (await browser.newContext()).newPage();
  const csrf = await signIn(other, "beratung", work());
  const assigned = await command(other, csrf, `/incidents/${incident.incident_key}/assign`, {
    team: "Integrationsteam",
    expected_version: incident.version,
  });
  expect(assigned.status()).toBe(200);
  await expect(page.getByTestId("layer-incident")).toContainText("Integrationsteam");

  await dialog.getByRole("button", { name: "Zuweisung speichern" }).click();
  await expect(dialog).toContainText("Die Ansicht ist jetzt aktuell");
  await expect(dialog.getByLabel("Team")).toHaveValue("Integrationsteam");
  const after = await api<Detail>(other, `/incidents/${incident.incident_key}`);
  expect(after.incident.owner_team).toBe("Integrationsteam");
  await other.context().close();
});

test("a choice in the dialog survives a conflict and ends with the dialog", async ({ page, browser }) => {
  await signIn(page, "support", work());
  const incident = await anyCase(page, 3);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  await live(page);
  const dialog = page.getByRole("dialog");
  const team = dialog.getByLabel("Team");
  const person = dialog.getByLabel("Person");
  const choice = incident.owner_team === "IT-Betrieb" ? "Integrationsteam" : "IT-Betrieb";

  await page.getByRole("button", { name: "Zuweisen" }).click();
  await team.selectOption(choice);
  await dialog.getByRole("button", { name: "Abbrechen" }).click();
  await page.getByRole("button", { name: "Zuweisen" }).click();
  await expect(team).toHaveValue(incident.owner_team);

  await team.selectOption(choice);
  const consultant = await person.locator("option", { hasText: "SAP-Beratung" }).first().getAttribute("value");
  await person.selectOption(consultant);
  const other = await (await browser.newContext()).newPage();
  const csrf = await signIn(other, "beratung", work());
  const path = `/incidents/${incident.incident_key}`;
  const comment = { text: "Rückfrage gestellt", expected_version: incident.version };
  expect((await command(other, csrf, `${path}/comments`, comment)).status()).toBe(200);

  await dialog.getByRole("button", { name: "Zuweisung speichern" }).click();
  await expect(dialog).toContainText(`Gespeichert ist jetzt: ${incident.owner_team}`);
  await expect(team).toHaveValue(choice);
  await expect(person).toHaveValue(consultant ?? "");
  await dialog.getByRole("button", { name: "Zuweisung speichern" }).click();
  await expect(dialog).toBeHidden();
  const after = await api<Detail>(other, path);
  expect([after.incident.owner_team, after.incident.assignee_id]).toEqual([choice, consultant]);
  await other.context().close();
});

test("the end of one action does not close the dialog of the next one", async ({ page }) => {
  await signIn(page, "admin", work());
  const incident = await anyCase(page, 4);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  await live(page);
  const dialog = page.getByRole("dialog");

  // The command has succeeded, but the screen is still loading when the person goes on.
  let release = () => {};
  const loaded = new Promise<void>((resolve) => (release = resolve));
  let held = 0;
  await page.route(`**/api/v1/incidents/${incident.incident_key}`, async (route) => {
    held += 1;
    await loaded;
    await route.continue();
  });
  await page.getByRole("button", { name: "Störung annehmen" }).click();
  await expect.poll(() => held).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Zuweisen" }).click();
  await expect(dialog).toBeVisible();
  release();
  await expect(page.getByRole("button", { name: "Bearbeitung beginnen", includeHidden: true })).toBeEnabled();
  await page.waitForTimeout(300);
  await expect(dialog).toBeVisible();

  // The browser reports a closed dialog a moment later. The next one is open by then.
  await page.evaluate(() => {
    const buttons = [...document.querySelectorAll("button")];
    const comment = buttons.find((button) => button.textContent === "Kommentieren");
    const shown = document.querySelector("dialog[open]");
    if (!shown || !comment) throw new Error("The page has changed");
    new MutationObserver((_, observer) => {
      observer.disconnect();
      comment.click();
    }).observe(shown, { attributeFilter: ["open"] });
  });
  await dialog.getByRole("button", { name: "Abbrechen" }).click();
  await expect(dialog).toContainText("Kommentar hinzufügen");
  await page.waitForTimeout(300);
  await expect(dialog).toContainText("Kommentar hinzufügen");
});

test("a command whose answer was lost takes effect only once", async ({ page }) => {
  await signIn(page, "support", work());
  const incident = await anyCase(page, 2);
  await page.goto(`/stoerungen/${incident.incident_key}`);
  let lost = 0;
  await page.route("**/comments", async (route) => {
    if (lost++ > 0) return route.continue();
    await route.fetch(); // the server executes the command, but the answer never arrives
    await route.fulfill({ status: 502, body: "" });
  });
  await page.getByRole("button", { name: "Kommentieren" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").fill("Genau einmal gespeichert");
  await dialog.getByRole("button", { name: "Kommentar speichern" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Kommentar speichern" })).toBeEnabled();
  await dialog.getByRole("button", { name: "Kommentar speichern" }).click();
  await expect(dialog).toBeHidden();
  expect(lost).toBe(2);
  const { events } = await api<Detail>(page, `/incidents/${incident.incident_key}`);
  expect(events.filter((event) => event.comment === "Genau einmal gespeichert")).toHaveLength(1);
});

test("a hidden tab gives its connection back and catches up later", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/stoerungen");
  await live(page);
  const show = (hidden: boolean) =>
    page.evaluate((value) => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => value });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  await show(true);
  await expect(page.getByText("Live verbunden")).toHaveCount(0);
  const reloaded = page.waitForResponse((response) => response.url().includes("/api/v1/incidents"));
  await show(false);
  await reloaded;
  await live(page);
});

test("filters show exactly what is applied", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/stoerungen");
  await page.getByLabel("Zeitraum").selectOption("custom");
  await page.getByLabel("Von (einschließlich)").fill("2026-01-15T09:00");
  await expect(page).toHaveURL(/from=/);
  await page.getByRole("button", { name: "Filter zurücksetzen" }).click();
  await expect(page).not.toHaveURL(/from=/);
  await expect(page.getByLabel("Zeitraum")).toHaveValue("");
  await expect(page.getByLabel("Von (einschließlich)")).toHaveCount(0);

  // A filter from another view has no field here, but it is visible and can be removed.
  await page.goto("/nachrichten?team=Marktkommunikation&status=FAILED");
  const total = page.getByTestId("total");
  const limited = await total.textContent();
  await page.getByRole("button", { name: "Filter entfernen: Team: Marktkommunikation" }).click();
  await expect(page).not.toHaveURL(/team=/);
  await expect(total).not.toHaveText(limited ?? "");

  // A list that does not know a filter must not claim to use it.
  await page.goto("/marktkommunikation?ansicht=offen&sender=LF");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Marktkommunikation");
  await expect(page.getByTestId("total")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Filter/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Vorgänge" }).click();
  await expect(page.getByLabel("Absender")).toHaveValue("LF");

  await page.goto("/stoerungen?from=2026-01-15T08:00:00.000Z");
  const start = page.getByLabel("Von (einschließlich)");
  await start.focus();
  await page.keyboard.press("Backspace"); // the first part of the date is missing now
  await expect(page.getByText("vollständiges, gültiges Datum")).toBeVisible();
  await page.getByLabel("Bis (ausschließlich)").fill("2026-01-15T11:00");
  await expect(page).toHaveURL(/to=/);
  await expect(page.getByText("vollständiges, gültiges Datum")).toBeVisible();

  await page.goto("/stoerungen?from=gestern");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Störungsmanagement");
  await expect(failure(page).first()).toBeVisible();

  await page.goto("/stoerungen?page=99");
  await expect(page).toHaveURL(/page=1\b|stoerungen$/);
  await expect(page.getByRole("row").nth(1)).toBeVisible();
});

test("the way back from a message keeps its filters", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/nachrichten?status=FAILED");
  await page.getByRole("row").nth(1).getByRole("link").first().click();
  await page.getByRole("link", { name: "Zurück zum Nachrichtenmonitor" }).click();
  await expect(page).toHaveURL(/nachrichten\?status=FAILED/);
});

test("a failed sign-out is reported", async ({ page }) => {
  await signIn(page, "beratung", story());
  await page.goto("/");
  await page.route("**/auth/logout", (route) => route.fulfill({ status: 502, body: "" }));
  await page.getByRole("button", { name: "Abmelden" }).click();
  await expect(failure(page).first()).toBeVisible();
  await expect(page).not.toHaveURL(/anmelden/);
});

test("the open phone menu keeps the keyboard focus inside", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "support", read());
  await page.goto("/");
  await page.getByRole("button", { name: "Menü öffnen" }).press("Enter");
  await expect(page.getByRole("button", { name: "Menü schließen" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("navigation").getByRole("link").first()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Menü öffnen" })).toBeFocused();
});
