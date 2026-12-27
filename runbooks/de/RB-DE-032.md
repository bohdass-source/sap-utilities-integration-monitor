---
code: RB-DE-032
version: 1
rule_codes: 
valid_from: 2025-12-08
---
# Überlastung einer Quelle mit HTTP 429 behandeln

## Symptom
Eine Quelle weist Lesezugriffe zeitweise mit HTTP 429 ab, weil zu viele Anfragen gestellt wurden.

## Anwendung
Für gemeldete Begrenzungen der Zugriffsrate.

## Prüfschritte
1. Prüfen, ob die empfohlene Wartezeit der Quelle eingehalten wurde.
2. Andere Anwendungen mit demselben technischen Benutzer ermitteln.
3. Leseabstand und Seitengröße mit dem Betreiber abstimmen.
4. Keine zusätzlichen manuellen Lesevorgänge starten.

## Wiederherstellung
Mehrere aufeinanderfolgende Lesevorgänge enden ohne Abweisung.

## Eskalation
Reicht die vereinbarte Rate dauerhaft nicht aus, entscheidet der IT-Betrieb über eine Anpassung.
