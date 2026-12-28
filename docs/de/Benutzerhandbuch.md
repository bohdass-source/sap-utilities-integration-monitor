# Benutzerhandbuch

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

## Anmelden

Öffnen Sie http://127.0.0.1:3000 (oder den Port aus der Ausgabe des Startskripts) und melden Sie sich mit einem
Demobenutzer an. Das Kennwort steht als `DEMO_USER_PASSWORD` in der Datei `.env`. Oben sehen Sie immer den Hinweis
„Simulation“ und die „Demozeit“, in Arbeitsbereichen mit laufender Uhr stattdessen den „Datenstand“. Rechts wechseln
Sie den Arbeitsbereich.

## Was die drei Angaben bedeuten

| Angabe | Frage |
|---|---|
| Technische Verarbeitung | Kam die Nachricht an und wurde sie technisch angenommen? |
| Fachlicher Vorgang | Hat der Partner den Schritt fachlich bestätigt? |
| Störung | Kümmert sich jemand darum? |

„Technisch zugestellt“ heißt nicht „erledigt“.

## Einen Fall bearbeiten

1. **Finden.** Unter „Übersicht“ stehen die dringendsten Störungen. Unter „Störungsmanagement“ filtern Sie nach
   Prozess, Fehlerart oder Team, oder Sie suchen nach der Vorgangsnummer. Filter stehen in der Adresse der Seite und
   lassen sich als Link weitergeben.
2. **Verstehen.** Die Karte in der Mitte nennt Feststellung, mögliche Ursache und Maßnahme. „Mögliche Ursache“ ist eine
   Vermutung. Unter „Nachweise“ sehen Sie die Meldungen, auf denen die Feststellung beruht.
3. **Nachfragen.** Wählen Sie rechts eine Frage, zum Beispiel „Ist eine Wiederholung sinnvoll?“. Die Antwort enthält
   Fakten, Prüfschritte, Anleitung und ähnliche gelöste Fälle.
4. **Übernehmen.** „Störung annehmen“ und „Bearbeitung beginnen“, oder „Zuweisen“ an ein Team und eine Person.
5. **Korrigieren.** Das geschieht im Quellsystem. Der Monitor sendet nichts.
6. **Abwarten.** Nach der Korrektur steht der Vorgang auf „Wartet auf Antwort“. Erst die fachliche Bestätigung schließt
   ihn ab. Die Seite aktualisiert sich selbst.
7. **Dokumentieren.** „Lösung dokumentieren“: Was wurde behoben, wie wurde es geprüft? Mindestens 10 Zeichen, keine
   Kundendaten.
8. **Schließen.** Beratung oder Administration wählt „Prüfen und schließen“. War es kein Fehler: „Als Fehlalarm
   schließen“. Tritt der Fehler erneut auf, entsteht eine neue Störung mit Verweis auf die alte.

## Weitere Aufgaben

| Aufgabe | Wo |
|---|---|
| Fehlende Antworten sehen | „Fristen & SLA“ oder „Marktkommunikation“, „Fehlende Antworten“ |
| Meldung einem Vorgang zuordnen | „Marktkommunikation“, „Nicht zugeordnet“ (Beratung, Administration) |
| Abweichende Fassungen vergleichen | „Marktkommunikation“, „Quarantäne“ |
| Häufige Ursachen und Schnittstellen vergleichen | „Fehleranalyse“ |
| Quelle erneut lesen | „Schnittstellen“, Schnittstelle öffnen, „Erneut prüfen“ |
| Nicht lesbare Einträge einer Quelle prüfen und bestätigen | „Schnittstellen“, „Nicht lesbare Einträge“ (IT-Support, Beratung, Administration) |
| Bericht erstellen | „Berichte“: filtern, Format wählen, herunterladen. Ein Bericht ändert sich später nicht mehr |
| Entscheidungen nachvollziehen | „Audit-Protokoll“ |
| Benutzer und Fristen verwalten | „Benutzerverwaltung“, „Interne Fristenregeln“ (Administration) |

## Hinweise und Meldungen

| Anzeige | Bedeutung |
|---|---|
| Nicht beobachtbar | Die Quelle wurde seit der Frist nicht gelesen. Ob eine Antwort da ist, ist offen |
| Lesen angehalten | Die Quelle hat die Anmeldung abgelehnt oder unlesbar geantwortet. IT muss die Ursache beheben und das Lesen fortsetzen |
| Nicht lesbare Einträge | Einzelne Einträge entsprechen nicht dem Vertrag. Bis zur Prüfung werden spätere Fristen dieser Quelle nicht bewertet |
| Quelle wiederholt | Das Quellsystem versucht es selbst erneut |
| Keine Daten | Für diese Auswahl gibt es keine Grundlage. Das ist nicht dasselbe wie null |
| „Die Störung wurde zwischenzeitlich geändert“ | Jemand war schneller. Seite neu laden, Stand prüfen, erneut entscheiden |
| „Regelbasierte Erklärung“ | Die Antwort kommt aus festen Regeln, nicht von einem Sprachmodell |
