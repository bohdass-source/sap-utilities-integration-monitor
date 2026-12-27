---
code: RB-DE-004
version: 1
rule_codes: REPLY_UNMATCHED
valid_from: 2025-11-10
---
# Antwort ohne eindeutigen Vorgang

## Symptom
Eine Nachricht ist eingegangen, ihre Referenz passt aber zu keinem oder zu mehreren Vorgängen. Sie erscheint in der Liste der offenen Zuordnungen.

## Anwendung
Für Antworten mit fehlender, unbekannter oder mehrfach verwendeter Referenz. Ähnliche Uhrzeiten oder Texte sind kein Grund für eine Zuordnung.

## Prüfschritte
1. Die Referenzen der Antwort mit den vorgeschlagenen Vorgängen vergleichen.
2. Die Nachrichten im Quellsystem über die Kennung der ursprünglichen Anfrage suchen.
3. Bei Zweifeln den Absender nach der zugehörigen Anfrage fragen.
4. Die Zuordnung mit Begründung speichern, sobald sie belegt ist.

## Wiederherstellung
Die Nachricht ist genau einem Vorgang zugeordnet, und dessen Status wurde neu berechnet.

## Eskalation
Tritt dieselbe Referenz in mehreren Vorgängen auf, muss das Integrationsteam die Vergabe der Referenzen prüfen.
