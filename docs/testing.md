# Tests

| Level | Where | What it needs |
|---|---|---|
| Unit | `backend/tests/unit` | nothing |
| Integration | `backend/tests/integration` | an empty PostgreSQL 16 with pgvector |
| Frontend | `frontend/src/**/*.test.ts` | Node 22 |
| Browser | `tests/e2e` | the running stack |

No test contacts a real system. The simulator runs inside the test process; model providers and SAP Cloud
Integration are replaced by local doubles.

## Backend

Start a database for tests, then run everything:

```bash
docker run -d --name suim-test-db -e POSTGRES_USER=suim -e POSTGRES_PASSWORD=suim -e POSTGRES_DB=suim -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16
```

```bash
cd backend && uv sync --locked && uv run pytest --cov
```

The suite creates the database `suim_test` and migrates it from zero. Another server can be set with
`TEST_DATABASE_URL`.

```bash
cd backend && uv run ruff check . ../simulator ../scripts && uv run ruff format --check . ../simulator ../scripts && uv run mypy app tests ../simulator ../scripts
```

Generated files are compared with their source:

```bash
PYTHONPATH=.:backend backend/.venv/bin/python -m simulator.dataset --check && python3 scripts/build_archive.py --check
```

## Frontend

```bash
cd frontend && npm ci && npm run lint && npm run typecheck && npm test && npm run build
```

## Browser

```bash
cd tests/e2e && npm ci && npx playwright install chromium && E2E_BASE_URL=http://127.0.0.1:3000 npm test
```

Take the port from `WEB_PORT` in `.env`. Each run creates three workspaces (`e2e-story-…`, `e2e-read-…`,
`e2e-work-…`), so it never touches your own data. They stay in the database afterwards. `npm run test:smoke` runs the short selection used in CI, and
`npm run screenshots` renews the pictures in `docs/images`.

| Variable | Default |
|---|---|
| `E2E_BASE_URL` | `http://localhost:3000` |
| `DEMO_USER_PASSWORD` | value in `.env` |
| `E2E_CLI`, `E2E_CLI_DIR` | `docker compose exec -T api python -m app.cli`, project folder |

The login limit of 10 per user and minute stays active. One run signs in each user once per workspace, so at
most two complete runs per minute are possible. Do not raise the limit for tests.

## Coverage of the acceptance criteria

| Criterion | Test |
|---|---|
| Main case, four attempts, three source repeats, one incident, one notification | `test_main_story`, browser test "operator finds the case…" |
| Transport success does not complete the corrected case | `test_recovery_needs_the_business_confirmation`, browser test "corrected input alone…" |
| S01 to S12 | `test_s01_…` to `test_s12_…` in `test_scenarios.py` |
| First request may lack the MaLo-ID | `test_first_identification_request_without_malo_is_no_error` |
| Order of events | `test_order_of_arrival_does_not_change_the_result` with 20 random orders |
| 10:00, 15:00, exactly on time, change of clocks | `test_waiting_states`, `test_reply_around_the_deadline`, `test_duration_is_elapsed_time_across_the_clock_change` |
| Parallel duplicates, conflicts and failures | `test_parallel_…` in `test_reliability.py` |
| Crash before commit, lost lease, poison job, checkpoint, outbox | `test_crash_…`, `test_worker_that_lost_its_lease_cannot_commit`, `test_job_that_kills_every_worker_ends_as_dead`, `test_outbox_repeat_creates_no_second_notification` |
| Roles, foreign workspace, CSRF, deactivated user, live updates, downloads | `test_access.py`, `test_guards.py`, `test_reports.py` |
| The business role sees its own team only, in every list, figure, export and explanation | `test_team_scope.py` |
| Missing replies are judged only while the source was observed | `test_observation_limits.py` |
| Withdrawn and manual links | `test_linking.py` |
| Failed requests, lost sessions and repeated clicks in the browser | `resilience.spec.ts`, `command.test.ts` |
| Failing, slow or manipulated model, no external traffic by default | `test_explanations.py`, `test_search.py` |
| Cloud Integration paging, links, changed status, unsafe configuration | `test_cloud_integration.py` |
| Report equals list and API | `test_report_equals_list`, browser test "report equals the API and the history" |
| Figures equal their lists; audit log cannot be changed | `test_figures.py` |

## Continuous integration

For every push and pull request, `.github/workflows/ci.yml` runs the backend and frontend checks, a check for
vulnerable packages and secrets, the quick profile and the short browser selection (`test:smoke`). The full
profile and all browser tests are a manual run with the option `full`. **The workflow has not run on a remote
server yet.** Local results are in [implementation-status.md](implementation-status.md).
