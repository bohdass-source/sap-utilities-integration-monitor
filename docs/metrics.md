# Business figures

One rule for all figures: they follow the filter of the page and the role of the user. "Keine Daten" is shown
when there is nothing to divide by, never 0 % or 100 %.

| Figure | Definition |
|---|---|
| Aktive Störungen | incidents in `OPEN`, `ACKNOWLEDGED` or `IN_PROGRESS` |
| Kritische Störungen | active incidents with priority `KRITISCH` |
| Überfällige Antworten | deadlines in `BREACHED`: violated and still without reply |
| Verletzte Fristen | `BREACHED` plus `MET_LATE` |
| Technische Fehlerquote | messages `FAILED` / (`FAILED` + `COMPLETED`). Every other status is counted separately and listed |
| Vorgänge nach Status | number of processes per business status |
| Wiederholte Zustellungen | identical events delivered again. Re-reading by the monitor itself does not count |
| Zeit bis Zuweisung | median and 95th percentile from opening to first assignment |
| Zeit bis Lösung | the same, up to the first `RESOLVED` |

The two durations show the number of measured cases and, separately, the number of cases that are still open.
Open cases are not part of the percentiles, so a short median with many open cases is no success.

## Filters

Incidents know more properties than messages. Period, source, interface, partner, process type and team apply
to everything directly. If a filter names something only an incident has (status, priority, cause, search
text), the process and message figures cover the processes behind the matching incidents. The period of an
incident is its opening, of a process its start, of a message its first observation.

A test compares every figure with the length of the list behind it
(`test_figures_equal_the_lists_behind_them`), and another compares reports with the lists.

## Technical metrics

`/metrics` of the API and port 9100 of the worker offer Prometheus metrics with the prefix `suim_`. The
scheduler publishes only general process values, which show that it is running.
Labels contain closed vocabularies only, never identifiers. See [operations.md](operations.md) for the
prepared dashboard.
