---
code: RB-DE-031
version: 1
rule_codes: 
valid_from: 2025-12-01
---
# Doppelte Anmeldung zum Lieferbeginn vermeiden

## Symptom
Nach einem technischen Fehler ist unklar, ob eine Anmeldung bereits beim Netzbetreiber liegt.

## Anwendung
Vor jeder erneuten Anmeldung im Quellsystem.

## Prüfschritte
1. Letzten technischen Status und eine mögliche verspätete Antwort prüfen.
2. Beim Netzbetreiber den Eingang über die Nachrichten-ID erfragen.
3. Nur eine berichtigte Fassung mit Bezug zur ersten Anmeldung veranlassen.
4. Im Verlauf kontrollieren, dass kein zweiter Vorgang entstanden ist.

## Wiederherstellung
Genau eine Anmeldung ist bestätigt oder abgelehnt.

## Eskalation
Liegen zwei bestätigte Anmeldungen vor, sofort die Marktkommunikation einbeziehen.
