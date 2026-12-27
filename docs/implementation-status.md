# Implementation status

Version 0.1.0, 2026-12-27. Only commands that were really run are listed as passed. All of them ran on one local
computer (Apple M4, macOS, Docker 29.8.0).

| Phase | State | Evidence |
|---|---|---|
| A (P0) | Done | `PROC-2026-00482` visible in the browser from PostgreSQL, one incident, three source repeats |
| B (P0) | Done | Main story and S01 to S12 pass; the quick profile equals the independent expectation |
| C (P0) | Done | Main user scenario with four roles, report compared with the API, auditor check |
| D (P0) | Done | Full profile with 10,000 messages equals the independent expectation; CLI, Compose, 50 runbooks, documentation and a CI workflow exist |
| E (P1) | Done with local doubles | See the table of connections. No real SAP system and no paid service was contacted |

## Last complete check

| Check | Result |
|---|---|
| Quick start from the README in a clean copy with an empty database | passed, new secrets, all services healthy |
| `demo verify`, profiles quick, isolated, full | no differences |
| The same after `docker compose down` and `up` | no differences |
| `uv run pytest --cov` | 264 passed, 0 skipped, coverage 90.6 % (limit 85 %) |
| `ruff check`, `ruff format --check`, `mypy` | passed |
| `simulator.dataset --check`, `build_archive.py --check` | generated files are current |
| `npm run lint`, `typecheck`, `test` (15), `build` | passed; the build is part of the image |
| Playwright on the clean copy | 14 passed, 0 skipped |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `pip-audit` | nothing except CVE-2026-137940, ignored with a reason in the workflow |
| `gitleaks` | findings only in `.env` and the build cache; both are ignored by Git |
| Start without Docker as in `operations.md` | passed, sign-in and case checked over HTTP |
| Remote CI | **not run**. The workflow has never been executed on a server |

## Connections

| Connection | Simulation | Tested with local doubles | Verified against the real system |
|---|---|---|---|
| Local simulator | yes | yes | not applicable |
| JSONL import, push endpoint | yes | yes | no external sender |
| SAP Cloud Integration | | yes | **no** |
| SAP IS-U, S/4HANA Utilities, SAP PO, partner portals | | | **not configured, no adapter** |
| Ollama | | yes | yes, local run with `qwen3.5:4b` and `bge-m3` |
| OpenAI | | yes | **no**, no request was ever sent |

## Known limits

- One user at a time was measured. There is no load test.
- Search refuses unsuitable questions only half of the time in the test set, see [ai.md](ai.md).
- Texts of the language model were not rated for correctness.
- Accessibility was checked with keyboard and automated queries, not with a screen reader. Only Chromium was used.
- Everything in one workspace is processed one after the other.
- Sign-in uses local accounts. Single sign-on is not part of this version.
- No license was chosen; that is a decision of the owner.

## Next step

Publish to a repository and run the workflow there once. After that, check the SAP Cloud Integration adapter against
a test tenant, beginning with the two unconfirmed points in [sources.md](sources.md).
