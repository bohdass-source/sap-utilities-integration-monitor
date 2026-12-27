/** Only paths of this application, so a crafted link cannot send people elsewhere after signing in. */
export function safeTarget(value: string | null): string {
  if (!value) return "/";
  try {
    const url = new URL(value, "http://local.invalid");
    return url.origin === "http://local.invalid" && value.startsWith("/") ? url.pathname + url.search : "/";
  } catch {
    return "/";
  }
}
