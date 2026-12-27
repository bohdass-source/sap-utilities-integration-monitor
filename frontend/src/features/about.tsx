import { Card, PageHeader } from "@/components/ui";

const topics: [string, string[]][] = [
  [
    "Was diese Anwendung ist",
    [
      "Ein unabhängiges Portfolioprojekt. Es besteht keine Verbindung zu SAP, zu Marktpartnern oder zu anderen Unternehmen.",
      "Alle Unternehmen, Vorgänge, Nachrichten und Kennungen der Demonstration sind erfunden.",
      "Es wird keine Konformität mit GPKE, WiM, EDIFACT, AS4 oder einem SAP-Release behauptet. Die gezeigten Fristen sind interne Beispielwerte.",
    ],
  ],
  [
    "Was der Monitor nicht tut",
    [
      "Er sendet keine fachlichen Nachrichten und wiederholt keine. Wiederholungen in der Chronologie stammen von der Quelle.",
      "Er schreibt nicht in SAP-Systeme.",
    ],
  ],
  [
    "Welche Daten gespeichert werden",
    [
      "Metadaten von Nachrichten, Status, Zeitpunkte und Zuordnungen. Der Nachrichteninhalt und Marktlokationsnummern werden nicht gespeichert, nur ob sie vorhanden waren.",
      "Benutzername, Anzeigename, Rolle, Kennwort als Argon2id-Hash sowie Änderungen im Audit-Protokoll.",
      "Ein technisch notwendiges Sitzungscookie. Es gibt keine Analyse- oder Werbedienste.",
    ],
  ],
];

export function About() {
  return (
    <div className="max-w-3xl">
      <PageHeader title="Hinweise und Datenschutz" />
      <div className="space-y-4">
        {topics.map(([title, lines]) => (
          <Card key={title} title={title}>
            <ul className="list-disc space-y-1 pl-4">
              {lines.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}
