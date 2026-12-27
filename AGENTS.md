# Working on this repository

The task description is [docs/MASTER-PROMPT.md](docs/MASTER-PROMPT.md); progress is in
[docs/implementation-status.md](docs/implementation-status.md).

## Rules that must not be broken

- Read only. Never add a function that sends, repeats or corrects a business message, or changes SAP data.
- Technical status, business status and incident status stay independent. HTTP 200 never completes a process.
- Unknown is not false. A field that the source did not report stays `null` and raises no finding.
- `project()` in `backend/app/domain/projection.py` stays pure: no clock, database or network access.
- The simulator never imports `app`. Expected results come from its scenario definitions, never from the
  application. If `demo verify` fails, look for the defect; do not adjust `expected.json` to the output.
- No payloads, tokens, headers or personal data in logs, audit entries or error answers.
- No URL from the user interface. Endpoints come from the server configuration only.
- A language model only phrases the hypothesis and the next steps. Facts, status, owner and the answer about
  repetition always come from rules.
- Every demo screen, export and picture shows "Simulation". Only fictional data.

## Languages

Code, comments and technical documents in English. User interface, runbooks, exports and `docs/de` in German.

## Layout

| Path | Content |
|---|---|
| `backend/app/domain` | pure rules, contract, projection, problem catalogue |
| `backend/app/services` | use cases with database access |
| `backend/app/adapters` | sources |
| `backend/app/ai` | explanations, search, evaluation |
| `backend/app/api`, `auth`, `workers` | HTTP, access, worker and scheduler processes |
| `simulator` | independent data and the expected results |
| `frontend/src` | Next.js application; `features` holds the pages |
| `tests/e2e` | Playwright |
| `runbooks/de`, `fixtures` | knowledge, expectations, contract examples, evaluation questions |

## Checks before you finish

All commands are in [docs/testing.md](docs/testing.md). At least:

```bash
cd backend && uv run ruff check . ../simulator ../scripts && uv run ruff format --check . ../simulator ../scripts && uv run mypy app tests ../simulator ../scripts && uv run pytest
```

```bash
cd frontend && npm run lint && npm run typecheck && npm test
```

After a change of the API, run `uv run python ../scripts/export_openapi.py` in `backend` and
`npm run api:types` in `frontend`. Schema changes need an Alembic migration. `frontend/AGENTS.md` is written by Next.js.
