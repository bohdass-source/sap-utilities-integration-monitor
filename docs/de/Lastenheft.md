# Lastenheft

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

**Fiktiver Auftraggeber:** Küstenstrom Demo, Stromlieferant. **Stand:** 27.12.2026, Version 0.1.0.

## Ausgangslage und Ziel

Vorgänge wie der Lieferantenwechsel laufen über mehrere Systeme. Jedes System zeigt nur seinen eigenen technischen
Stand. Der Fachbereich möchte an einer Stelle sehen, welcher Vorgang hängt, seit wann, warum und wer handeln muss.

## Abgrenzung

Nicht gewünscht sind das Senden, Wiederholen oder Korrigieren von Nachrichten, Änderungen an SAP-Daten, eine
Verbindung zu echten Marktpartnern und eine Bewertung nach gesetzlichen Fristen.

## Funktionale Anforderungen

| ID | Anforderung | Abnahmekriterium |
|---|---|---|
| L01 | Technischer Status, fachlicher Stand und Störung sind getrennt sichtbar | Eine technisch zugestellte Anfrage ohne Antwort gilt nicht als abgeschlossen |
| L02 | Meldungen werden einem Vorgang nachvollziehbar zugeordnet | Bei mehreren Möglichkeiten bleibt die Meldung offen, eine Person entscheidet mit Begründung |
| L03 | Doppelte Meldungen haben keine zweite Wirkung | Zweimal dieselbe Meldung ergibt eine Störung und einen gezählten Doppeleingang |
| L04 | Abweichende Fassungen gehen nicht verloren | Die erste Fassung gilt weiter, die zweite steht in Quarantäne |
| L05 | Fehlende Antworten werden nach interner Frist erkannt | Warnung nach 10 Minuten, genau eine Störung nach 15 Minuten |
| L06 | Fehlende Sicht auf eine Quelle wird nicht als Fehler des Partners gewertet | Der Vorgang steht auf „Unbekannt“, nicht auf „Überfällig“ |
| L07 | Jede Störung nennt Feststellung, mögliche Ursache, Maßnahme, Team und Nachweise | PROC-2026-00482 zeigt die im Auftrag festgelegten Angaben |
| L08 | Störungen werden zugewiesen, bearbeitet, gelöst und geschlossen | Schließen nur durch Beratung oder Administration und mit Begründung |
| L09 | Ein erneuter Fehler nach dem Schließen wird erkannt | Neue, verknüpfte Störung. Eine alte Kopie löst nichts aus |
| L10 | Erklärungen stützen sich nur auf Nachweise | Ohne Nachweis steht „Ursache unbekannt“ |
| L11 | Berichte als CSV, PDF und XLSX | Der Inhalt stimmt mit der gefilterten Liste überein |
| L12 | Entscheidungen sind nachvollziehbar | Eintrag mit Person, Zeit und Begründung, nachträglich nicht änderbar |
| L13 | Fachbereiche sehen nur Störungen ihres Teams | Ein fremder Vorgang ist nicht auffindbar |
| L14 | Protokolle aus SAP Cloud Integration lassen sich später lesend anbinden | Vertrag mit lokalen Beispielen geprüft, Anbindung standardmäßig aus |

## Nichtfunktionale Anforderungen

| ID | Anforderung | Abnahmekriterium |
|---|---|---|
| N01 | Start mit Docker und Python, ohne weitere Installation | Sechs dokumentierte Befehle |
| N02 | 10.000 Meldungen werden vollständig verarbeitet | Keine Abweichung von der unabhängigen Erwartung |
| N03 | Kein Datenverlust beim Absturz eines Prozesses | Wiederaufnahme ohne doppelte Wirkung |
| N04 | Keine Daten an externe Dienste ohne ausdrückliche Freigabe | Im Auslieferungszustand findet kein externer Aufruf statt |
| N05 | Bedienbar mit Tastatur und auf dem Telefon | Hauptfall vollständig mit der Tastatur bearbeitbar |
| N06 | Simulation ist immer erkennbar | Kennzeichnung in Oberfläche und Berichten |
