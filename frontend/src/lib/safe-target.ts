/** Only paths of this application, so a crafted link cannot send people elsewhere after signing in. */
export function safeTarget(value: string | null): string {
  if (!value) return "/";
  try {
    const url = new URL(value, "http://local.invalid");
    // "/.//host" resolves to the path "//host", which the browser would read as another server.
    const local = url.origin === "http://local.invalid" && value.startsWith("/") && !url.pathname.startsWith("//");
    return local ? url.pathname + url.search : "/";
  } catch {
    return "/";
  }
}
