# Demo-Leitfaden, drei Minuten

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

**Vorbereitung:** frischer Arbeitsbereich, damit der Fall offen ist. Zwei Browserfenster: `support` und, in einem
privaten Fenster, `admin`. Nach dem Anmelden in beiden oben rechts den neuen Arbeitsbereich wählen. Jede Vorführung
braucht einen neuen Namen, zum Beispiel `vorfuehrung-2`, denn der Fall ist nur einmal offen.

```bash
docker compose exec -T api python -m app.cli demo seed --profile quick --workspace vorfuehrung
```

| Zeit | Zeigen | Sagen |
|---|---|---|
| 0:00 | Übersicht als `support` | „Das ist eine Simulation mit erfundenen Daten. Der Monitor beantwortet eine Frage: Was hängt, seit wann, warum, und wer ist dran?“ |
| 0:20 | Störungsmanagement, Suche nach PROC-2026-00482, öffnen | „Ein Lieferantenwechsel. Drei Angaben stehen nebeneinander: Technik fehlgeschlagen, Vorgang blockiert, Störung offen.“ |
| 0:45 | Verlauf, 10:01 und 10:03 | „Um 10:01 war die Anfrage zugestellt. Damit war noch nichts geklärt. Erst um 10:03 kam die Antwort mit der MaLo-ID.“ |
| 1:05 | Verlauf, 10:04 bis 10:07 | „In der Folgeanfrage fehlt genau diese ID. Das Quellsystem hat dreimal wiederholt, jedes Mal mit demselben Ergebnis.“ |
| 1:25 | „Ist eine Wiederholung sinnvoll?“ | „Nein. Wiederholen hilft bei einer kurzen Störung der Leitung. Hier ist der Inhalt unvollständig, und eine Kopie davon bleibt unvollständig.“ |
| 1:45 | „Störung annehmen“, „Bearbeitung beginnen“ | „Das Team ist vorbelegt. Die mögliche Ursache ist ausdrücklich eine Vermutung.“ |
| 2:00 | Als `admin`: „Korrigierten Eingang simulieren“ | „Die Korrektur passiert im Quellsystem, hier simuliert. HTTP 200. Und der Vorgang? Er wartet.“ |
| 2:20 | Karte „Fachlicher Vorgang“ | „Zustellung ist keine Zusage. Der Netzbetreiber kann immer noch ablehnen oder schweigen. Darum läuft jetzt eine Frist.“ |
| 2:35 | „Fachliche Bestätigung simulieren“ | „Jetzt ist der Vorgang abgeschlossen. Die Störung bleibt offen, bis ein Mensch die Lösung dokumentiert.“ |
| 2:50 | Verlauf unter „Bearbeitung“ | „Alles ist nachvollziehbar, und der Monitor hat keine einzige Nachricht gesendet.“ |

## Zwei Fragen, die oft kommen

**Warum garantiert die Zustellung nicht den Abschluss?** HTTP 200 bestätigt nur, dass das Zielsystem die Nachricht
angenommen hat. Ob der Netzbetreiber den Lieferbeginn bestätigt, steht in einer eigenen, späteren Meldung.

**Warum behebt eine Wiederholung das fehlende Feld nicht?** Eine Wiederholung sendet denselben Inhalt. Das Feld ging
zwischen zwei Schritten verloren, vermutlich in der Feldzuordnung. Diese muss zuerst korrigiert werden.

## Ehrlich beantworten

- „Läuft das mit SAP?“ Nein. Ein lesender Anschluss an Cloud Integration ist nach öffentlicher Dokumentation gebaut und
  nur mit lokalen Beispielen geprüft.
- „Entscheidet hier eine KI?“ Nein. Feststellung und Zuständigkeit kommen aus Regeln. Ein Sprachmodell ist optional und
  formuliert nur Vermutung und Prüfschritte.
- „Was spart das?“ Das wurde nicht untersucht.
