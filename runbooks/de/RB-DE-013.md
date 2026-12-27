---
code: RB-DE-013
version: 1
rule_codes: METER_DEVICE_UNKNOWN
valid_from: 2025-11-17
---
# Messgerät ist unbekannt

## Symptom
Das Messwertpaket nennt ein Gerät, das im Zielsystem nicht geführt wird.

## Anwendung
Für Werte mit unbekannter Gerätenummer, häufig nach einem Zählerwechsel.

## Prüfschritte
1. Gerätenummer auf Zahlendreher und führende Nullen prüfen.
2. Nachsehen, ob ein Zählerwechsel gemeldet, aber noch nicht verarbeitet wurde.
3. Zuordnung von Gerät und Messlokation beim Messstellenbetreiber bestätigen lassen.
4. Die Gerätestammdaten berichtigen lassen.

## Wiederherstellung
Das Gerät ist der Messlokation zugeordnet, und das Paket wurde verarbeitet.

## Eskalation
Bei mehreren unbekannten Geräten nach einem Austauschprojekt das Datenmanagement informieren.
