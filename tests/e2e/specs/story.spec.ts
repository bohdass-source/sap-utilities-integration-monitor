import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

import { api, command, confirmDialog, MAIN, openCase, signIn, story } from "../helpers";

interface IncidentPage {
  total: number;
  items: { incident_key: string; status: string; version: number }[];
}
interface Detail {
  incident: { status: string; version: number };
  events: { kind: string; to_status: string | null; actor: string }[];
}

let key = "";

test.describe.configure({ mode: "serial" });

test("operator finds the case with filters and reads the evidence @smoke", async ({ page }) => {
  await signIn(page, "support", story());
  await page.goto("/stoerungen");
  await expect(page.getByTestId("simulation")).toBeVisible();
  await page.getByLabel("Prozess", { exact: true }).selectOption("Lieferantenwechsel");
  await page.getByLabel("Fehlerart", { exact: true }).selectOption("MISSING_MALO_ID");
  await page.getByRole("searchbox").fill(MAIN);
  await page.getByRole("button", { name: "Suchen" }).click();
  await expect(page).toHaveURL(new RegExp(`q=${MAIN}`));
  await expect(page.getByTestId("total")).toContainText("1");
  await page.getByRole("row").filter({ hasText: MAIN }).getByRole("link").first().click();

  await expect(page.getByTestId("process-id")).toHaveText(MAIN);
  await expect(page.getByTestId("layer-technical")).toContainText("Fehlgeschlagen");
  await expect(page.getByTestId("layer-technical")).toContainText("422");
  await expect(page.getByTestId("layer-business")).toContainText("Blockiert");
  await expect(page.getByTestId("layer-incident")).toContainText("Offen");
  await expect(page.getByTestId("retries")).toContainText("davon 3 Wiederholungen durch die Quelle");
  await expect(page.getByTestId("retries")).toContainText("Der Monitor hat nichts gesendet.");

  await page.getByRole("tab", { name: "Nachweise" }).click();
  const evidence = page.getByTestId("evidence");
  for (const id of ["EV-0482-03", "EV-0482-04", "EV-0482-07"]) await expect(evidence).toContainText(id);

  await page.getByRole("tab", { name: /Alle Störungen/ }).click();
  await expect(page.getByTestId("incidents").getByRole("listitem")).toHaveCount(1);
  const listed = await api<IncidentPage>(page, `/incidents?q=${MAIN}`);
  expect(listed.total).toBe(1);
  key = listed.items[0]?.incident_key ?? "";
});

