# Operations

All commands are run in the project folder. `app.cli` below means
`docker compose exec -T api python -m app.cli`.

## Start, stop, update

| Task | Command |
|---|---|
| Start and wait until everything is ready | `docker compose up -d --build --wait` |
| Stop, data stays | `docker compose stop` |
| Remove the containers, data stays in the volume | `docker compose down` |
| State | `docker compose ps` |
| Logs of one service | `docker compose logs --tail 100 worker` |

`docker compose down -v` also deletes the database. There is no way back.

Migrations run automatically before the application starts. A backup is an ordinary PostgreSQL dump:

```bash
docker compose exec -T db pg_dump -U suim -Fc suim > backup.dump
```

## Profiles

| Profile | Content | Workspace |
|---|---|---|
| `quick` | main case and S01 to S12, 35 messages | `quick` |
| `full` | additionally 340 generated problem cases and normal traffic, 10,000 messages | `full` |
| `isolated` | second company for the separation test | `isolated` |
| `live` | continuous simulated events with the system clock | `live` |

```bash
docker compose exec -T api python -m app.cli demo seed --profile full --seed 42
```

```bash
docker compose exec -T api python -m app.cli demo verify --profile full
```

`verify` compares the *initial* state with `fixtures/<profile>/expected.json` and ends with an error code if
anything differs. After you have worked in a workspace it says so; create a fresh one instead:

```bash
docker compose exec -T api python -m app.cli demo seed --profile quick --workspace versuch-2
```

## Something is stuck

1. `docker compose ps`. A worker that is "unhealthy" has not finished a cycle for a while.
2. See the queue:

   ```bash
   docker compose exec -T api python -m app.cli jobs status
   ```

| You see | Meaning | Do |
|---|---|---|
| `PENDING` with an old time | worker does not run or cannot keep up | logs of `worker`, then `docker compose restart worker` |
| `LEASED` for more than a minute | worker died while working | nothing. After 60 seconds another worker takes over, without a second effect |
| `DEAD` | failed 5 times | read `last_error`, remove the cause, then `jobs requeue-dead` |
| source "Lesen angehalten" | login refused (401 or 403) | correct the access, then "Erneut prüfen" under Schnittstellen |
| source "Veraltet" | not read recently | check source and worker. Deadlines show a gap instead of violations until then |
| deadline "Nicht beobachtbar" | the time after the last reading is unknown | read the source again |

Each error answer contains a `trace_id` that also appears in the JSON logs and in the audit log.

## Metrics (optional)

```bash
docker compose --profile observability up -d --wait
```

Opens a read-only Grafana with a prepared dashboard at <http://127.0.0.1:3002> (`GRAFANA_PORT`). The
OpenTelemetry Collector reads the three Python processes, Prometheus keeps 15 days. The application sends
no traces. The three images need about 2.7 GB and are only loaded with this command. Stop it with:

```bash
docker compose --profile observability stop grafana prometheus otel-collector
```

## Without Docker for the application, for example in VS Code

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and a PostgreSQL 16 with pgvector, for
instance the test database from [testing.md](testing.md). Every service runs in a terminal of its own.
Settings are read from the environment, not from `.env`. Set this in every terminal:

```bash
export DATABASE_URL=postgresql+asyncpg://suim:suim@127.0.0.1:55433/suim SIMULATOR_URL=http://127.0.0.1:8090 SIMULATOR_TOKEN=local-only SOURCE_TOKEN_PEPPER=local-only DEMO_USER_PASSWORD=choose-one PYTHONPATH=.:..
```

| Folder | Command |
|---|---|
| `backend`, once | `uv sync --locked && uv run alembic upgrade head` |
| `backend` | `uv run uvicorn simulator.main:app --port 8090` |
| `backend` | `uv run uvicorn app.main:app --port 8000 --reload` |
| `backend` | `uv run python -m app.workers.worker` |
| `backend` | `METRICS_PORT=9101 uv run python -m app.workers.scheduler` |
| `backend`, once | `uv run python -m app.cli demo seed --profile quick` |
| `frontend` | `npm ci && API_INTERNAL_URL=http://127.0.0.1:8000 npm run dev` |

If port 8000 is taken, choose another one for the API and use it in `API_INTERNAL_URL` as well.
Worker and scheduler each open a port for metrics, 9100 by default, so the second one needs another number.

## Without demo data

Set `DEMO_MODE=false` and an empty `DEMO_USER_PASSWORD`, then create the first administrator:

```bash
docker compose exec api python -m app.cli admin create leitung --workspace produktion
```
