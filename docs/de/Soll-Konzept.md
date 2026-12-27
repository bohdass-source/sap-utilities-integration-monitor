# Soll-Konzept

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

## Zielablauf

```mermaid
flowchart TD
  A[Quelle meldet ein Ereignis] --> B[Monitor ordnet es dem Vorgang zu]
  B --> C{Fehler, Ablehnung oder<br/>Frist verletzt?}
  C -->|nein| D[Vorgang läuft weiter]
  C -->|ja| E[Eine Störung mit Team und Nachweisen]
  E --> F[Team nimmt an und prüft]
  F --> G[Korrektur im Quellsystem durch Menschen]
  G --> H[Monitor beobachtet neuen Eingang<br/>und fachliche Bestätigung]
  H --> I[Team dokumentiert die Lösung]
  I --> J[Beratung prüft und schließt]
```

Der Monitor beobachtet und erklärt. Er sendet nichts. Die Korrektur bleibt im Quellsystem.

## Vom Ist zum Soll

| Schwachstelle | Lösung |
|---|---|
| Zustellung gilt als Erledigung | Drei getrennte Angaben: Technik, fachlicher Stand, Störung |
| Kein gemeinsamer Bezug | Eine Seite je Vorgang mit allen Meldungen aus allen Quellen |
| Wirkungsloses Wiederholen | Jede Ursache sagt, ob Wiederholen sinnvoll ist, und warum |
| Ausbleibende Antworten fallen nicht auf | Interne Fristen mit Warnung, Verletzung und Eskalation |
| Unklare Zuständigkeit | Team steht ab Eröffnung fest und lässt sich ändern |
| Wissen bei Einzelnen | 50 Anleitungen und Suche in gelösten Fällen |

## Verantwortung

| Aufgabe | Fachbereich | IT-Support | SAP-Beratung | Administration | Revision |
|---|---|---|---|---|---|
| Störung annehmen, zuweisen, bearbeiten | | ausführend | ausführend | ausführend | |
| Fachliches Ergebnis bestätigen | ausführend | | | | |
| Lösung dokumentieren | | ausführend | ausführend | ausführend | |
| Prüfen und schließen | | | verantwortlich | vertretend | |
| Meldung von Hand zuordnen | | | ausführend | ausführend | |
| Fristen und Benutzer verwalten | | | | verantwortlich | |
| Nachvollziehen | eigenes Team | lesend | lesend | lesend | lesend, alles |

## Voraussetzungen für einen echten Einsatz

Das Konzept ist mit Simulation erprobt. Vor einem echten Einsatz wären mindestens nötig: geprüfte Beschreibung jeder
Quelle, abgestimmte Fristen, Datenschutzprüfung, Anbindung an die Unternehmensanmeldung, Betriebskonzept und ein
Test mit den Teams. Ob und wie viel Zeit dadurch gespart wird, wurde nicht untersucht.
