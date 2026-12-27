import useSWR, { type SWRConfiguration } from "swr";

import type { components } from "./api-types";

export type Schemas = components["schemas"];
export type Query = Record<string, string | number | null | undefined>;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly traceId: string,
    readonly details: Record<string, unknown>,
  ) {
    super(message);
  }
}

let csrfToken = "";

export function setCsrfToken(token: string): void {
  csrfToken = token;
}

export function apiUrl(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return `/api/v1${path}${text ? `?${text}` : ""}`;
}

async function read<T>(response: Response): Promise<T> {
  if (response.ok) return (await response.json()) as T;
  const body = (await response.json().catch(() => null)) as Partial<Schemas["ErrorOut"]> | null;
  throw new ApiError(
    response.status,
    body?.error?.code ?? "HTTP_ERROR",
    body?.error?.message_de ?? "Die Anfrage konnte nicht verarbeitet werden.",
    body?.error?.trace_id ?? "",
    body?.error?.details ?? {},
  );
}

export async function get<T>(url: string): Promise<T> {
  return read<T>(await fetch(url, { headers: { Accept: "application/json" } }));
}

/**
 * Sends a command. The caller may pass a key to repeat the same command safely, for example after a
 * lost connection; otherwise every call is a command of its own.
 */
export async function send<T>(
  method: "POST" | "PATCH",
  path: string,
  body?: unknown,
  key: string = randomKey(),
): Promise<T> {
  return read<T>(
    await fetch(apiUrl(path), {
      method,
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "Idempotency-Key": key,
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify(body ?? null),
    }),
  );
}

/** crypto.randomUUID needs a secure context, which a plain HTTP address in a local network is not. */
export function randomKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function useApi<T>(path: string | null, query?: Query, options?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path === null ? null : apiUrl(path, query), get, options);
}
