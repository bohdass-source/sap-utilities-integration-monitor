# Pflichtenheft

> Übungsprojekt mit erfundenen Unternehmen, Kennungen und Meldungen. Keine Verbindung zu SAP oder Marktpartnern, keine Aussage zur Konformität mit GPKE, WiM, EDIFACT oder AS4.

Zuordnung der Anforderungen aus dem [Lastenheft](Lastenheft.md) zu Funktion, Schnittstelle und Test. API-Pfade ohne
das Präfix `/api/v1`. Testnamen ohne Datei stehen in `backend/tests`.

| ID | Umsetzung | API | Test |
|---|---|---|---|
| L01 | Drei Statusfelder, Berechnung in `projection.py`, drei Karten am Vorgang | `GET /processes/{id}` | `test_s02_transport_success_is_no_answer`, `test_s09_rejection_over_working_transport` |
| L02 | Zuordnung über Vorgang, Operation, Korrelation. Ansicht „Nicht zugeordnet“ | `POST /observations/{id}/link` | `test_s10_reply_before_request`, `test_s11_ambiguous_reply_is_linked_by_a_person` |
| L03 | Eindeutiger Schlüssel und Prüfsumme des Inhalts | `POST /events` | `test_s03_identical_event_has_one_effect`, `test_parallel_duplicates_have_one_effect` |
| L04 | Quarantäne und Regel EVENT_CONFLICT | `GET /quarantine` | `test_s04_other_content_goes_to_quarantine` |
| L05 | Versionierte Fristenregel, Auswertung durch Zeitplaner und Worker | `GET /deadlines`, `POST /policies` | `test_waiting_states`, `test_s02_breach_opens_exactly_one_incident`, `test_s08_late_reply_keeps_the_breach_and_shows_recovery` |
| L06 | Beobachtungshorizont je Quelle, Liste nicht lesbarer Einträge | `GET /interfaces` | `test_observation_limits.py`, `test_s06_unauthorized_reading_pauses_the_source`, `test_lost_visibility_makes_the_process_unknown_instead_of_overdue` |
| L07 | Katalog mit 25 Ursachen, Karte zur Störung, Anleitungen | `GET /incidents/{id}`, `GET /runbooks/{code}` | `test_main_story`, Browsertest „operator finds the case…“ |
| L08 | Zustandsmodell mit Rollen, Versionsprüfung | `POST /incidents/{id}/assign`, `/transition` | `test_command_matrix`, Browsertest „staff documents the solution…“ |
| L09 | Verknüpfte Folgestörung | `GET /incidents` | `test_s12_new_episode_but_not_for_an_old_copy` |
| L10 | Regelbasierte Erklärung, optional Sprachmodell mit Prüfung der Antwort | `POST /incidents/{id}/explain` | `test_answers_stay_inside_the_evidence`, `test_every_model_failure_keeps_the_rule_template` |
| L11 | Bericht mit gespeichertem Inhalt | `POST /reports`, `GET /reports/{id}/download` | `test_report_equals_list`, `test_old_report_does_not_change` |
| L12 | Audit-Protokoll, Änderung in der Datenbank gesperrt | `GET /audit` | `test_audit_rows_cannot_be_changed`, `test_commands_are_idempotent_and_versioned`, Browsertest „auditor reads everything…“ |
| L13 | Filter nach Arbeitsbereich und Team in jeder Abfrage | alle | `test_team_scope.py`, `test_business_role_sees_only_its_team`, `test_foreign_ids_look_like_unknown_ids` |
| L14 | Lesender Adapter für Message Processing Logs | keine, Einrichtung über Kommandozeile | `test_cloud_integration.py`, nur lokale Beispiele |
| N01 | `init_demo.py`, `compose.yaml` | | Start laut [Ergebnissen](../demo-results.md) |
| N02 | Profil `full` und `demo verify` | | Vergleich ohne Abweichung |
| N03 | Aufträge mit befristeter Reservierung, Ausgangstabelle | | `test_crash_after_the_effect_but_before_the_commit`, `test_worker_that_lost_its_lease_cannot_commit` |
| N04 | Zwei Schalter für externe Modelle, Entfernen von Kennungen | | `test_external_provider_needs_two_switches`, `test_identifiers_never_reach_a_model` |
| N05 | Bedienelemente mit Beschriftung und sichtbarem Fokus | | Browsertests „the main case works with the keyboard alone“ und „every section renders…“ |
| N06 | Kennzeichnung in Kopfzeile, Dateiname und Bericht | | Browsertest „report equals the API and the history“ |

## Technische Grundlage

PostgreSQL 16, FastAPI, Next.js, getrennte Prozesse für Verarbeitung und Zeitplanung. Einzelheiten stehen in
[architecture.md](../architecture.md), die vollständige Schnittstelle in [openapi.json](../openapi.json).

## Offene Punkte

- L14 wurde nie gegen ein echtes System geprüft.
- Automatische Prüfung bei jeder Änderung (CI) ist vorbereitet, aber noch nicht auf einem Server gelaufen.
- Eine Prüfung der Bedienbarkeit mit echten Nutzenden und mit Vorleseprogrammen hat nicht stattgefunden.
