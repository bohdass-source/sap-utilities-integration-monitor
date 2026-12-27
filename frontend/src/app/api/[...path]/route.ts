import type { NextRequest } from "next/server";

/**
 * Same-origin proxy to the API. It runs per request, so the target comes from the container
 * environment and not from the build, and it streams, so server-sent events arrive immediately.
 */
export const dynamic = "force-dynamic";

const REQUEST_HEADERS = ["accept", "content-type", "cookie", "idempotency-key", "x-csrf-token"];
const RESPONSE_HEADERS = [
  "cache-control",
  "content-disposition",
  "content-type",
  "x-accel-buffering",
  "x-content-type-options",
  "x-trace-id",
];

async function proxy(request: NextRequest): Promise<Response> {
  const base = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";
  const { pathname, search } = request.nextUrl;
  // Machine events have their own credentials and never pass through the browser origin.
  if (!pathname.startsWith("/api/v1/") || pathname === "/api/v1/events") {
    return new Response(null, { status: 404 });
  }
  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  let upstream: Response;
  try {
    upstream = await fetch(new URL(pathname + search, base), {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: request.signal,
    });
  } catch {
    if (request.signal.aborted) return new Response(null, { status: 499 });
    return Response.json(
      {
        error: {
          code: "API_UNREACHABLE",
          message_de: "Der Server ist nicht erreichbar. Bitte versuchen Sie es in einem Moment erneut.",
          trace_id: "",
          details: {},
        },
      },
      { status: 502 },
    );
  }
  const answer = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) answer.set(name, value);
  }
  for (const cookie of upstream.headers.getSetCookie()) answer.append("set-cookie", cookie);
  return new Response(upstream.body, { status: upstream.status, headers: answer });
}

export { proxy as GET, proxy as POST, proxy as PATCH };
