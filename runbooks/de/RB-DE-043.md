---
code: RB-DE-043
version: 1
rule_codes: 
valid_from: 2025-12-22
---
# Zeitumstellung in Messwertreihen prüfen

## Symptom
Am Tag der Zeitumstellung stimmt die Zahl der Viertelstundenwerte scheinbar nicht.

## Anwendung
Für Tage mit 23 oder 25 Stunden.

## Prüfschritte
1. Erwartete Anzahl bestimmen: 92 Werte im März, 100 Werte im Oktober.
2. Prüfen, ob die Zeitstempel eine eindeutige Zeitzone enthalten.
3. Doppelte Stunde im Oktober anhand der Verschiebung zur Weltzeit unterscheiden.
4. Fehlende Werte nur für tatsächlich vorhandene Stunden anfordern.

## Wiederherstellung
Die Reihe enthält genau die erwartete Zahl eindeutiger Zeitstempel.

## Eskalation
An das Integrationsteam, wenn das Mapping Ortszeit ohne Verschiebung verwendet.
