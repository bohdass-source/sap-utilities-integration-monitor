# Implementation status

Version 0.1.0, 2026-12-28. Only commands that were really run are listed as passed. All of them ran on one local
computer (Apple M4, macOS, Docker 29.8.0). Rows marked with 1 were run on 2026-12-27, before the review, and not again.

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
| Quick start from the README in a clean copy with an empty database (1) | passed, new secrets, all services healthy |
| `demo verify`, profiles quick, isolated, full, in new workspaces | no differences |
| The same after `docker compose down` and `up` (1) | no differences |
| `uv run pytest --cov` | 499 passed, 0 skipped, coverage 94 % (limit 85 %) |
| `ruff check`, `ruff format --check`, `mypy` | passed |
| `simulator.dataset --check`, `build_archive.py --check` | generated files are current |
| `npm run lint`, `typecheck`, `test` (30), `build` | passed; the build is part of the image |
| Playwright on the running stack | 27 passed, 0 skipped, two runs |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `pip-audit` (1) | nothing except CVE-2026-137940, ignored with a reason in the workflow |
| `gitleaks` (1) | findings only in `.env` and the build cache; both are ignored by Git |
| Start without Docker as in `operations.md` (1) | passed, sign-in and case checked over HTTP |
| Remote CI | **not run**. The workflow has never been executed on a server |

## Independent review

Several agents of the same language model reviewed the code and others tried to refute each finding. Of 124 findings
113 were confirmed; the check of the other 11 broke off, they were settled during the correction. The corrections were
then reviewed three more times. That found 19, 9 and 4 further points, many of them caused by earlier corrections, and
each of these now has a test. The corrections of the last 4 points and of two dialog errors found by the browser tests
were only tested, not reviewed again. No person has reviewed the code.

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
- Everything in one workspace is processed one after the other. If thousands of messages share one correlation id,
  each further one takes some tenths of a second (0.2 s with 3,000).
- Sign-in uses local accounts. Single sign-on is not part of this version.
- No license was chosen; that is a decision of the owner.

## Next step

Publish to a repository and run the workflow there once. After that, check the SAP Cloud Integration adapter against
a test tenant, beginning with the two unconfirmed points in [sources.md](sources.md).
