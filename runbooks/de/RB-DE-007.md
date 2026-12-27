---
code: RB-DE-007
version: 1
rule_codes: REPLY_MISSING_MASTER_DATA
valid_from: 2025-11-10
---
# Antwort auf Stammdatenänderung fehlt

## Symptom
Eine Stammdatenänderung wurde zugestellt, aber weder angenommen noch abgelehnt.

## Anwendung
Für Änderungen mit abgelaufener interner Frist und aktuell gelesener Quelle.

## Prüfschritte
1. Prüfen, ob der Empfänger die Nachricht technisch angenommen hat.
2. Nachsehen, ob dieselbe Änderung in einem anderen Vorgang schon bestätigt wurde.
3. Offene Zuordnungen nach der Antwort durchsuchen.
4. Beim Empfänger nach dem Stand der Bearbeitung fragen.

## Wiederherstellung
Eine fachliche Antwort zur Änderung liegt vor, und beide Seiten führen denselben Stand.

## Eskalation
Bei mehreren fehlenden Antworten desselben Partners an das Prozessmanagement übergeben.
