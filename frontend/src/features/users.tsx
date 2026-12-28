"use client";

import { type FormEvent, useState } from "react";

import { Table } from "@/components/table";
import { Badge, Button, Card, Dialog, ErrorNotice, Field, Loaded, PageHeader } from "@/components/ui";
import { type Schemas, useApi } from "@/lib/api";
import { type Command, useCommand } from "@/lib/command";
import { formatDuration } from "@/lib/format";
import { roles } from "@/lib/labels";

type User = Schemas["UserOut"];

export function Users() {
  const users = useApi<Schemas["UserList"]>("/users");
  const [open, setOpen] = useState<"new" | "policy" | User | null>(null);
  const command = useCommand();
  const close = () => {
    setOpen(null);
    command.reset();
  };
  const run = async (...request: Parameters<Command["run"]>) => {
    if ((await command.run(...request)) === "done") close();
  };
  const editing = open !== null && typeof open === "object" ? open : null;

  const submitUser = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const common = { role: form.get("role"), team: form.get("team") || null };
    if (editing) {
      void run("PATCH", `/users/${editing.id}`, {
        ...common,
        is_active: form.get("is_active") === "on",
        expected_version: editing.version,
      });
    } else {
      void run("POST", "/users", {
        ...common,
        username: String(form.get("username")).trim(),
        display_name: String(form.get("display_name")).trim(),
        password: form.get("password"),
      });
    }
  };

  return (
    <>
      <PageHeader title="Benutzerverwaltung" intro="Zugänge, Rollen und Teams in diesem Arbeitsbereich.">
        <Button variant="primary" onClick={() => setOpen("new")}>
          Benutzer anlegen
        </Button>
      </PageHeader>
      <Card flush className="mb-4">
        <Loaded result={users}>
          {(data) => (
            <Table
              caption="Benutzer"
              rows={data.items}
              rowKey={(row) => row.id}
              columns={[
                {
                  header: "Name",
                  cell: (row) => (
                    <>
                      {row.display_name}
                      <span className="block text-xs text-muted">{row.username}</span>
                    </>
                  ),
                },
                { header: "Rolle", cell: (row) => roles[row.role] },
                { header: "Team", cell: (row) => row.team ?? "Kein Team" },
                {
                  header: "Zugang",
                  cell: (row) => (
                    <Badge
                      label={
                        row.is_active
                          ? { text: "Aktiv", tone: "ok", icon: "check" }
                          : { text: "Gesperrt", tone: "neutral", icon: "lock" }
                      }
                    />
                  ),
                },
                {
                  header: "Aktion",
                  cell: (row) => (
                    <Button size="small" aria-label={`${row.display_name} bearbeiten`} onClick={() => setOpen(row)}>
                      Bearbeiten
                    </Button>
                  ),
                },
              ]}
            />
          )}
        </Loaded>
      </Card>
      <Policies onNew={() => setOpen("policy")} />

      <Dialog
        title={editing ? `${editing.display_name} bearbeiten` : "Benutzer anlegen"}
        open={open === "new" || editing !== null}
        onClose={close}
      >
        <form onSubmit={submitUser} className="space-y-3">
          {!editing && (
            <>
              <Field label="Name">
                {(props) => <input {...props} name="display_name" required minLength={2} maxLength={100} />}
              </Field>
              <Field label="Benutzername" hint="Kleinbuchstaben, Ziffern, Punkt, Unterstrich, Bindestrich">
                {(props) => (
                  <input {...props} name="username" required minLength={3} maxLength={60} pattern="[a-z0-9._\-]+" autoComplete="off" />
                )}
              </Field>
              <Field label="Startkennwort" hint="Mindestens 12 Zeichen">
                {(props) => (
                  <input {...props} name="password" type="password" required minLength={12} maxLength={200} autoComplete="new-password" />
                )}
              </Field>
            </>
          )}
          <RoleFields user={editing} />
          {editing && (
            <label className="flex items-center gap-2">
              <input type="checkbox" name="is_active" defaultChecked={editing.is_active} />
              Zugang aktiv. Ohne Haken wird die Person sofort abgemeldet.
            </label>
          )}
          <DialogFooter command={command} close={close} button="Speichern" />
        </form>
      </Dialog>

      <Dialog title="Neue Fristenregel" open={open === "policy"} onClose={close}>
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const seconds = (name: string) => Number(form.get(name)) * 60;
            void run("POST", "/policies", {
              warn_after_seconds: seconds("warn"),
              breach_after_seconds: seconds("breach"),
              escalate_after_seconds: seconds("escalate"),
              note: String(form.get("note")).trim(),
            });
          }}
        >
          <p className="text-muted">
            Die neue Version gilt für Wartezeiten, die ab jetzt beginnen. Laufende Fristen behalten ihre Version.
          </p>
          {(
            [
              ["warn", "Warnung nach Minuten", 10],
              ["breach", "Verletzung nach Minuten", 15],
              ["escalate", "Eskalation nach Minuten", 60],
            ] as const
          ).map(([name, label, value]) => (
            <Field key={name} label={label}>
              {(props) => <input {...props} name={name} type="number" min={1} max={43200} defaultValue={value} required />}
            </Field>
          ))}
          <Field label="Begründung" hint="Mindestens 10 Zeichen">
            {(props) => <textarea {...props} name="note" rows={2} required minLength={10} maxLength={300} />}
          </Field>
          <DialogFooter command={command} close={close} button="Regel anlegen" />
        </form>
      </Dialog>
    </>
  );
}

