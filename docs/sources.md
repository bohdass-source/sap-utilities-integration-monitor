# Sources

Only what is listed as "confirmed" was taken from a source. Everything else in this project is an assumption
for teaching purposes. All pages were opened on **2026-12-27**. If a page is not available, the demo still
works; it depends on none of them.

## SAP Cloud Integration

The SAP Help pages need JavaScript. A plain download returns only the title, so they were read in a browser.
None of them shows a version number.

| Source | Confirmed | Used in |
|---|---|---|
| [Message Status](https://help.sap.com/docs/integration-suite/sap-integration-suite/message-status?locale=en-US) | The names of the technical statuses. `RETRY` means that the source side repeats, `FAILED` is final, `ABANDONED` can still change, `CANCELLED` may be overwritten | [statuses.md](statuses.md) |
| [Query Options](https://help.sap.com/docs/cloud-integration/sap-cloud-integration/query-options) | `$filter`, `$select`, `$orderby`, `$top`, `$skip`; at most 1000 entries per call, then a next link; time literals are read as UTC; queries by message id should not be mixed with other conditions | `cloud_integration.py` |
| [Message Processing Log](https://help.sap.com/docs/integration-suite/isuite-integrations-and-apis/message-processing-log?locale=en-US&state=PRODUCTION&version=CLOUD) | Purpose of the log and of processing attempts | [source-mapping.md](source-mapping.md) |
| [Message Processing Logs](https://help.sap.com/docs/cloud-integration/sap-cloud-integration/message-processing-logs) and [HTTP Calls and URI Components](https://help.sap.com/docs/cloud-integration/sap-cloud-integration/http-calls-and-uri-components) | Resource `MessageProcessingLogs` under `/api/v1`, reading over HTTP, role template `MonitoringDataRead` (Cloud Foundry) | `cloud_integration.py` |
| SAP document on message processing logs in the catalogue on api.sap.com | logs are kept for 30 days, times in UTC, `CorrelationId` connects flows, `MessageGuid` is unique | [source-mapping.md](source-mapping.md) |

**Not confirmed by SAP pages:** the exact JSON form of dates (`/Date(…)/`) and of the envelope (`d.results`,
`__next`) come from the general OData V2 format and from public client libraries. The complete list of
properties was seen in secondary sources only. No tenant was contacted. Both points have to be checked first
when a real system is connected.

No source was found for a general SAP IS-U or S/4HANA Utilities monitoring interface. There is therefore no
adapter for it.

## German energy market

| Source | Confirmed | Consequence |
|---|---|---|
| [Bundesnetzagentur, Mitteilung Nr. 58](https://www.bundesnetzagentur.de/DE/Beschlusskammern/BK06/BK6_83_Zug_Mess/835_mitteilungen_datenformate/Mitteilung_58/Mitteilung_Nr_58.html?nn=875498) | Published on 1 October 2026 for use from 1 April 2027. Lists changed documents with version numbers, among them rules for transmission paths | Formats change by date and version. This project copies none of them |
| [koenig.solutions, MaLoIdent](https://www.koenig.solutions/is-u/maloident) | Product page. Describes MaLo identification over REST in the context of the 24-hour supplier switch, and monitoring of messages and processes | Business background only. It is no technical specification, and nothing here describes that product or company |

## Security

| Source | Confirmed | Used in |
|---|---|---|
| [OWASP Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) | Kinds of data that do not belong in logs, among them session ids, tokens, passwords and personal data | `core/logging.py` |
| [OWASP LLM Prompt Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) | Separate instructions from data, check the output, least privilege, human control | [ai.md](ai.md) |

## Technical documentation

Consulted for the versions pinned in `uv.lock`, `package-lock.json` and `compose.yaml`: FastAPI, SQLAlchemy 2.1,
pgvector, Next.js 16, Playwright, the Ollama API (`/api/chat`, `/api/embed`) and the
[Prometheus exporter of the OpenTelemetry Collector](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/exporter/prometheusexporter/README.md)
for version 0.167.0.
