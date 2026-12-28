# Security

This is a demonstration for one computer. It has not been reviewed by a third party and is not meant for
real customer data. Please report a problem privately to the owner of the repository.

## What is protected, and how

| Risk | Measure |
|---|---|
| Stolen or guessed login | Argon2 password hashes, random session tokens stored only as hashes, HttpOnly and SameSite cookie, 8 hour lifetime, 10 attempts per user and minute |
| Foreign website triggers a change | CSRF token of the session is required for every command |
| Access to foreign data | Every query is limited to the workspace; the business role additionally to its team. Unknown and foreign identifiers give the same answer (404). Checked for pages, live updates and report downloads |
| Deactivated user keeps working | The membership is checked with every request; open live connections end |
| Foreign or forged events | Every source has its own service token, stored as a hash and shown once. The `source_id` of an event has to match the token |
| Changed copy of an event | Quarantine; the first version stays valid |
| Lost traces | Audit entries for decisions and administration; triggers in the database refuse `UPDATE`, `DELETE` and `TRUNCATE`. The owner of the database could remove the triggers |
| Double click, network repeat | Idempotency key per business command, version check per incident. Sign-in, sign-out and the change of the workspace have no key |
| Sensitive text in error messages | Credentials, e-mail addresses, telephone numbers, IBAN, MaLo, MeLo and meter numbers are removed by patterns before storage. Names and addresses are not recognized. Logs contain named fields only, never payloads or headers |
| Manipulated link of a source | A "next page" link may only lead to the same resource, because the credentials travel with it. The user interface accepts no addresses at all |
| Formulas in exported files | Cells that start like a formula are neutralized in CSV and XLSX |
| Instructions inside messages | Text from messages is passed to a model as data only. The model has no tools; its answer has to match a schema and may only cite the evidence and runbooks it received |
| Data leaves the computer | No external call by default. OpenAI needs provider, key and a second switch, and then every single question has to be asked for explicitly. Known identifiers are removed or replaced by aliases first; see the limit in [docs/ai.md](docs/ai.md) |

Tests for these points: `test_access.py`, `test_team_scope.py`, `test_guards.py`, `test_figures.py`,
`test_reliability.py`, `test_explanations.py` and `test_cloud_integration.py` in `backend/tests/integration`.

## Containers

Only the web application and the API are published, both on `127.0.0.1`. The database is in an internal
network without a way out. All own containers run without root rights, with a read-only file system and
without Linux capabilities. The optional Grafana is read-only and has no account, so there is no default
password.

## Production mode

`ENVIRONMENT=production` refuses to start with demo mode, a demo password, insecure cookies, a weak token
pepper or the default database login. Without demo mode the simulation endpoints do not exist, and the first
administrator is created with `python -m app.cli admin create`. You still need TLS in front of the
application, backups, a shared login counter for several replicas and your own review.

## Known exception

`CVE-2026-137940` affects Pillow, which is installed only as a dependency of ReportLab. It needs ImageMath on a
crafted TIFF file. This application never opens an image, and there was no fixed version on 2026-12-27. The
dependency check in CI ignores this one entry; remove the exception as soon as a fix exists.
