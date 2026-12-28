# Measured results

All values were measured, none is estimated. They describe invented data on one computer and say nothing about
real processes or savings.

| | |
|---|---|
| Date | 2026-12-28 |
| Computer | Apple M4, 10 cores, 16 GB; Docker 29.8.0 with 10 cores and 7.7 GB |
| Stack | `docker compose up -d --build --wait`, one worker |
| Data | seed 42, demo time 15 January 2026, 10:15 (Berlin) |

## Comparison with the independent expectation

```bash
docker compose exec -T api python -m app.cli demo verify --profile quick
```

```bash
docker compose exec -T api python -m app.cli demo verify --profile full
```

`fixtures/<profile>/expected.json` is generated from the scenario definitions of the simulator, which shares no
code with the application. The comparison covers totals, the status of every single process, every incident
with cause, status, recovery, occurrences, priority and number of affected processes, unassigned and
quarantined events, redeliveries and first notifications.

| | quick | full |
|---|---|---|
| Messages | 35 | 10,000 |
| Processes | 15 | 2,000 |
| Interfaces | 9 | 15 |
| Suppliers / grid operators | 20 / 10 | 20 / 10 |
| Incidents, of these active | 9, 8 | 297, 236 |
| Problem scenarios / different causes | 10 / 10 | 350 / 25 |
| Time to load and process | 2.7 s | 15.7 s |
| **Differences from `expected.json`** | **none** | **none** |

On 2026-12-27 a second `seed` of the full profile reported `ALREADY_SEEDED` and changed nothing; the comparison still
matched. The same was true after `docker compose down` and `up`.

## Figures of the overview

| Figure | quick | full |
|---|---|---|
| Active / critical incidents | 8 / 1 | 236 / 12 |
| Overdue replies / violated deadlines | 1 / 2 | 47 / 56 |
| Technical failure rate | 7 of 35 = 20.0 % | 308 of 9,999 = 3.08 %, 1 message in `RETRY` not counted |
| Processes waiting / blocked / rejected | 4 / 3 / 1 | 50 / 168 / 28 |
| Processes completed / unknown | 6 / 1 | 1,726 / 28 |
| Redeliveries | 2 | 15 |
| Time to assignment, median / 95 % | 17 / 17 min, n = 1, 8 open | 44 / 83 min, n = 101, 196 open |
| Time to resolution, median / 95 % | 77 / 77 min, n = 1, 8 open | 107 / 143 min, n = 61, 236 open |

The durations are part of the invented data. With one case, the quick values are no statistics.

## Main case PROC-2026-00482

| Expected by the task | Result |
|---|---|
| Technical `FAILED`, HTTP 422, "Missing Marktlokations-ID", 3 repeats | the same |
| Business status `BLOCKED` | the same |
| One incident `MISSING_MALO_ID`, high priority, Marktkommunikation, 4 occurrences | the same |
| Evidence `EV-0482-03`, `EV-0482-04`, `EV-0482-07` | the same |
| Messages sent by the monitor | 0 |
| After the corrected request with HTTP 200 | `WAITING_FOR_REPLY`, incident still open |
| After the separate business confirmation | `COMPLETED`, incident still open until staff decides |

## Response times

20 sequential requests by one user, including network and database, median / 95th percentile in milliseconds. The
database also held about 70 other workspaces of earlier test runs.

| Request | quick | full |
|---|---|---|
| Overview with all figures | 9 / 10 | 39 / 43 |
| Incident list | 4 / 4 | 6 / 7 |
| Process list | 4 / 5 | 6 / 6 |
| Message list, page 50 | 4 / 5 | 12 / 12 |
| Deadlines | 5 / 6 | 14 / 15 |
| Cause analysis | 3 / 4 | 7 / 8 |
| History of the main case | 3 / 3 | 3 / 3 |
| Runbook search | 5 / 6 | 5 / 6 |

This is no load test. Parallel users, larger volumes and slower computers were not measured.

Results of the search and the language model are in [ai.md](ai.md), results of the test suites in
[implementation-status.md](implementation-status.md).
