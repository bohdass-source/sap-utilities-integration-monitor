# Ist-Analyse

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

Beschrieben ist ein angenommener Ablauf bei der fiktiven Küstenstrom Demo. Er beruht nicht auf der Beobachtung eines
echten Unternehmens. Deshalb gibt es hier keine Zeiten oder Kosten.

## Heutiger Ablauf im Beispiel PROC-2026-00482

| Schritt | Wer | Was geschieht | Schwachstelle |
|---|---|---|---|
| 1 | Fachbereich | Kundin fragt nach dem Stand des Lieferantenwechsels | Vorgang ist in keiner Liste als Problem sichtbar |
| 2 | Fachbereich | Fragt beim IT-Support nach | Vorgangsnummer ist dort nicht bekannt |
| 3 | IT-Support | Sucht im Protokoll der Schnittstelle | Findet vier Fehler HTTP 422 ohne Bezug zum Vorgang |
| 4 | IT-Support | Stößt die Nachricht erneut an | Unveränderter Inhalt, also derselbe Fehler |
| 5 | Integrationsteam | Vergleicht Antwort und Folgeanfrage von Hand | Beide Nachrichten liegen in verschiedenen Protokollen |
| 6 | Integrationsteam | Bemerkt die fehlende MaLo-ID | Erkenntnis wird nicht festgehalten |
| 7 | Alle | Warten auf die Bestätigung | Niemand überwacht, ob sie eintrifft |

## Ursachen

1. **Zustellung wird mit Erledigung verwechselt.** Grün im Protokoll bedeutet nur, dass die Übertragung gelang.
2. **Es fehlt der gemeinsame Bezug.** Fachbereich denkt in Vorgängen, IT in Nachrichten.
3. **Wiederholen ist der erste Reflex.** Bei einem Inhaltsfehler ist es wirkungslos.
4. **Ausbleibende Antworten erzeugen keine Meldung.** Was nicht passiert, steht in keinem Protokoll.
5. **Zuständigkeit ist unklar.** Der Fall wandert, ohne dass jemand verantwortlich ist.
6. **Wissen bleibt bei Einzelnen.** Derselbe Fehler wird immer wieder neu untersucht.

## Beteiligte

Fachbereich Marktkommunikation, Prozessmanagement, IT-Support, IT-Betrieb, Integrationsteam, Datenmanagement, Revision.
