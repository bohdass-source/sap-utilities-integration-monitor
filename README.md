# SAP Utilities Integration Monitor

A local web application that follows simulated German electricity-market processes across several SAP-like
systems and answers one question per case: **what is stuck, since when, why, and who should act?**

> **Independent portfolio project.** All companies, identifiers and messages are fictional. The project is
> not affiliated with SAP or any market participant, contains no SAP software and makes no claim of
> conformity with GPKE, WiM, EDIFACT, AS4, EDI@Energy or an SAP release. It never sends a business message.

![One case with its three status layers](docs/images/fall.png)

## The problem

A supplier switch touches several systems. Each one logs its own technical result, and "message delivered"
is easily mistaken for "process finished". In the main demo case the grid operator returned a MaLo-ID, the
follow-up request lost that field, and the source repeated the unchanged request three times. All four
attempts failed with HTTP 422. No repetition could ever have helped.

The monitor therefore keeps three layers apart and never derives one from another:

| Layer | Question | Main case |
|---|---|---|
| Technical processing | Was the message transported and accepted? | Failed, HTTP 422 |
| Business process | Did the partner confirm the business step? | Blocked |
| Incident | Is somebody working on it? | Open |

## Quick start

You need Docker with Compose v2 and Python 3. Nothing else has to be installed.

```bash
python3 scripts/init_demo.py
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T api python -m app.cli demo seed --profile quick --seed 42
docker compose exec -T api python -m app.cli demo verify --profile quick
docker compose exec -T api python -m app.cli demo show PROC-2026-00482
```

The first command writes random local secrets to `.env`, picks free ports and prints the addresses. By
default the application is at <http://127.0.0.1:3000>, the API documentation at
<http://127.0.0.1:8000/docs> and readiness at <http://127.0.0.1:8000/ready>.

Sign in to the workspace `quick` with one of the demo users. The password is `DEMO_USER_PASSWORD` in `.env`.

| User | Role | May |
|---|---|---|
| `support` | IT support | work on incidents, read all technical data |
| `beratung` | SAP consultant | additionally close incidents and link messages by hand |
| `fachbereich` | Business department | see the incidents of its own team, comment, confirm the business result |
| `audit` | Auditor | read everything, change nothing |
| `admin` | Administration | additionally manage users and deadlines, continue the simulation |

Then follow the main case: open `PROC-2026-00482`, read the evidence, ask for the explanation. As `admin`,
use "Korrigierten Eingang simulieren". The transport succeeds, yet the process stays open until the separate
business confirmation arrives. A three-minute script in German is in
[docs/de/Demo-Leitfaden.md](docs/de/Demo-Leitfaden.md).

The larger profile runs in its own workspace, see [docs/operations.md](docs/operations.md):

```bash
docker compose exec -T api python -m app.cli demo seed --profile full --seed 42
```

## How it works

```mermaid
flowchart LR
  subgraph Sources
    SIM[Local simulator]
    FILE[JSONL file]
    PUSH[Push with service token]
    CPI["SAP Cloud Integration log<br/>(off by default, read only)"]
  end
  SIM & CPI -->|read only| W
  FILE & PUSH --> IN[(Inbox)]
  W[Worker] --> IN
  IN --> J[(Jobs with lease)]
  J --> W
  S[Scheduler] -->|due work| J
  W --> P[Projection: process, deadline, incident]
  P --> OUT[(Outbox)] --> N[Internal notification]
  P --> API[FastAPI] --> WEB[Next.js, German UI]
```

One transaction stores an event together with its processing job. The worker recalculates the whole process
from its observation history, so late, repeated or reordered events lead to the same result. If a source was not
read, the monitor says "unknown" instead of blaming the partner. Details:
[docs/architecture.md](docs/architecture.md).

## Input and output

A normalized event (shortened, full contract in [docs/event-contract.md](docs/event-contract.md)):

