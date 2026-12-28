import { type APIResponse, expect, type Page } from "@playwright/test";

export const MAIN = "PROC-2026-00482";
export const story = () => process.env.E2E_STORY ?? "";
export const read = () => process.env.E2E_READ ?? "";
/** For tests that change incidents in ways the other tests must not notice. */
export const work = () => process.env.E2E_WORK ?? "";
export const password = () => process.env.DEMO_USER_PASSWORD ?? "";

type Cookies = Awaited<ReturnType<ReturnType<Page["context"]>["cookies"]>>;
const sessions = new Map<string, { cookies: Cookies; csrf: string }>();

/**
 * Signs in to one workspace and returns the CSRF token. Each user signs in once per run, because the
 * login limit of the application stays active during the tests.
 */
export async function signIn(page: Page, username: string, workspace: string): Promise<string> {
  const known = sessions.get(`${username}@${workspace}`);
  if (known) {
    await page.context().addCookies(known.cookies);
    if ((await page.request.get("/api/v1/auth/me")).ok()) return known.csrf;
  }
  // The request shares its cookies with the page.
  const response = await page.request.post("/api/v1/auth/login", {
    data: { username, password: password(), workspace },
  });
  expect(response.status(), await response.text()).toBe(200);
  const csrf = ((await response.json()) as { csrf_token: string }).csrf_token;
  sessions.set(`${username}@${workspace}`, { cookies: await page.context().cookies(), csrf });
  return csrf;
}

export async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(`/api/v1${path}`);
  expect(response.status(), path).toBe(200);
  return (await response.json()) as T;
}

export async function command(page: Page, csrf: string, path: string, data?: object): Promise<APIResponse> {
  return page.request.post(`/api/v1${path}`, {
    data: data ?? {},
    headers: { "X-CSRF-Token": csrf, "Idempotency-Key": crypto.randomUUID() },
  });
}

export async function openCase(page: Page): Promise<void> {
  await page.goto(`/prozesse/${MAIN}`);
  await expect(page.getByTestId("process-id")).toHaveText(MAIN);
}

export async function confirmDialog(page: Page, button: string, text: string): Promise<void> {
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").fill(text);
  await dialog.getByRole("button", { name: button }).click();
  await expect(dialog).toBeHidden();
}
