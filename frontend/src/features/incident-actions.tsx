"use client";

import { FlaskIcon } from "@phosphor-icons/react";
import { type FormEvent, type ReactNode, useState } from "react";

import { Button, Card, Dialog, ErrorNotice, Field, Notice } from "@/components/ui";
import { ApiError, type Schemas, useApi } from "@/lib/api";
import { type Command, useCommand } from "@/lib/command";
import { resolutionKinds, roles } from "@/lib/labels";
import { useSession } from "@/lib/session";

type Detail = Schemas["IncidentDetail"];
type Target = Schemas["IncidentStatus"];
type Open = "assign" | "comment" | "confirm" | Target | null;

const NEXT: Partial<Record<Target, { target: Target; text: string }>> = {
  OPEN: { target: "ACKNOWLEDGED", text: "Störung annehmen" },
  ACKNOWLEDGED: { target: "IN_PROGRESS", text: "Bearbeitung beginnen" },
  IN_PROGRESS: { target: "RESOLVED", text: "Lösung dokumentieren" },
  RESOLVED: { target: "CLOSED", text: "Prüfen und schließen" },
};

export function IncidentActions({ detail }: { detail: Detail }) {
  const { incident } = detail;
  const [open, setOpenState] = useState<Open>(null);
  // The state that the person saw when the dialog opened. A decision applies to this version only.
  const [seen, setSeen] = useState(detail);
  const setOpen = (next: Open) => {
    setSeen(detail);
    setOpenState(next);
  };
  const command = useCommand();
  const next = NEXT[incident.status as Target];
  const allowed = next && detail.allowed_transitions.includes(next.target);
  const [renew, setRenew] = useState(false);
  // After a refusal the screen is current again; the next attempt is then a decision on the new state.
  if (renew && !command.busy) {
    setRenew(false);
    setSeen(detail);
  }
  const direct = next?.target === "ACKNOWLEDGED" || next?.target === "IN_PROGRESS";
  const close = () => {
    setOpen(null);
    command.reset();
  };
  const submit = async (path: string, body: object) => {
    const outcome = await command.run("POST", `/incidents/${incident.incident_key}/${path}`, {
      ...body,
      expected_version: (open === null ? detail : seen).incident.version,
    });
    // Meanwhile the person may have opened the dialog of the next action, which stays.
    if (outcome === "done") setOpenState((current) => (current === open ? null : current));
    if (outcome === "refused") setRenew(true);
  };

  return (
    <Card title="Nächster Schritt" data-testid="next-step">
      <p className="mb-3">{guidance(detail)}</p>
      {command.error !== undefined && open === null && (
        <div className="mb-3">
          <ErrorNotice error={command.error} />
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {allowed && (
          <Button
            variant="primary"
            busy={command.busy && open === null}
            onClick={() => (direct ? void submit("transition", { target: next.target }) : setOpen(next.target))}
          >
            {next.text}
          </Button>
        )}
        {detail.can_assign && <Button onClick={() => setOpen("assign")}>Zuweisen</Button>}
        {detail.can_comment && <Button onClick={() => setOpen("comment")}>Kommentieren</Button>}
        {detail.can_confirm_business && (
          <Button variant="primary" onClick={() => setOpen("confirm")}>
            Fachliches Ergebnis bestätigen
          </Button>
        )}
        {incident.status === "RESOLVED" && detail.allowed_transitions.includes("IN_PROGRESS") && (
          <Button onClick={() => setOpen("IN_PROGRESS")}>Wieder öffnen</Button>
        )}
        {incident.status !== "RESOLVED" && detail.allowed_transitions.includes("CLOSED") && (
          <Button variant="quiet" onClick={() => setOpen("CLOSED")}>
            Als Fehlalarm schließen
          </Button>
        )}
      </div>

      <Dialog title="Störung zuweisen" open={open === "assign"} onClose={close}>
        <AssignForm detail={seen} close={close} submit={submit} command={command} />
      </Dialog>
      <TextDialog
        title="Kommentar hinzufügen"
        label="Kommentar"
        button="Kommentar speichern"
        open={open === "comment"}
        close={close}
        command={command}
        minLength={2}
        onSubmit={(text) => submit("comments", { text })}
      />
      <TextDialog
        title="Fachliches Ergebnis bestätigen"
        label="Was haben Sie fachlich geprüft?"
        button="Ergebnis bestätigen"
        open={open === "confirm"}
        close={close}
        command={command}
        minLength={2}
        onSubmit={(text) => submit("comments", { text, business_confirmation: true })}
      />
      <TextDialog
        title="Störung wieder öffnen"
        label="Begründung"
        button="Wieder öffnen"
        open={open === "IN_PROGRESS"}
        close={close}
        command={command}
        onSubmit={(reason) => submit("transition", { target: "IN_PROGRESS", reason })}
      />
      <TextDialog
        title="Lösung dokumentieren"
        label="Was wurde behoben und wie wurde es geprüft?"
        button="Als gelöst markieren"
        open={open === "RESOLVED"}
        close={close}
        command={command}
        note={
          !incident.recovered_at && (
            <Notice tone="warning">
              Die Wiederherstellung ist noch nicht belegt. Geschlossen werden kann die Störung erst mit der
              Bestätigung des Marktpartners oder als dokumentierte Ausnahme.
            </Notice>
          )
        }
        onSubmit={(reason) => submit("transition", { target: "RESOLVED", reason })}
      />
      <TextDialog
        title={incident.status === "RESOLVED" ? "Prüfen und schließen" : "Als Fehlalarm schließen"}
        label={incident.status === "RESOLVED" ? "Ergebnis der Prüfung" : "Warum ist es ein Fehlalarm?"}
        button="Störung schließen"
        open={open === "CLOSED"}
        close={close}
        command={command}
        kinds={
          incident.status !== "RESOLVED"
            ? ["FALSE_ALARM"]
            : incident.recovered_at
              ? ["FIXED", "FALSE_ALARM"]
              : ["CLOSED_WITHOUT_RECOVERY", "FALSE_ALARM"]
        }
        onSubmit={(reason, kind) => submit("transition", { target: "CLOSED", reason, resolution_kind: kind })}
      />
    </Card>
  );
}

function guidance(detail: Detail): string {
  const { incident } = detail;
  const proof = detail.recovery_event_id ? ` (${detail.recovery_event_id})` : "";
  switch (incident.status) {
    case "OPEN":
      if (!detail.can_assign) return `Die Störung ist noch nicht angenommen. Zuständig ist ${incident.owner_team}.`;
      return incident.assignee
        ? `Die Störung ist ${incident.assignee} zugewiesen, aber noch nicht angenommen.`
        : "Niemand bearbeitet diese Störung. Nehmen Sie sie an oder weisen Sie sie zu.";
    case "ACKNOWLEDGED":
      return "Die Störung ist angenommen. Beginnen Sie mit den Prüfschritten.";
    case "IN_PROGRESS":
      if (incident.recovered_at) return `Die Wiederherstellung ist belegt${proof}. Dokumentieren Sie die Lösung.`;
      if (detail.correction_event_id) {
        return `Der korrigierte Eingang ist da (${detail.correction_event_id}). Die Bestätigung des Marktpartners fehlt noch.`;
      }
      return "Arbeiten Sie die Maßnahmen ab. Die Wiederherstellung ist noch nicht belegt.";
    case "RESOLVED":
      if (!detail.allowed_transitions.includes("CLOSED")) {
        return "Die Lösung ist dokumentiert. Die SAP-Beratung prüft sie und schließt die Störung.";
      }
      return incident.recovered_at
        ? `Lösung und Wiederherstellung${proof} liegen vor. Prüfen Sie beides und schließen Sie die Störung.`
        : "Die Lösung ist dokumentiert, die Wiederherstellung aber noch nicht belegt.";
    default:
      return "Die Störung ist geschlossen. Ein neuer Fehler eröffnet eine neue Episode.";
  }
}

/** Lives only while the dialog is open, so that a cancelled choice is forgotten. */
function AssignForm({
  detail,
  close,
  submit,
  command,
}: {
  detail: Detail;
  close: () => void;
  submit: (path: string, body: object) => Promise<void>;
  command: Command;
}) {
  const { data: meta } = useApi<Schemas["MetaOut"]>("/meta");
  const { me } = useSession();
  const { assignee, assignee_id: assigned } = detail.incident;
  const gone = assigned && !detail.assignees.some((person) => person.id === assigned);
  // A field that nobody touched follows the server, also after a conflict. A choice of the person stays.
  const [chosenTeam, setTeam] = useState<string>();
  const [chosenPerson, setPerson] = useState<string>();
  const team = chosenTeam ?? detail.incident.owner_team;
  // People of a business team see only the incidents of their team, so nobody else can hand them one.
  const people = detail.assignees.filter((person) => person.role !== "FACHBEREICH" || person.team === team);
  const wanted = chosenPerson ?? (gone ? "" : (assigned ?? me.user_id));
  const person = people.some(({ id }) => id === wanted) ? wanted : "";
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void submit("assign", { team, assignee_id: person || null });
  };
  return (
    <form onSubmit={onSubmit} className="space-y-3">
      {isConflict(command) && (
        <Notice>
          Gespeichert ist jetzt: {detail.incident.owner_team}, {assignee ?? "keine Person"}.
        </Notice>
      )}
      <Field label="Team">
        {(props) => (
          <select {...props} name="team" value={team} onChange={(event) => setTeam(event.target.value)}>
            {(meta?.teams ?? [detail.incident.owner_team]).map((team) => (
              <option key={team}>{team}</option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Person">
        {(props) => (
          <select {...props} name="assignee" value={person} onChange={(event) => setPerson(event.target.value)}>
            <option value="">
              {gone ? `Nur dem Team zuweisen (${assignee} ist nicht mehr verfügbar)` : "Nur dem Team zuweisen"}
            </option>
            {people.map((person) => (
              <option key={person.id} value={person.id}>
                {person.name}, {person.team ?? roles[person.role]}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Footer close={close} command={command} button="Zuweisung speichern" />
    </form>
  );
}

function TextDialog({
  title,
  label,
  button,
  open,
  close,
  command,
  onSubmit,
  minLength = 10,
  kinds,
  note,
}: {
  title: string;
  label: string;
  button: string;
  open: boolean;
  close: () => void;
  command: Command;
  onSubmit: (text: string, kind?: string) => Promise<void>;
  minLength?: number;
  kinds?: string[];
  note?: ReactNode;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = String(form.get("text")).trim();
    if (text.length < minLength) {
      setProblem(`Bitte schreiben Sie mindestens ${minLength} Zeichen.`);
      return;
    }
    setProblem(null);
    void onSubmit(text, form.get("kind")?.toString());
  };
  return (
    <Dialog title={title} open={open} onClose={close}>
      <form onSubmit={submit} noValidate className="space-y-3">
        {note}
        {kinds && (
          <Field label="Ergebnis">
            {(props) => (
              <select {...props} name="kind">
                {kinds.map((kind) => (
                  <option key={kind} value={kind}>
                    {resolutionKinds[kind]}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        <Field label={label} error={problem} hint="Schreiben Sie keine Kundendaten oder echten Kennungen in dieses Feld.">
          {(props) => <textarea {...props} name="text" rows={4} maxLength={1000} />}
        </Field>
        <Footer close={close} command={command} button={button} />
      </form>
    </Dialog>
  );
}

const isConflict = ({ error }: Command): boolean => error instanceof ApiError && error.code === "VERSION_CONFLICT";

function Footer({ close, command, button }: { close: () => void; command: Command; button: string }) {
  return (
    <>
      {command.error !== undefined && <ErrorNotice error={command.error} />}
      {isConflict(command) && <Notice>Die Ansicht ist jetzt aktuell. Prüfen Sie den Stand und speichern Sie erneut.</Notice>}
      <div className="flex justify-end gap-2">
        <Button onClick={close}>Abbrechen</Button>
        <Button type="submit" variant="primary" busy={command.busy}>
          {button}
        </Button>
      </div>
    </>
  );
}

/** Only for administrators of a demo workspace. The command reaches the local simulator, never a partner. */
export function DemoRelease({ release }: { release: Schemas["ReleaseOut"] }) {
  const command = useCommand();
  return (
    <Card
      title={
        <span className="inline-flex items-center gap-2">
          <FlaskIcon aria-hidden size={18} />
          Simulation fortsetzen
        </span>
      }
    >
      <p className="mb-3">
        Der Simulator erzeugt ein neues Ereignis und stellt die Demozeit weiter. Es wird nichts an ein
        SAP-System oder einen Marktpartner gesendet.
      </p>
      {command.error !== undefined && <ErrorNotice error={command.error} />}
      <Button
        busy={command.busy}
        onClick={() =>
          void command.run("POST", `/demo/scenarios/${release.scenario}/advance`, { expected_step: release.step })
        }
      >
        {release.label_de}
      </Button>
    </Card>
  );
}
