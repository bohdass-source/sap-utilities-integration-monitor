"use client";

import { WarningCircleIcon, XIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { type ComponentProps, type ReactNode, useEffect, useId, useRef } from "react";

import { buttonClass, type ButtonLook, motion } from "@/components/button-class";
import { icons } from "@/components/icons";
import { ApiError } from "@/lib/api";
import type { Label, Tone } from "@/lib/labels";

const tones: Record<Tone, string> = {
  critical: "bg-critical-soft text-critical",
  warning: "bg-warning-soft text-warning",
  ok: "bg-ok-soft text-ok",
  info: "bg-info-soft text-info",
  neutral: "bg-neutral-soft text-neutral",
};

/** Meaning is carried by icon and wording; the colour only supports it. */
export function Badge({ label }: { label: Label }) {
  const Icon = icons[label.icon];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap ${tones[label.tone]}`}
    >
      <Icon aria-hidden size={14} weight="bold" className="shrink-0" />
      {label.text}
    </span>
  );
}

export function Button({
  variant,
  size,
  busy = false,
  children,
  disabled,
  className = "",
  ...rest
}: ComponentProps<"button"> & ButtonLook & { busy?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={`${buttonClass({ variant, size })} ${className}`}
    >
      {busy ? "Bitte warten …" : children}
    </button>
  );
}

export function Card({
  title,
  action,
  children,
  flush = false,
  className = "",
  ...rest
}: Omit<ComponentProps<"section">, "title"> & { title?: ReactNode; action?: ReactNode; flush?: boolean }) {
  const id = useId();
  return (
    <section
      {...rest}
      aria-labelledby={title ? id : undefined}
      className={`rounded-lg border border-line bg-surface ${className}`}
    >
      {title && (
        <header className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3 pb-2">
          <h2 id={id} className="text-base font-semibold">
            {title}
          </h2>
          {action}
        </header>
      )}
      <div className={flush ? "" : `px-4 pb-4 ${title ? "" : "pt-4"}`}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  intro,
  children,
}: {
  title: ReactNode;
  intro?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold">{title}</h1>
        {intro && <p className="mt-1 max-w-3xl text-muted">{intro}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

const fieldClass = `w-full rounded-md border border-field bg-surface px-3 py-2 text-sm text-ink aria-invalid:border-critical ${motion}`;

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string | null;
  children: (props: {
    id: string;
    className: string;
    "aria-describedby"?: string;
    "aria-invalid"?: true;
  }) => ReactNode;
}) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-muted">
        {label}
      </label>
      {children({
        id,
        className: fieldClass,
        ...(note ? { "aria-describedby": `${id}-note` } : {}),
        ...(error ? { "aria-invalid": true as const } : {}),
      })}
      {note && (
        <p id={`${id}-note`} className={`mt-1 text-xs ${error ? "text-critical" : "text-muted"}`}>
          {note}
        </p>
      )}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return <div className={`rounded-md px-3 py-2 text-sm ${tones[tone]}`}>{children}</div>;
}

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const known = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md bg-critical-soft px-3 py-2 text-critical">
      <WarningCircleIcon aria-hidden size={18} weight="bold" className="mt-0.5 shrink-0" />
      <div>
        <p>{known?.message ?? "Die Verbindung zum Server ist unterbrochen. Bitte versuchen Sie es erneut."}</p>
        {known?.traceId && <p className="mt-1 font-mono text-xs">Trace-ID {known.traceId}</p>}
        {onRetry && (
          <Button size="small" className="mt-2" onClick={onRetry}>
            Erneut laden
          </Button>
        )}
      </div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-4 py-8 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-muted">{children}</div>}
    </div>
  );
}

export function Skeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div data-testid="loading" role="status" className="space-y-2 p-4">
      <span className="sr-only">Daten werden geladen</span>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="h-8 animate-pulse rounded-md bg-raised" />
      ))}
    </div>
  );
}

/** Data that the server no longer grants must not stay on screen. */
export const isRefused = (error: unknown) => error instanceof ApiError && [401, 403, 404].includes(error.status);

/** Shows loading, failure and emptiness the same way everywhere; stale data stays visible on outages. */
export function Loaded<T>({
  result,
  rows,
  children,
}: {
  result: { data?: T; error?: unknown; mutate: () => unknown };
  rows?: number;
  children: (data: T) => ReactNode;
}) {
  return (
    <>
      {result.error !== undefined && (
        <div className="p-4">
          <ErrorNotice error={result.error} onRetry={() => void result.mutate()} />
        </div>
      )}
      {result.data !== undefined && !isRefused(result.error)
        ? children(result.data)
        : result.error === undefined && <Skeleton rows={rows} />}
    </>
  );
}

export function TextLink({ className = "", ...props }: ComponentProps<typeof Link>) {
  return (
    <Link
      {...props}
      className={`font-medium text-accent underline decoration-1 underline-offset-2 hover:text-accent-strong ${motion} ${className}`}
    />
  );
}

export function Dialog({
  title,
  open,
  onClose,
  children,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (open && !dialog?.open) dialog?.showModal();
    if (!open && dialog?.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      // The browser reports the end a moment later. If the page has closed it, there is nothing left to do,
      // and the next dialog may be open already. Only the Escape key still has to be told.
      onClose={() => open && onClose()}
      className="m-auto w-full max-w-lg rounded-xl border border-line bg-surface p-0 text-ink"
    >
      {open && (
        <div className="p-4">
          <div className="mb-3 flex items-start justify-between gap-3">
            <h2 id={id} className="text-lg font-semibold">
              {title}
            </h2>
            <button
              type="button"
              onClick={onClose}
              aria-label="Dialog schließen"
              className={`rounded-md p-1 hover:bg-raised ${motion}`}
            >
              <XIcon aria-hidden size={20} />
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(9rem,auto)_1fr]">
      {items.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted">{name}</dt>
          <dd className="min-w-0 break-words max-sm:mb-1">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
