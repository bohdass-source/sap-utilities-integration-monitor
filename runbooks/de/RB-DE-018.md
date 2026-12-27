---
code: RB-DE-018
version: 1
rule_codes: COLLECT_UNAUTHORIZED
valid_from: 2025-11-03
---
# Zugriff auf das Quellprotokoll verweigert

## Symptom
Das Lesen des Quellprotokolls endet mit HTTP 401 oder 403. Die Quelle wird angehalten, betroffene Vorgänge zeigen einen unbekannten Stand.

## Anwendung
Für verweigerte Lesezugriffe des Monitors. Über die Vorgänge selbst sagt der Fehler nichts aus.

## Prüfschritte
1. Gültigkeit und Ablaufdatum der technischen Zugangsdaten prüfen.
2. Rollen des technischen Benutzers mit der freigegebenen Leseberechtigung vergleichen.
3. Klären, ob Zugangsdaten zuletzt ausgetauscht wurden.
4. Die Berechtigung berichtigen lassen und danach einmal erneut lesen.

## Wiederherstellung
Ein Lesevorgang war erfolgreich, und die Quelle ist wieder aktuell.

## Eskalation
An die Berechtigungsverwaltung, wenn der technische Benutzer gesperrt ist. Zugangsdaten nie in Kommentare schreiben.
