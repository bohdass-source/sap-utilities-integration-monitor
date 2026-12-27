---
code: RB-DE-033
version: 1
rule_codes: 
valid_from: 2025-12-08
---
# Lücke im Quellprotokoll nach einem Ausfall prüfen

## Symptom
Nach einem Ausfall ist die Quelle wieder erreichbar, einzelne Nachrichten scheinen aber zu fehlen.

## Anwendung
Nach jeder Unterbrechung, die länger als die Aufbewahrung des Überlappungsfensters dauerte.

## Prüfschritte
1. Zeitpunkt des letzten vollständigen Lesens feststellen.
2. Aufbewahrungsdauer des Quellprotokolls prüfen.
3. Anzahl der Nachrichten im Quellsystem und im Monitor für den Zeitraum vergleichen.
4. Fehlende Einträge als geprüften Dateiimport nachliefern lassen.

## Wiederherstellung
Die Anzahlen stimmen überein, und die Quelle meldet keinen Rückstand.

## Eskalation
Sind Protokolle im Quellsystem gelöscht, das Datenmanagement über die verbleibende Lücke informieren.
