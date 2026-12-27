---
code: RB-DE-020
version: 1
rule_codes: PARTNER_ENDPOINT_UNAVAILABLE
valid_from: 2025-11-03
---
# Partnersystem nicht erreichbar

## Symptom
Das Quellsystem meldet HTTP 502 oder 503 beim Senden an einen Marktpartner.

## Anwendung
Für Ausfälle auf der Seite des Empfängers. Der Monitor wiederholt diese Nachrichten nicht.

## Prüfschritte
1. Prüfen, ob mehrere Vorgänge zum selben Partner betroffen sind.
2. Wartungshinweise des Partners suchen.
3. Zahl und Abstand der Wiederholungen im Quellsystem kontrollieren.
4. Den Partner informieren und einen Zeitpunkt für die Fortsetzung abstimmen.

## Wiederherstellung
Das Quellsystem meldet eine erfolgreiche Zustellung, und die fachliche Antwort liegt vor.

## Eskalation
Bei Fristen am selben Tag das Integrationsteam und den Fachbereich gemeinsam einbeziehen.
