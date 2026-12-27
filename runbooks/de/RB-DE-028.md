---
code: RB-DE-028
version: 1
rule_codes: 
valid_from: 2025-12-01
---
# Zugangsdaten eines Quellsystems erneuern

## Symptom
Zugangsdaten laufen demnächst ab oder wurden im Quellsystem ausgetauscht.

## Anwendung
Für den geplanten Austausch technischer Zugangsdaten mit Leseberechtigung.

## Prüfschritte
1. Ablaufdatum und verantwortliche Person feststellen.
2. Neue Zugangsdaten über den geregelten Geheimnisspeicher hinterlegen lassen.
3. Die Konfiguration des Lesezugriffs aktualisieren und den Dienst neu starten.
4. Einmal lesen und erst danach die alten Zugangsdaten sperren.

## Wiederherstellung
Die Quelle wird mit den neuen Zugangsdaten gelesen, die alten sind gesperrt.

## Eskalation
An die Berechtigungsverwaltung, wenn beide Zugangsdaten abgelehnt werden.
