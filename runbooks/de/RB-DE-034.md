---
code: RB-DE-034
version: 1
rule_codes: 
valid_from: 2025-12-08
---
# Datei mit Ereignissen importieren

## Symptom
Ereignisse müssen einmalig aus einer Datei übernommen werden, weil die Quelle nicht direkt gelesen werden kann.

## Anwendung
Für Dateien im vereinbarten Format mit einem Ereignis je Zeile.

## Prüfschritte
1. Datei auf echte Kundendaten und Zugangsdaten prüfen. Solche Dateien nicht importieren.
2. Die Datei im Importordner ablegen und den Import über die Befehlszeile starten.
3. Gemeldete Zeilen mit Fehlern berichtigen lassen.
4. Den Import wiederholen. Bereits übernommene Ereignisse werden erkannt.

## Wiederherstellung
Alle Zeilen sind übernommen oder mit Begründung ausgeschlossen.

## Eskalation
Bei Abweichungen zum vereinbarten Format den Ersteller der Datei einbeziehen.
