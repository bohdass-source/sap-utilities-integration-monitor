---
code: RB-DE-001
version: 1
rule_codes: MISSING_MALO_ID
valid_from: 2025-11-03
---
# MaLo-ID geht zwischen zwei Prozessschritten verloren

## Symptom
Die Antwort auf die MaLo-Anfrage enthält eine MaLo-ID. In der folgenden Anmeldung zum Lieferbeginn fehlt sie. Das Zielsystem lehnt die Anfrage mit HTTP 422 ab, und jede unveränderte Wiederholung endet mit demselben Fehler.

## Anwendung
Nur für Schritte, in denen die MaLo-ID ein Pflichtfeld ist. Die erste Anfrage zur Ermittlung der MaLo-ID darf ohne diese ID gesendet werden und ist kein Fehlerfall.

## Prüfschritte
1. Die Antwort des Netzbetreibers öffnen und prüfen, ob die MaLo-ID als vorhanden markiert ist.
2. Die abgelehnte Folgeanfrage öffnen und dieselbe Angabe vergleichen.
3. Im Mapping die Zuordnung zwischen Antwortfeld und Anfragefeld prüfen.
4. Prüfen, ob weitere Vorgänge derselben Schnittstelle denselben Fehler zeigen.
5. Die Korrektur im Quellsystem veranlassen. Der Monitor sendet selbst keine Nachrichten.

## Wiederherstellung
Eine neue Fassung der Anfrage enthält die MaLo-ID, und der Netzbetreiber hat den Lieferbeginn fachlich bestätigt. HTTP 200 für die Übertragung genügt nicht.

## Eskalation
An das Integrationsteam übergeben, wenn mehrere Vorgänge betroffen sind oder die Feldzuordnung korrekt ist und der Fehler weiter auftritt.
