---
code: RB-DE-030
version: 1
rule_codes: 
valid_from: 2025-12-01
---
# Häufung gleicher Fehler nach einer Mappingänderung

## Symptom
Kurz nach einer Änderung treten an derselben Schnittstelle mehrere gleichartige Mappingfehler auf.

## Anwendung
Wenn der erste Fehler zeitlich zur Änderung passt.

## Prüfschritte
1. Zeitpunkt der Änderung mit dem ersten Vorkommen vergleichen.
2. In der Fehleranalyse nach Schnittstelle und Fehlerart gruppieren.
3. Einen fehlerfreien Vorgang vor der Änderung als Vergleich heranziehen.
4. Rücknahme oder Berichtigung der Änderung mit dem Integrationsteam entscheiden.
5. Betroffene Vorgänge als Liste für die Nacharbeit exportieren.

## Wiederherstellung
Neue Nachrichten laufen fehlerfrei, und alle betroffenen Vorgänge sind einzeln geprüft.

## Eskalation
Bei steigender Zahl der Fehler die Änderung unverzüglich zurücknehmen lassen.
