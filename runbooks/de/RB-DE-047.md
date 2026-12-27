---
code: RB-DE-047
version: 1
rule_codes: 
valid_from: 2025-12-15
---
# Rückstand in der Verarbeitung erkennen

## Symptom
Neue Ereignisse erscheinen verspätet, obwohl die Quelle aktuell gelesen wird.

## Anwendung
Wenn der Datenstand der Quelle neu ist, der Vorgang aber nicht aktualisiert wird.

## Prüfschritte
1. Zahl und Alter der wartenden Aufgaben über die Befehlszeile anzeigen.
2. Prüfen, ob der Verarbeitungsdienst läuft und auf die Datenbank zugreifen kann.
3. Endgültig gescheiterte Aufgaben mit ihrer Fehlerkennung notieren.
4. Nach der Behebung die gescheiterten Aufgaben erneut einreihen.

## Wiederherstellung
Die Warteschlange ist abgearbeitet, und es gibt keine gescheiterten Aufgaben.

## Eskalation
An den IT-Betrieb, wenn die älteste Aufgabe länger als 15 Minuten wartet.
