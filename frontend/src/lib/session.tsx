"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { SWRConfig, useSWRConfig } from "swr";

import { ErrorNotice, Skeleton } from "@/components/ui";
import { ApiError, apiUrl, type Schemas, setCsrfToken, useApi } from "@/lib/api";

type Me = Schemas["MeOut"];
interface SessionValue {
  me: Me;
  live: boolean;
}

const SessionContext = createContext<SessionValue | null>(null);

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession is only available inside the signed-in area");
  return value;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  return (
    <SWRConfig
      value={{ keepPreviousData: true, revalidateOnFocus: true, shouldRetryOnError: false, dedupingInterval: 500 }}
    >
      <Gate>{children}</Gate>
    </SWRConfig>
  );
}

function Gate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const { data: me, error, mutate } = useApi<Me>("/auth/me");
  const signedOut = error instanceof ApiError && error.status === 401;
  const live = useLiveUpdates(me !== undefined && !signedOut, me?.workspace.key ?? "");

  useEffect(() => {
    if (signedOut) router.replace(`/anmelden?ziel=${encodeURIComponent(pathname + window.location.search)}`);
  }, [signedOut, router, pathname]);

  // Another tab may have signed in someone else or changed the workspace. Nothing on this page, neither
  // cached data nor an open dialog, may be used under the new identity.
  const identity = me && `${me.user_id}:${me.workspace.key}:${me.role}:${me.team}`;
  const [first, setFirst] = useState(identity);
  if (identity && !first) setFirst(identity);
  const replaced = identity !== undefined && first !== undefined && identity !== first;
  useEffect(() => {
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    if (replaced) window.location.assign("/");
  }, [replaced]);

  if (me && !replaced) setCsrfToken(me.csrf_token);
  if (me && !signedOut && !replaced) {
    return <SessionContext.Provider value={{ me, live }}>{children}</SessionContext.Provider>;
  }
  return (
    <main className="mx-auto max-w-3xl p-6">
      {error && !signedOut ? <ErrorNotice error={error} onRetry={() => void mutate()} /> : <Skeleton rows={8} />}
    </main>
  );
}

/**
 * Listens for changes and reloads what is on screen. The stream only says that something changed;
 * the data itself always comes from the normal, permission-checked queries. Without a connection the
 * page polls instead.
 */
function useLiveUpdates(enabled: boolean, workspace: string): boolean {
  const { mutate } = useSWRConfig();
  const [live, setLive] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    const reload = () => void mutate((key) => typeof key === "string");
    let pending: ReturnType<typeof setTimeout> | undefined;
    let source: EventSource | undefined;
    let reconnect: ReturnType<typeof setTimeout> | undefined;

    const open = () => {
      if (document.hidden) return;
      source = new EventSource(apiUrl("/stream"));
      source.addEventListener("ready", () => {
        setLive(true);
        // Changes may have been missed since the data was read or while the connection was down.
        reload();
      });
      source.addEventListener("change", () => {
        pending ??= setTimeout(() => {
          pending = undefined;
          reload();
        }, 400);
      });
      source.addEventListener("unauthorized", () => {
        source?.close();
        setLive(false);
        reload();
        reconnect = setTimeout(open, 5000);
      });
      source.onerror = () => {
        setLive(false);
        if (source?.readyState === EventSource.CLOSED) reconnect = setTimeout(open, 10_000);
      };
    };
    // A browser allows six connections per host over HTTP/1.1, so a tab in the background gives its own back.
    const visibility = () => {
      clearTimeout(reconnect);
      source?.close();
      setLive(false);
      open();
    };
    document.addEventListener("visibilitychange", visibility);
    open();
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      clearTimeout(pending);
      clearTimeout(reconnect);
      source?.close();
    };
  }, [enabled, workspace, mutate]);

  useEffect(() => {
    if (!enabled || live) return;
    const timer = setInterval(() => {
      if (!document.hidden) void mutate((key) => typeof key === "string");
    }, 20_000);
    return () => clearInterval(timer);
  }, [enabled, live, mutate]);

  return live;
}