```json
{
  "schema_version": 1, "source_id": "sim-lf-01", "event_id": "EV-0482-04",
  "process_id": "PROC-2026-00482", "step": "LIEFERBEGINN_SUBMIT",
  "occurred_at": "2026-01-15T09:04:00Z", "technical_status": "FAILED",
  "business_outcome": "VALIDATION_REJECTED", "http_status": 422,
  "error_code": "MISSING_MALO_ID", "malo_id_present": false, "attempt_no": 1
}
```

What `demo show` prints for the case (shortened; the incident number depends on the processing order):

```json
{
  "process_id": "PROC-2026-00482", "process_type": "Lieferantenwechsel",
  "status": "FAILED", "http_status": 422, "error": "Missing Marktlokations-ID",
  "retry_count": 3, "business_status": "BLOCKED", "monitor_sends": 0,
  "incidents": [{ "rule": "MISSING_MALO_ID", "priority": "HOCH",
    "owner_team": "Marktkommunikation", "evidence": ["EV-0482-03", "EV-0482-04", "EV-0482-07"] }]
}
```

## What has been proven, and how

| Part | Simulation | Contract tested | Live verified |
|---|---|---|---|
| Event intake, projection, deadlines, incidents, reports | yes | yes | no, no real source |
| Local source simulator over HTTP | yes | yes | not applicable |
| JSONL import, push endpoint | yes | yes | no |
| SAP Cloud Integration Message Processing Logs (OData V2) | no | yes, with local doubles | **no, no tenant was contacted** |
| SAP IS-U, S/4HANA Utilities, market partners | names in the simulation only | no | **no, not configured** |
| Explanation from rules | yes | yes | not applicable |
| Explanation and search with local Ollama | yes | yes | yes, one local run, see [docs/ai.md](docs/ai.md) |
| Explanation with OpenAI | no | yes, with local doubles | **no, API never called** |

Measured results of both profiles are in [docs/demo-results.md](docs/demo-results.md).

## More pictures

| | |
|---|---|
| ![Overview](docs/images/uebersicht.png) | ![Rule-based explanation](docs/images/erklaerung.png) |
| ![Deadlines](docs/images/fristen.png) | ![Causes](docs/images/fehleranalyse.png) |

## Known limitations

- The process model is a simplified teaching model with four process types. It is no reference for real
  market rules, and the deadlines (10, 15 and 60 minutes) are an invented internal policy.
- Technical logs alone do not show business replies. With the Cloud Integration source, processes stay
  unassigned, and a failed message without a known process opens no incident.
- The Cloud Integration source uses a static bearer token. There is no OAuth token renewal.
- Passwords are local accounts. There is no single sign-on, no e-mail and no password reset.
- The login limit counts inside one API process. Several API replicas would need a shared counter.
- The runbook search still offers unrelated runbooks for some questions, see the measured refusal rate in
  [docs/ai.md](docs/ai.md).
- Continuous integration is written but has never run on a remote server.
- There is no license yet. The owner has to choose one; until then all rights are reserved.

## Documentation

[Architecture](docs/architecture.md) · [Event contract](docs/event-contract.md) ·
[Statuses and deadlines](docs/statuses.md) · [Metrics](docs/metrics.md) ·
[Source mapping](docs/source-mapping.md) · [AI and search](docs/ai.md) · [Security](SECURITY.md) ·
[Tests](docs/testing.md) · [Operations](docs/operations.md) · [Results](docs/demo-results.md) ·
[Sources](docs/sources.md) · [Status](docs/implementation-status.md)

German project documents: [Lastenheft](docs/de/Lastenheft.md) · [Pflichtenheft](docs/de/Pflichtenheft.md) ·
[Ist-Analyse](docs/de/Ist-Analyse.md) · [Soll-Konzept](docs/de/Soll-Konzept.md) ·
[Testkonzept](docs/de/Testkonzept.md) · [Benutzerhandbuch](docs/de/Benutzerhandbuch.md) ·
[Demo-Leitfaden](docs/de/Demo-Leitfaden.md)
