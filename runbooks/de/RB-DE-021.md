---
code: RB-DE-021
version: 1
rule_codes: PARTNER_TIMEOUT
valid_from: 2025-11-10
---
# Zeitüberschreitung beim Partner

## Symptom
Eine Übertragung endet ohne Antwort innerhalb der technischen Wartezeit. Der Empfänger kann die Nachricht trotzdem erhalten haben.

## Anwendung
Für HTTP 408 und 504 sowie gemeldete Zeitüberschreitungen.

## Prüfschritte
1. Beim Partner klären, ob die Nachricht angekommen ist.
2. Erst danach entscheiden, ob im Quellsystem erneut gesendet werden darf.
3. Größe der Nachricht und Antwortzeiten der letzten Tage vergleichen.
4. Prüfen, ob durch Wiederholungen doppelte Vorgänge entstanden sind.

## Wiederherstellung
Der Empfang ist bestätigt oder eine neue Zustellung war erfolgreich, und es gibt keinen doppelten Vorgang.

## Eskalation
Bei wiederkehrenden Zeitüberschreitungen das Integrationsteam mit einer Messung beauftragen.
