# Architecture

## Processes

| Service | Task | Network |
|---|---|---|
| `db` | PostgreSQL 16 with pgvector. Data, job queue, outbox and search | internal only |
| `migrate` | `alembic upgrade head`, runs once before everything else | internal |
| `api` | FastAPI: sessions, reading, user decisions, push endpoint, live updates | internal, front |
| `worker` | processes events, evaluates deadlines, sends the outbox, reads sources | internal, front |
| `scheduler` | looks every 5 seconds for due work and only creates jobs; hourly cleanup of technical rows | internal |
| `simulator` | independent source systems over HTTP | front |
| `web` | Next.js. Serves the pages and forwards `/api` to the API on the same address | front |

Profile `observability` adds an OpenTelemetry Collector, Prometheus and Grafana in a network of their own.

There is no broker. PostgreSQL holds the work together with the data, so both are saved or neither. A second
executor for the same job does not exist: the scheduler never does the work itself.

## From event to incident

1. **Intake.** A source is read by the worker, imported from a file or pushes events with its service token.
   The payload is validated, sensitive text removed, and event plus job are stored in one transaction. The
   unique key `(workspace, source, event_id)` decides about duplicates; other content goes to quarantine.
2. **Lease.** The worker takes a batch with `FOR UPDATE SKIP LOCKED`, commits the lease and only then starts.
   No transaction stays open during a network call.
3. **Linking.** Only references decide, in this order: process id, operation id within the source,
   correlation id. One candidate links, several mean `AMBIGUOUS`, none means `PENDING` until the request
   arrives. A link by correlation id alone must not contradict the named partners. The rules are a pure function of
   all known facts (`domain/linking.py`), and every message that a new fact may concern is decided again. The order
   of arrival therefore has no influence. A withdrawn link is recorded. Links made by a person are never changed.
   Similar times or texts never link anything. A person can link by hand, with a reason.
4. **Projection.** `domain/projection.py` calculates status, waiting time, deadlines and findings of one
   process from all its observations, sorted by business time. It is a pure function. Arrival order,
   repetition and restarts therefore cannot change the result for the same linked events.
5. **Incidents.** Findings are compared with the stored episodes. An aggregation key of process, operation
   and cause, together with a partial unique index, allows one active episode. An outage of a source gives one
   incident with a list of affected processes.
6. **Effect.** Projection, incident, outbox row and the end of the job are written in one transaction. It
   fails if the worker has lost its lease. A notification key prevents a second message.

One advisory lock per workspace serializes steps 3 to 6. It costs parallel speed inside a workspace and
removes the race between a request and its reply. The measured effect is in [demo-results.md](demo-results.md).

## Lost visibility

"No reply in the database" is only evidence if the source was read completely up to the deadline. That moment
is the *observation horizon* of the source. It ends before the oldest event that is still waiting, whose
processing failed for good, or that nobody could read. A push source has to report at least every five minutes,
by an event or a heartbeat. Beyond the horizon a deadline shows `OBSERVATION_GAP` and the process `UNKNOWN`,
never a violation.

## Time

Everything is stored in UTC and shown in Europe/Berlin. Demo workspaces have a fixed clock, 15 January 2026,
10:15; continuing a scenario moves it forward. All others, such as `live`, use the system clock. The header shows
"Demozeit" for the first and "Datenstand" for the second kind.

## Data model

Workspace scope is part of every table with business data.

| Group | Tables |
|---|---|
| Access | `workspaces`, `users`, `memberships`, `sessions` |
| Sources | `sources`, `partners`, `interfaces`, `checkpoints`, `fetch_attempts`, `rejected_entries` |
| Facts | `inbox`, `quarantine`, `observations`, `messages`, `links` |
| Projection | `process_instances`, `process_steps`, `deadlines`, `policy_versions` |
| Work | `incidents`, `incident_affected`, `incident_events`, `assignments`, `notifications` |
| Reliability | `jobs`, `outbox`, `idempotency_keys`, `stream_events` |
| Knowledge | `runbooks`, `historical_incidents`, `explanations` |
| Evidence | `reports`, `audit_events` (append only, enforced by a trigger) |

## Live updates

Changes write a small row with kind and identifier. The API sends them as server-sent events after checking
workspace and team. The page then loads the data through the normal, protected endpoints.

## Decisions

| Decision | Reason | Price |
|---|---|---|
| Recalculate instead of updating a status | late and repeated facts cannot damage the state | more reading per event |
| Queue in PostgreSQL | one transaction for data and work, one system less | throughput limited by the database |
| Simulator separate from the application | expected results are independent, defects cannot hide in shared code | some definitions exist twice |
| Rules before language model | the demo works offline, every statement has evidence | hypotheses are limited to 25 known causes |
| Report stores its content | an old report never changes | storage |
