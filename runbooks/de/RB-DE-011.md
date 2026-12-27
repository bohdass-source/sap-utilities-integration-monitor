---
code: RB-DE-011
version: 1
rule_codes: METER_PROCESSING_FAILED
valid_from: 2025-11-03
---
# Messwertverarbeitung fehlgeschlagen

## Symptom
Das Messwertpaket ist angekommen, seine Verarbeitung im Zielsystem wurde mit einem Fehler beendet.

## Anwendung
Für Fehler nach dem Eingang. Wenn das Paket fehlt, gilt die Anleitung für fehlende Messwerte.

## Prüfschritte
1. Nachrichten-ID, Schnittstelle und Fehlercode aus dem Verlauf übernehmen.
2. Das Verarbeitungsprotokoll im Zielsystem zu dieser Nachricht öffnen.
3. Zeitraum, Einheit und Zahl der Werte mit der Vereinbarung vergleichen.
4. Prüfen, ob nur dieses Paket oder die gesamte Schnittstelle betroffen ist.
5. Die Ursache beheben und die Verarbeitung im Zielsystem durch die zuständige Person anstoßen lassen.

## Wiederherstellung
Das Quellsystem meldet die erfolgreiche Verarbeitung genau dieses Pakets.

## Eskalation
Betrifft der Fehler mehrere Pakete, an das Integrationsteam übergeben.
