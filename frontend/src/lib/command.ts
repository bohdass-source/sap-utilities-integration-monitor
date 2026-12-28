import { useRef, useState } from "react";
import { useSWRConfig } from "swr";

import { ApiError, randomKey, send } from "./api";

type Body = Record<string, unknown>;
export interface Request {
  call: string;
  key: string;
  body: Body | undefined;
}

/**
 * Without a definite answer nobody knows whether the server has executed a command. The same command
 * therefore goes out again unchanged: same key and same version, so that it takes effect only once.
 *
 * ``identity`` tells what makes it the same command if the body contains values that move with the clock.
 */
export function prepare(
  unanswered: Request | undefined,
  method: string,
  path: string,
  body?: Body,
  identity: Body | undefined = body,
): Request {
  const content = { ...identity, expected_version: undefined };
  const call = JSON.stringify([method, path, content]);
  return unanswered?.call === call ? unanswered : { call, key: randomKey(), body };
}

/** A gateway error says nothing about the command; every other answer comes from the application. */
export const isDefinite = (reason: unknown): boolean => reason instanceof ApiError && reason.status < 500;

export type Outcome = "done" | "refused" | "unanswered";

/** Runs a command, reloads everything on screen, and keeps the reason when the server refuses. */
export function useCommand() {
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const unanswered = useRef<Request>(undefined);

  async function run(method: "POST" | "PATCH", path: string, body?: Body, identity?: Body): Promise<Outcome> {
    const request = prepare(unanswered.current, method, path, body, identity);
    unanswered.current = request;
    setBusy(true);
    setError(undefined);
    try {
      await send(method, path, request.body, request.key);
      unanswered.current = undefined;
      return "done";
    } catch (reason) {
      setError(reason);
      if (!isDefinite(reason)) return "unanswered";
      unanswered.current = undefined;
      return "refused";
    } finally {
      // Also after a refusal: a version conflict means that the screen is out of date.
      await mutate((key) => typeof key === "string").catch(() => undefined);
      setBusy(false);
    }
  }
  return { busy, error, run, reset: () => setError(undefined) };
}

export type Command = ReturnType<typeof useCommand>;