test("operator assigns the incident and opens the explanation", async ({ page }) => {
  await signIn(page, "support", story());
  await openCase(page);
  await page.getByRole("button", { name: "Zuweisen" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Team").selectOption("Integrationsteam");
  await dialog.getByRole("button", { name: "Zuweisung speichern" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("layer-incident")).toContainText("Bearbeitung:");

  await page.getByRole("button", { name: "Störung annehmen" }).click();
  await page.getByRole("button", { name: "Bearbeitung beginnen" }).click();
  await expect(page.getByTestId("layer-incident")).toContainText("In Bearbeitung");

  await page.getByRole("button", { name: "Warum ist der Lieferantenwechsel blockiert?" }).click();
  const explanation = page.getByTestId("explanation");
  await expect(explanation).toContainText("Regelbasierte Erklärung");
  await expect(explanation).toContainText("In der Folgeanfrage fehlte die MaLo-ID.");
  await expect(explanation.getByRole("link", { name: "EV-0482-04" })).toBeVisible();
  await page.getByRole("button", { name: "Ist eine Wiederholung sinnvoll?" }).click();
  await expect(explanation).toContainText("Nein");
});

test("corrected input alone does not complete the case", async ({ page }) => {
  await signIn(page, "admin", story());
  await openCase(page);
  await page.getByRole("button", { name: /korrigierte/i }).click();
  await expect(page.getByTestId("layer-technical")).toContainText("Technisch zugestellt");
  await expect(page.getByTestId("layer-technical")).toContainText("HTTP 200");
  await expect(page.getByTestId("layer-technical")).not.toContainText("422");
  await expect(page.getByTestId("layer-business")).toContainText("Wartet auf Antwort");
  await expect(page.getByTestId("next-step")).toContainText("Die Bestätigung des Marktpartners fehlt noch.");
  await expect(page.getByTestId("layer-incident")).toContainText("In Bearbeitung");
});

test("business confirmation arrives separately", async ({ page }) => {
  await signIn(page, "admin", story());
  await openCase(page);
  await page.getByRole("button", { name: /bestätig/i }).click();
  await expect(page.getByTestId("layer-business")).toContainText("Abgeschlossen");
  await expect(page.getByTestId("next-step")).toContainText("EV-0482-09");
  // The system never closes an incident on its own.
  await expect(page.getByTestId("layer-incident")).toContainText("In Bearbeitung");
});

test("staff documents the solution, the consultant closes", async ({ page }) => {
  await signIn(page, "support", story());
  await openCase(page);
  await page.getByRole("button", { name: "Lösung dokumentieren" }).click();
  await confirmDialog(page, "Als gelöst markieren", "Zuordnung der MaLo-ID ergänzt, neue Fassung geprüft.");
  await expect(page.getByTestId("layer-incident")).toContainText("Gelöst");
  await expect(page.getByRole("button", { name: "Prüfen und schließen" })).toHaveCount(0);

  await signIn(page, "beratung", story());
  await openCase(page);
  await page.getByRole("button", { name: "Prüfen und schließen" }).click();
  await confirmDialog(page, "Störung schließen", "Bestätigung des Netzbetreibers liegt vor.");
  await expect(page.getByTestId("layer-incident")).toContainText("Geschlossen");
});

test("report equals the API and the history", async ({ page }) => {
  await signIn(page, "support", story());
  const detail = await api<Detail>(page, `/incidents/${key}`);
  expect(detail.incident.status).toBe("CLOSED");
  expect(detail.events.filter((e) => e.kind === "STATUS_CHANGED").map((e) => e.to_status).sort()).toEqual(
    ["ACKNOWLEDGED", "CLOSED", "IN_PROGRESS", "RESOLVED"],
  );

  await page.goto("/berichte?status=CLOSED");
  const listed = await api<IncidentPage>(page, "/incidents?status=CLOSED&page_size=100");
  await expect(page.getByTestId("report-preview")).toContainText(`${listed.total} Störungen`);
  const csv = await createReport(page, "CSV erstellen");
  expect(csv).toContain("Simulation");
  const rows = csv.split(/\r?\n/).filter((line) => /^"?INC-/.test(line));
  expect(rows).toHaveLength(listed.total);
  for (const item of listed.items) expect(csv).toContain(item.incident_key);
  expect(rows.find((row) => row.includes(key))).toContain(MAIN);
});

async function createReport(page: Page, button: string): Promise<string> {
  await page.getByRole("button", { name: button }).click();
  const link = page.getByRole("link", { name: "Herunterladen" }).first();
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toContain("simulation");
  return readFileSync(await download.path(), "utf8");
}

test("auditor reads everything and changes nothing @smoke", async ({ page }) => {
  const csrf = await signIn(page, "audit", story());
  await openCase(page);
  for (const name of ["Zuweisen", "Kommentieren", "Störung annehmen", "Lösung dokumentieren", "Prüfen und schließen"]) {
    await expect(page.getByRole("button", { name })).toHaveCount(0);
  }
  await page.goto("/berichte");
  await expect(page.getByRole("heading", { name: "Erstellte Berichte" })).toBeVisible();
  await expect(page.getByRole("button", { name: "CSV erstellen" })).toHaveCount(0);

  const { items } = await api<IncidentPage>(page, `/incidents?q=${MAIN}`);
  const incident = items[0];
  expect(incident).toBeDefined();
  const path = `/incidents/${incident?.incident_key}`;
  const version = { expected_version: incident?.version };
  const attempts = [
    command(page, csrf, `${path}/assign`, { team: "IT-Betrieb", ...version }),
    command(page, csrf, `${path}/transition`, { target: "ACKNOWLEDGED", ...version }),
    command(page, csrf, `${path}/comments`, { text: "Versuch", ...version }),
    command(page, csrf, "/reports", { format: "csv", filters: {} }),
    command(page, csrf, "/demo/scenarios/MAIN/advance", { expected_step: 1 }),
  ];
  for (const response of await Promise.all(attempts)) expect(response.status()).toBe(403);
  const after = await api<Detail>(page, path);
  expect(after.incident.version).toBe(incident?.version);
});
