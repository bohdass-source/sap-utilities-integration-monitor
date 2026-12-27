---
code: RB-DE-022
version: 1
rule_codes: CERTIFICATE_EXPIRED
valid_from: 2025-11-03
---
# Zertifikat abgelaufen

## Symptom
Verbindungen werden abgelehnt, weil ein Zertifikat abgelaufen oder nicht mehr vertrauenswürdig ist. Alle Nachrichten der Verbindung sind betroffen.

## Anwendung
Für gemeldete Zertifikatsfehler, nicht für allgemeine Berechtigungsfehler.

## Prüfschritte
1. Betroffene Verbindung und Eigentümer des Zertifikats feststellen.
2. Ablaufdatum und vollständige Zertifikatskette prüfen.
3. Ein erneuertes Zertifikat über den geregelten Weg austauschen lassen.
4. Nach dem Austausch die erste neue Übertragung kontrollieren.

## Wiederherstellung
Eine neue Übertragung über die Verbindung war erfolgreich, und das neue Ablaufdatum ist dokumentiert.

## Eskalation
Sofort an den IT-Betrieb. Zertifikatsprüfungen dürfen nicht abgeschaltet werden.
