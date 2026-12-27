---
code: RB-DE-019
version: 1
rule_codes: COLLECT_UNAVAILABLE
valid_from: 2025-11-03
---
# Quellprotokoll nicht erreichbar

## Symptom
Das Quellprotokoll antwortet nicht oder meldet einen vorübergehenden Fehler. Auch die begrenzten Wiederholungen waren erfolglos.

## Anwendung
Für nicht erreichbare Quellen. Fristen werden in dieser Zeit nicht als verletzt gewertet, weil Antworten unbemerkt vorliegen können.

## Prüfschritte
1. HTTP-Status und Zeitpunkt des ersten Fehlers feststellen.
2. Betriebsmeldungen und geplante Wartungen des Quellsystems prüfen.
3. Netzwerkweg und Namensauflösung mit dem IT-Betrieb kontrollieren.
4. Nach der Behebung einmal erneut lesen und die Lücke bis zum letzten Stand prüfen.

## Wiederherstellung
Die Quelle wurde vollständig bis zum aktuellen Stand gelesen.

## Eskalation
Dauert der Ausfall länger als eine Stunde, die betroffenen Fachbereiche informieren.
