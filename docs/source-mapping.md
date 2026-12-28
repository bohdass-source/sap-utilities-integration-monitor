# Source mapping

| Source in the user interface | Adapter | State |
|---|---|---|
| Names with "(Simulation)" | `demo` | local simulator, invented contract |
| Import | `jsonl` | contract of this project |
| Push | `push` | contract of this project |
| SAP Cloud Integration | `cloud_integration` | read only, off by default, **tested with local doubles only** |
| SAP IS-U, S/4HANA Utilities, SAP PO, market partner portals | none | **Nicht konfiguriert** |

There is no general SAP IS-U endpoint in this project, because no public contract was found that would
justify one. A real connection needs the interface description of the concrete system.

## SAP Cloud Integration, Message Processing Logs

Resource `MessageProcessingLogs` of the OData V2 API, root `<CPI_BASE_URL>`, for example ending in `/api/v1`.
Only `GET`. Basis and open points: [sources.md](sources.md).

| Field there | Field here | Note |
|---|---|---|
| `MessageGuid` | `message_id` | unique per message |
| `MessageGuid`, `LogEnd`, `Status` | `event_id` | one log entry changes in place, so every state becomes an event of its own |
| `CorrelationId` | `correlation_id` | shared by connected flows |
| `IntegrationFlowName` | `interface_id` | dropped if it contains characters outside the contract |
| `LogEnd`, else `LogStart` | `occurred_at` | UTC |
| `Status` | `technical_status`, `raw_status` | unknown codes become `UNKNOWN`, the original stays visible |
| not available | `business_outcome`, `process_id`, `malo_id_present`, `http_status` | stay empty. Nothing is guessed |

How it reads:

- New messages: `LogStart ge` last known time minus 15 minutes, ascending. The start time never changes, so
  pages stay stable while new messages arrive.
- Unfinished messages (`PROCESSING`, `RETRY`, `ABANDONED`): asked for again by their id, at most 50 per run.
- Further pages: the link of the server, only if it leads to the same resource.

Consequences and limits:

- States between two readings are not seen. Polling shows the latest state, not every state.
- If a log was deleted after its retention time, the last known status stays.
- Without a business reference, messages appear under "Marktkommunikation", "Nicht zugeordnet". They raise no incident on their
  own, not even when they failed. Linking by hand is possible.
- The token comes from the server configuration and is not renewed automatically. After a refused login the
  source is paused until `source resume`, see [operations.md](operations.md).

To switch it on for a tenant you are allowed to read, set `CPI_LIVE_ENABLED=true`, `CPI_BASE_URL` (https) and
`CPI_BEARER_TOKEN` in `.env` and restart the stack. Use an account that may only read monitoring data. The first
run against a real tenant has to be treated as a test. Real logs need a workspace of their own, because
everything in a demo workspace is labelled as simulation; the command refuses such a workspace. `admin create`
asks for a password and creates workspace and user:

```bash
docker compose exec api python -m app.cli admin create leitung --workspace produktion
```

```bash
docker compose exec -T api python -m app.cli source create cpi-01 --workspace produktion --adapter cloud_integration --name "Cloud Integration"
```
