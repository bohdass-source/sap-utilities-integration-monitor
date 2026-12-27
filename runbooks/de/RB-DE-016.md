---
code: RB-DE-016
version: 1
rule_codes: MAPPING_FIELD_INVALID
valid_from: 2025-11-10
---
# Feldformat im Mapping ungültig

## Symptom
Eine Nachricht wird abgelehnt, weil ein Feld das falsche Format, eine falsche Länge oder einen falschen Datentyp hat.

## Anwendung
Für Formatfehler mit benanntem Feld. Fehlt eine Pflichtangabe vollständig, gilt die Anleitung zum jeweiligen Feld.

## Prüfschritte
1. Das beanstandete Feld im Fehlertext feststellen.
2. Eingangswert und Ausgangswert des Mappings vergleichen.
3. Prüfen, ob Datum, Dezimaltrennzeichen oder führende Nullen verändert wurden.
4. Die letzte Änderung am Mapping mit dem Beginn des Fehlers abgleichen.
5. Die Berichtigung im Testsystem prüfen und geordnet übernehmen lassen.

## Wiederherstellung
Eine neue Fassung mit gültigem Format wurde angenommen und fachlich beantwortet.

## Eskalation
Bei mehr als einem betroffenen Vorgang das Integrationsteam sofort einbeziehen.