function RoleFields({ user }: { user: User | null }) {
  const { data: meta } = useApi<Schemas["MetaOut"]>("/meta");
  const [role, setRole] = useState<string>(user?.role ?? "IT_SUPPORT");
  return (
    <>
      <Field label="Rolle">
        {(props) => (
          <select {...props} name="role" value={role} onChange={(event) => setRole(event.target.value)}>
            {Object.entries(roles).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Team" hint={role === "FACHBEREICH" ? "Bestimmt, welche Störungen sichtbar sind." : undefined}>
        {(props) => (
          <select {...props} name="team" defaultValue={user?.team ?? ""} required={role === "FACHBEREICH"}>
            <option value="">Kein Team</option>
            {/* Until the list has arrived, the present team stays selectable and is not lost on saving. */}
            {(meta?.teams ?? (user?.team ? [user.team] : [])).map((team) => (
              <option key={team}>{team}</option>
            ))}
          </select>
        )}
      </Field>
    </>
  );
}

function DialogFooter({ command, close, button }: { command: Command; close: () => void; button: string }) {
  return (
    <>
      {command.error !== undefined && <ErrorNotice error={command.error} />}
      <div className="flex justify-end gap-2">
        <Button onClick={close}>Abbrechen</Button>
        <Button type="submit" variant="primary" busy={command.busy}>
          {button}
        </Button>
      </div>
    </>
  );
}

function Policies({ onNew }: { onNew: () => void }) {
  const policies = useApi<Schemas["PolicyList"]>("/policies");
  return (
    <Card
      title="Interne Fristenregeln"
      flush
      action={
        <Button size="small" onClick={onNew}>
          Neue Version
        </Button>
      }
    >
      <Loaded result={policies} rows={2}>
        {(data) => (
          <Table
            caption="Interne Fristenregeln"
            rows={data.items}
            rowKey={(row) => row.version}
            columns={[
              { header: "Version", cell: (row) => row.version },
              { header: "Warnung", cell: (row) => formatDuration(row.warn_after_seconds) },
              { header: "Verletzung", cell: (row) => formatDuration(row.breach_after_seconds) },
              { header: "Eskalation", cell: (row) => formatDuration(row.escalate_after_seconds) },
              { header: "Begründung", cell: (row) => row.note },
            ]}
          />
        )}
      </Loaded>
    </Card>
  );
}
