"use client";

import {
  ArrowsLeftRightIcon,
  BellIcon,
  ChartBarIcon,
  ChatCircleTextIcon,
  ClockCountdownIcon,
  EnvelopeSimpleIcon,
  FileTextIcon,
  FlowArrowIcon,
  FlaskIcon,
  HouseIcon,
  type Icon,
  ListIcon,
  ListMagnifyingGlassIcon,
  PlugsConnectedIcon,
  SignOutIcon,
  UsersIcon,
  WarningDiamondIcon,
  XIcon,
} from "@phosphor-icons/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { Button, ErrorNotice } from "@/components/ui";
import { ApiError, type Schemas, send } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { roles } from "@/lib/labels";
import { useSession } from "@/lib/session";

type Role = Schemas["Role"];
const TECHNICAL: Role[] = ["ADMIN", "SAP_CONSULTANT", "IT_SUPPORT", "AUDITOR"];

const sections: { href: string; name: string; icon: Icon; roles?: Role[] }[] = [
  { href: "/", name: "Übersicht", icon: HouseIcon },
  { href: "/stoerungen", name: "Störungsmanagement", icon: WarningDiamondIcon },
  { href: "/prozesse", name: "Prozessmonitor", icon: FlowArrowIcon },
  { href: "/nachrichten", name: "Nachrichtenmonitor", icon: EnvelopeSimpleIcon },
  { href: "/marktkommunikation", name: "Marktkommunikation", icon: ArrowsLeftRightIcon },
  { href: "/fristen", name: "Fristen & SLA", icon: ClockCountdownIcon },
  { href: "/fehleranalyse", name: "Fehleranalyse", icon: ChartBarIcon },
  { href: "/assistent", name: "KI-Assistent", icon: ChatCircleTextIcon },
  { href: "/schnittstellen", name: "Schnittstellen", icon: PlugsConnectedIcon, roles: TECHNICAL },
  { href: "/berichte", name: "Berichte", icon: FileTextIcon },
  { href: "/audit", name: "Audit-Protokoll", icon: ListMagnifyingGlassIcon, roles: TECHNICAL },
  { href: "/benutzer", name: "Benutzerverwaltung", icon: UsersIcon, roles: ["ADMIN"] },
];

