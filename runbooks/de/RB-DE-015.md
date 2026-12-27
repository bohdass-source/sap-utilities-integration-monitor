---
code: RB-DE-015
version: 1
rule_codes: MISSING_MELO_ID
valid_from: 2025-11-17
---
# MeLo-ID fehlt im Messwertpaket

## Symptom
Ein Messwertpaket enthält keine Kennung der Messlokation und kann nicht zugeordnet werden.

## Anwendung
Nur für Schritte, in denen die MeLo-ID ein Pflichtfeld ist. Eine nicht gemeldete Angabe ist noch kein Nachweis für ein fehlendes Feld.

## Prüfschritte
1. Im Verlauf prüfen, ob das Feld ausdrücklich als fehlend gemeldet wurde.
2. Die Zuordnung zwischen Messlokation und Marktlokation in den Stammdaten kontrollieren.
3. Das Mapping des Feldes für diesen Messstellenbetreiber prüfen.
4. Eine vollständige Lieferung anfordern.

## Wiederherstellung
Eine neue Lieferung enthält die MeLo-ID und wurde verarbeitet.

## Eskalation
An das Integrationsteam, wenn alle Pakete desselben Absenders betroffen sind.
