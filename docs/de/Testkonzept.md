# Testkonzept

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

Stand der Ergebnisse: 28.12.2026, lokal ausgeführt. Befehle stehen in [testing.md](../testing.md).

## Vorgehen

Die Erwartungen stammen aus den Szenarien des Simulators und nicht aus der Anwendung. So kann ein Fehler der Anwendung
nicht zugleich die Erwartung verändern. Jeder Browserlauf legt eigene Arbeitsbereiche an.

| Ebene | Umfang | Ergebnis |
|---|---|---|
| Regeln und Integration | 499 Tests, eigene PostgreSQL-Datenbank mit allen Migrationen | bestanden |
| Oberfläche, Formatierung | 30 Tests | bestanden |
| Browser | 27 Abläufe mit Chromium | bestanden |
| Datenvergleich | Profile quick und full | keine Abweichung |

## Szenarien

| ID | Eingabe | Erwartet | Vorgang in quick | Ergebnis |
|---|---|---|---|---|
| Haupt | MaLo-ID in der Antwort, in der Folgeanfrage fehlend, drei Wiederholungen durch die Quelle | Blockiert, eine offene Störung, nichts gesendet | PROC-2026-00482 | bestanden |
| S01 | Anfrage und eindeutige Antwort | Abgeschlossen, keine Störung | PROC-2026-00101 | bestanden |
| S02 | Technisch zugestellt, Antwort fehlt | Wartet auf Antwort, nach der Frist eine Störung | PROC-2026-00102 und 00122 | bestanden |
| S03 | Dieselbe Meldung zweimal | Eine Wirkung, Doppeleingang gezählt | PROC-2026-00103 | bestanden |
| S04 | Gleiche ID, anderer Inhalt | Quarantäne, erste Fassung gilt | PROC-2026-00104 | bestanden |
| S05 | Lesen scheitert zweimal mit 503 | Dritter Versuch gelingt, Versuche sichtbar | PROC-2026-00105 | bestanden |
| S06 | Lesen wird mit 401 abgelehnt | Lesen angehalten, Störung für IT, Vorgang unbekannt | PROC-2026-00106 | bestanden |
| S07 | Zielsystem verarbeitet Messwerte nicht | Störung mit Schnittstelle und Kennung | PROC-2026-00107 | bestanden |
| S08 | Antwort nach der Frist | Verletzung und spätere Wiederherstellung sichtbar | PROC-2026-00108 | bestanden |
| S09 | Ablehnung über funktionierenden Kanal | Technisch zugestellt und fachlich abgelehnt, Wiederholung nicht empfohlen | PROC-2026-00109 | bestanden |
| S10 | Antwort vor der Anfrage | Zuerst offen, dann zugeordnet, ein Vorgang | PROC-2026-00110 | bestanden |
| S11 | Antwort passt zu zwei Vorgängen | Nicht zugeordnet, Person entscheidet, Eintrag im Protokoll | PROC-2026-00111 und 00131 | bestanden |
| S12 | Neuer Fehler nach dem Schließen | Verknüpfte Folgestörung, alte Kopie ohne Wirkung | PROC-2026-00112 | bestanden |

## Weitere Schwerpunkte

Reihenfolge der Meldungen, Zeitumstellung, gleichzeitige Verarbeitung, Absturz, Rollen, fremde Arbeitsbereiche,
Entfernen vertraulicher Texte, Formeln in Exporten, Ausfall und Fehlverhalten eines Sprachmodells.

## Nicht getestet

Echte SAP-Systeme und Marktpartner, OpenAI mit echtem Zugang, Lastverhalten mit vielen Personen, andere Browser als
Chromium, Vorleseprogramme, CI auf einem Server.