export function Shell({ children }: { children: ReactNode }) {
  const { me, live } = useSession();
  const [menuOpen, setMenuOpen] = useState(false);
  const pathname = usePathname();
  const toggle = useRef<HTMLButtonElement>(null);
  const closer = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    closer.current?.focus();
    const button = toggle.current;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    // The wide layout shows the menu permanently; the content must then not stay out of reach.
    const wide = window.matchMedia("(min-width: 64rem)");
    const widened = () => setMenuOpen(false);
    window.addEventListener("keydown", close);
    wide.addEventListener("change", widened);
    return () => {
      window.removeEventListener("keydown", close);
      wide.removeEventListener("change", widened);
      // Only now is the content behind the menu reachable again.
      button?.focus();
    };
  }, [menuOpen]);

  return (
    <div className="lg:grid lg:grid-cols-[15rem_1fr]">
      <a
        href="#inhalt"
        className="sr-only rounded-md bg-accent px-3 py-2 text-on-accent focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50"
      >
        Zum Inhalt springen
      </a>
      <aside
        className={`border-line bg-surface lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto lg:border-r ${
          menuOpen ? "fixed inset-0 z-40 overflow-y-auto" : "max-lg:hidden"
        }`}
      >
        <div className="flex items-center justify-between px-4 py-3">
          <Link href="/" onClick={() => setMenuOpen(false)} className="text-base font-semibold">
            Integrationsmonitor
            <span className="block text-xs font-normal text-muted">Marktprozesse Strom</span>
          </Link>
          <button
            ref={closer}
            type="button"
            aria-label="Menü schließen"
            onClick={() => setMenuOpen(false)}
            className="rounded-md p-2 hover:bg-raised lg:hidden"
          >
            <XIcon aria-hidden size={20} />
          </button>
        </div>
        <nav aria-label="Hauptnavigation" className="px-2 pb-4">
          <ul className="space-y-0.5">
            {sections
              .filter((section) => !section.roles || section.roles.includes(me.role))
              .map(({ href, name, icon: SectionIcon }) => {
                const current = href === "/" ? pathname === "/" : pathname.startsWith(href);
                return (
                  <li key={href}>
                    <Link
                      href={href}
                      onClick={() => setMenuOpen(false)}
                      aria-current={current ? "page" : undefined}
                      className={`flex items-center gap-2 rounded-md px-2 py-2 transition-colors duration-200 ease-settle ${
                        current ? "bg-accent-soft font-semibold text-accent" : "hover:bg-raised"
                      }`}
                    >
                      <SectionIcon aria-hidden size={18} weight={current ? "fill" : "regular"} />
                      {name}
                    </Link>
                  </li>
                );
              })}
          </ul>
        </nav>
        <p className="mt-auto px-4 pb-4 text-xs text-muted">
          Unabhängiges Portfolioprojekt ohne Verbindung zu SAP oder Marktpartnern.{" "}
          <Link href="/hinweise" onClick={() => setMenuOpen(false)} className="underline">
            Hinweise und Datenschutz
          </Link>
        </p>
      </aside>

      <div className="min-w-0" inert={menuOpen}>
        <header className="sticky top-0 z-30 flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-surface px-4 py-2">
          <button
            ref={toggle}
            type="button"
            aria-label="Menü öffnen"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(true)}
            className="rounded-md p-2 hover:bg-raised lg:hidden"
          >
            <ListIcon aria-hidden size={20} />
          </button>
          {me.simulation && (
            <span
              data-testid="simulation"
              className="inline-flex items-center gap-1 rounded-md bg-warning-soft px-2 py-1 text-xs font-semibold text-warning"
            >
              <FlaskIcon aria-hidden size={14} weight="bold" />
              Simulation
            </span>
          )}
          <span className="text-xs text-muted" data-testid="clock">
            {me.clock_mode === "demo" ? "Demozeit" : "Datenstand"}{" "}
            <time dateTime={me.now} className="font-medium text-ink">
              {formatDateTime(me.now)}
            </time>
          </span>
          <span role="status" className="text-xs text-muted max-sm:hidden">
            {live ? "Live verbunden" : "Abruf alle 20 Sekunden"}
          </span>
          <div className="ml-auto flex items-center gap-2">
            <WorkspaceSwitch />
            <Link
              href="/mitteilungen"
              aria-label="Mitteilungen"
              title="Mitteilungen"
              className="rounded-md p-2 hover:bg-raised"
            >
              <BellIcon aria-hidden size={18} />
            </Link>
            <Account />
          </div>
        </header>
        <main id="inhalt" tabIndex={-1} className="mx-auto max-w-screen-2xl p-4 outline-none lg:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}

function WorkspaceSwitch() {
  const { me } = useSession();
  const [error, setError] = useState<unknown>();
  if (me.workspaces.length < 2) {
    return <span className="text-xs text-muted max-md:hidden">{me.workspace.name}</span>;
  }
  return (
    <>
      {error !== undefined && <ErrorNotice error={error} />}
      <select
        aria-label="Arbeitsbereich"
        value={me.workspace.key}
        onChange={async (event) => {
          setError(undefined);
          try {
            await send("POST", "/auth/workspace", { workspace: event.target.value });
            // A full load: nothing of the previous workspace may stay in the cache.
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            window.location.assign("/");
          } catch (reason) {
            setError(reason);
          }
        }}
        className="max-w-44 rounded-md border border-field bg-surface px-2 py-1 text-xs"
      >
        {me.workspaces.map((workspace) => (
          <option key={workspace.key} value={workspace.key}>
            {workspace.name}
          </option>
        ))}
      </select>
    </>
  );
}

function Account() {
  const { me } = useSession();
  const [error, setError] = useState<unknown>();
  return (
    <div className="flex items-center gap-2">
      {error !== undefined && <ErrorNotice error={error} />}
      <span className="text-right text-xs max-md:hidden">
        <span className="block font-medium">{me.display_name}</span>
        <span className="text-muted" data-testid="role">
          {roles[me.role]}
          {me.team && me.role === "FACHBEREICH" ? `, ${me.team}` : ""}
        </span>
      </span>
      <Button
        size="small"
        onClick={async () => {
          setError(undefined);
          try {
            await send("POST", "/auth/logout");
          } catch (reason) {
            if (!(reason instanceof ApiError && reason.status === 401)) return setError(reason);
          }
          // A full load also discards everything that was cached for this person.
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination
          window.location.assign("/anmelden");
        }}
      >
        <SignOutIcon aria-hidden size={14} />
        Abmelden
      </Button>
    </div>
  );
}

