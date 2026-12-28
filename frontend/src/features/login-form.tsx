"use client";

import { useSearchParams } from "next/navigation";
import { type FormEvent, useState } from "react";

import { Button, Card, ErrorNotice, Field } from "@/components/ui";
import { type Schemas, send, useApi } from "@/lib/api";
import { safeTarget } from "@/lib/safe-target";

export function LoginForm() {
  const search = useSearchParams();
  const { data: options } = useApi<Schemas["LoginOptions"]>("/auth/options");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [missing, setMissing] = useState<{ username: boolean; password: boolean }>();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const username = String(form.get("username")).trim();
    const password = String(form.get("password"));
    setMissing({ username: !username, password: !password });
    if (!username || !password) return;
    setBusy(true);
    setError(undefined);
    try {
      await send<Schemas["MeOut"]>("POST", "/auth/login", { username, password });
      window.location.assign(safeTarget(search.get("ziel")));
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit} noValidate className="space-y-3">
        <Field label="Benutzername" error={missing?.username ? "Bitte geben Sie den Benutzernamen ein." : null}>
          {(props) => <input {...props} name="username" autoComplete="username" autoCapitalize="none" autoFocus />}
        </Field>
        <Field label="Kennwort" error={missing?.password ? "Bitte geben Sie das Kennwort ein." : null}>
          {(props) => <input {...props} name="password" type="password" autoComplete="current-password" />}
        </Field>
        {error !== undefined && <ErrorNotice error={error} />}
        <Button type="submit" variant="primary" busy={busy} className="w-full">
          Anmelden
        </Button>
        {options?.demo && (
          <p className="text-xs text-muted">
            Simulation mit fiktiven Unternehmen und Daten. Demozugänge: admin, beratung, support, fachbereich, audit. Das Kennwort steht in der Datei .env unter
            DEMO_USER_PASSWORD.
          </p>
        )}
      </form>
    </Card>
  );
}
