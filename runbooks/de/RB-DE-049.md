---
code: RB-DE-049
version: 1
rule_codes: 
valid_from: 2025-12-22
---
# Ungewöhnlich hohe technische Fehlerquote untersuchen

## Symptom
Die technische Fehlerquote einer Schnittstelle liegt deutlich über dem üblichen Wert.

## Anwendung
Bei ausreichender Zahl abgeschlossener Nachrichten. Wenige Nachrichten ergeben keine belastbare Quote.

## Prüfschritte
1. Zahl der abgeschlossenen und der fehlgeschlagenen Nachrichten getrennt betrachten.
2. Zeitraum so eingrenzen, dass Beginn und Ende der Häufung sichtbar werden.
3. Fehler nach Ursache gruppieren und die häufigste zuerst prüfen.
4. Mit einer Schnittstelle desselben Prozesses vergleichen.

## Wiederherstellung
Die Quote ist über mehrere Tage wieder auf dem üblichen Niveau.

## Eskalation
Ohne erkennbare gemeinsame Ursache das Integrationsteam mit einer Analyse beauftragen.
