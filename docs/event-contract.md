# Event contract, version 1

This is the contract of this project, not an SAP or EDI@Energy format. The definition is
`backend/app/domain/events.py`; the generated description is [openapi.json](openapi.json).

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | yes | always `1` |
| `source_id` | yes | has to match the credentials of the source |
| `event_id` | yes | identity of this observation within the source |
| `step` | yes | step code, see below. An unknown code is stored but not interpreted |
| `occurred_at` | yes | with time zone; converted to UTC |
| `technical_status` | yes | see [statuses.md](statuses.md) |
| `message_id`, `operation_id`, `correlation_id`, `process_id` | no | references for linking |
| `process_type` | no | `MaLo-ID-Ermittlung`, `Lieferantenwechsel`, `Messwertübermittlung`, `Stammdatenänderung` |
| `interface_id`, `sender_role`, `receiver_role`, `sender_partner_id`, `receiver_partner_id` | no | context. Roles: `LF`, `NB`, `MSB`, `ERP` |
| `business_outcome` | no | `IDENTIFIED`, `AMBIGUOUS`, `NOT_FOUND`, `ACCEPTED`, `REJECTED`, `VALIDATION_REJECTED`, `PROCESSED`, `PROCESSING_ERROR`, `UNKNOWN` |
| `http_status`, `error_code`, `error` | no | result of the observed operation; `error` is cleaned before storage |
| `malo_id_present`, `melo_id_present` | no | `true`, `false` or not reported. The number itself is never accepted |
| `attempt_no` | no | attempt of the source within one operation, starting at 1 |
| `source_version`, `message_version` | no | order given by the source |
| `raw_status` | no | original status text of the source |

Unknown fields are refused. `null` and a missing field both mean "not reported" and are different from
`false`: only an explicit `false` can raise a finding.

## Steps

| Step | Kind | Opens a process | Special rule |
|---|---|---|---|
| `MALO_IDENT_REQUEST` | request | yes | is allowed without MaLo-ID |
| `MALO_IDENT_RESPONSE` | reply | | |
| `LIEFERBEGINN_SUBMIT` | request | | MaLo-ID required |
| `LIEFERBEGINN_CONFIRM` | reply | | completes a supplier switch |
| `MESSWERT_EXPECTED` | request | yes | |
| `MESSWERT_RECEIVED` | reply | | MeLo-ID required |
| `MESSWERT_PROCESSED` | reply | | completes meter data |
| `STAMMDATEN_SUBMIT` | request | yes | |
| `STAMMDATEN_CONFIRM` | reply | | completes a master data change |

## Identity

The key is `(workspace, source_id, event_id)`. The content is normalized, sorted and hashed, so key order and
time zone notation do not matter.

| Situation | Answer of `POST /api/v1/events` | Effect |
|---|---|---|
| New event | 202 | stored, job created |
| Same key, same content | 200, `DUPLICATE` | redelivery counted, nothing else |
| Same key, other content | 409 | quarantine and one incident; the first version stays valid |
| Invalid shape | 422 | nothing stored |
| Wrong or missing service token | 401 or 403 | nothing stored |

A `422` *inside* an event is a normal, valid fact and is answered with 202.

## Heartbeat

`POST /api/v1/events/heartbeat` with the same token and no body answers 204 and says: "everything that happened
so far has been sent". Without events nobody can tell a quiet sender from a broken one, so a deadline is judged
only while the source has reported within the last five minutes, by an event or by this call.

## Push example

Create the source once; the token is shown only then. A demo workspace has a fixed clock, so use times around
15 January 2026 there, or a workspace with the system clock for real times:

```bash
docker compose exec -T api python -m app.cli source create partner-01 --workspace quick --adapter push --name "Beispielquelle"
```

Send events with `Authorization: Bearer <token>` to `/api/v1/events`. This changes the workspace, so
`demo verify` will afterwards ask for a fresh one.

## File import

One JSON object per line in the folder `imports`, at most 20 MB and 32 kB per line. The file is read line by
line, and a repeated import only finds duplicates. Invalid lines are reported with their number and stay listed as
unreadable until a corrected copy under the same file name was imported or somebody has confirmed them. Give every
export a name of its own, otherwise the next one counts as the corrected copy of the last. The `source_id`
in the file has to be the name of the source, which is created once:

```bash
docker compose exec -T api python -m app.cli source create datei-01 --workspace quick --adapter jsonl --name "Dateiimport"
```

```bash
docker compose exec -T api python -m app.cli import jsonl beispiel.jsonl --workspace quick --source datei-01
```
