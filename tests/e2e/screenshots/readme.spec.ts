import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { openCase, read, signIn, story } from "../helpers";
import { ROOT } from "../setup";

async function take(page: Page, name: string): Promise<void> {
  // Every published picture has to show that the data is simulated.
  await expect(page.getByTestId("simulation")).toBeVisible();
  await expect(page.getByTestId("loading")).toHaveCount(0);
  await page.screenshot({ path: path.join(ROOT, "docs/images", `${name}.png`), animations: "disabled" });
}

test("overview", async ({ page }) => {
  await signIn(page, "support", read());
  await page.goto("/");
  await expect(page.getByRole("row").nth(3)).toBeVisible();
  await take(page, "uebersicht");
});

test("main case", async ({ page }) => {
  await signIn(page, "support", read());
  await openCase(page);
  await expect(page.getByTestId("layer-incident")).toContainText("Offen");
  await take(page, "fall");
  await page.getByRole("button", { name: "Warum ist der Lieferantenwechsel blockiert?" }).click();
  await expect(page.getByTestId("explanation")).toContainText("Regelbasierte Erklärung");
  await page.getByTestId("explanation").scrollIntoViewIfNeeded();
  await take(page, "erklaerung");
});

test("deadlines and causes", async ({ page }) => {
  await signIn(page, "support", read());
  for (const [url, name] of [["/fristen", "fristen"], ["/fehleranalyse", "fehleranalyse"], ["/marktkommunikation", "marktkommunikation"]] as const) {
    await page.goto(url);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("load");
    await take(page, name);
  }
});

test("corrected case", async ({ page }) => {
  await signIn(page, "admin", story());
  await openCase(page);
  await page.getByRole("button", { name: /korrigierte/i }).click();
  await expect(page.getByTestId("layer-business")).toContainText("Wartet auf Antwort");
  await take(page, "korrigiert");
});

test("phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "support", read());
  await openCase(page);
  await take(page, "mobil");
});
