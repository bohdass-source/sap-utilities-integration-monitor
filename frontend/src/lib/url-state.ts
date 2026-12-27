"use client";

import { useSearchParams } from "next/navigation";
import { useMemo } from "react";

type Changes = Record<string, string | number | null | undefined>;

/**
 * Starts from the live address, not from the last rendered one: the router updates its hooks later,
 * so of two quick changes the second would otherwise undo the first.
 */
function set(changes: Changes): void {
  const next = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === undefined || value === "") next.delete(key);
    else next.set(key, String(value));
  }
  const text = next.toString();
  window.history.replaceState(null, "", text ? `?${text}` : window.location.pathname);
}

/** Filters, sorting and pages live in the address, so every view can be linked and restored. */
export function useUrlState(): { values: Record<string, string>; set: (changes: Changes) => void } {
  const search = useSearchParams();
  const values = useMemo(() => Object.fromEntries(search.entries()), [search]);
  return { values, set };
}
