---
code: RB-DE-023
version: 1
rule_codes: EVENT_CONFLICT
valid_from: 2025-11-10
---
# Zwei Fassungen desselben Ereignisses

## Symptom
Dieselbe Ereignis-ID wurde mit unterschiedlichem Inhalt geliefert. Die erste Fassung gilt weiter, die zweite liegt in Quarantäne.

## Anwendung
Für abweichende Inhalte bei gleicher Ereignis-ID. Eine identische Wiederholung ist unkritisch.

## Prüfschritte
1. Die Feldunterschiede in der Quarantäne öffnen.
2. Im Quellsystem prüfen, welche Fassung dem tatsächlichen Verlauf entspricht.
3. Klären, warum die Quelle dieselbe ID zweimal vergeben hat.
4. Eine Korrektur mit neuer Ereignis-ID von der Quelle liefern lassen.

## Wiederherstellung
Die richtige Fassung liegt als eigenes Ereignis vor, und die Ursache der doppelten ID ist bekannt.

## Eskalation
Bei mehreren Konflikten derselben Quelle an das Integrationsteam übergeben.
