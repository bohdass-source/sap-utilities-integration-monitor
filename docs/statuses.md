# Statuses, deadlines and repetition

Three layers that are shown side by side and never derived from each other.

## Technical processing

Reported by the source, original code kept in `raw_status`.

| Status | Shown as | Meaning here |
|---|---|---|
| `PROCESSING` | In Verarbeitung | not finished |
| `COMPLETED` | Technisch zugestellt | transport and technical processing worked. Says nothing about the business reply |
| `RETRY` | Quelle wiederholt | the *source* repeats. The monitor does nothing |
| `FAILED` | Fehlgeschlagen | final failure of this message |
| `ESCALATED` | Eskaliert | error raised by the source |
| `ABANDONED` | Abgebrochen, Ergebnis offen | not finished; may still change |
| `CANCELLED`, `DISCARDED` | Storniert, Verworfen | ended without a result |
| `UNKNOWN` | Unbekannt | not reported, or an unknown code |

Origin of these names: [sources.md](sources.md). Mapping: [source-mapping.md](source-mapping.md).

## Business process

| Status | Reached when |
|---|---|
| `NEW` | only the opening request is known |
| `WAITING_FOR_REPLY` | a request was delivered and its business reply is missing |
| `IN_PROGRESS` | steps are running, no reply is awaited |
| `BLOCKED` | the last result of an operation is an error; a correction is needed |
| `REJECTED` | the partner refused the business step |
| `COMPLETED` | a positive business reply for the final step exists and no operation is open |
| `UNKNOWN` | visibility was lost, or the source ended without a clear result |

If several operations disagree, the most serious one wins: `BLOCKED`, `REJECTED`, `UNKNOWN`,
`WAITING_FOR_REPLY`, then the rest. Two contradictory final states of one message with the same time and no
version cannot be ordered; the process is marked for a manual check.

## Incident

```mermaid
stateDiagram-v2
  [*] --> OPEN
  OPEN --> ACKNOWLEDGED
  OPEN --> IN_PROGRESS
  ACKNOWLEDGED --> IN_PROGRESS
  ACKNOWLEDGED --> RESOLVED
  IN_PROGRESS --> RESOLVED
  RESOLVED --> IN_PROGRESS
  RESOLVED --> CLOSED: consultant or admin
  OPEN --> CLOSED: false alarm only
  ACKNOWLEDGED --> CLOSED: false alarm only
  IN_PROGRESS --> CLOSED: false alarm only
```

- Resolving, closing and reopening need a reason of at least 10 characters and the current version number.
- IT support may resolve; only consultant and administration may close.
- The system never resolves or closes anything. An observed recovery is shown and proposed to staff.
- Closing without an observed recovery is possible only as an explicit, documented decision.
- A failure that happens after the decision opens a new, linked episode. A late copy of an old event does not.

## Deadlines

Internal teaching policy, **not a legal or market deadline**. Real calendar time in UTC, counted from the
delivered request.

| Threshold | Default | Effect |
|---|---|---|
| Warning | 10 minutes | state `WARNING`, no incident |
| Violation | 15 minutes | state `BREACHED`, one incident |
| Escalation | 60 minutes | second notification; medium and low priority become high |

| State | Meaning |
|---|---|
| `RUNNING`, `WARNING` | waiting |
| `MET` | reply in time. Exactly on the deadline counts as in time |
| `BREACHED` | violated, reply still missing |
| `MET_LATE` | violated, reply arrived later. The violation stays in the history |
| `OBSERVATION_GAP` | the source was not read up to the deadline, so nothing is proven |
| `CANCELLED` | the wait no longer exists after a new evaluation. A violation that was already recorded stays visible |

What counts is the time *in* the reply, not its arrival here. If a reply that was in time arrives late over
the network, the finding is withdrawn and the correction is recorded in the incident and in the audit log.
A new policy version applies to waits that start afterwards; earlier waits keep theirs.

## Three separate counters

| Counter | Who repeats | Limit |
|---|---|---|
| Attempts of the source | the observed system | none here, only shown |
| Reading a log | this application | 3 repeats after the first try, only for network errors, 429, 502, 503, 504. Growing waiting time with random part, `Retry-After`, total budget of 60 seconds |
| Background job | worker | 5 attempts, then `DEAD` and visible |

401, 403 and an answer that cannot be read as a page of events are never repeated. The source is paused, one
incident is opened for IT, and somebody has to resume it after the cause was fixed, see
[operations.md](operations.md). A single unreadable entry does not stop the source. It is listed under
Schnittstellen, and deadlines are not judged beyond it until somebody has checked it.
"Erneut prüfen" only reads again. The answer to "should it be sent again?" comes from the rule catalogue
and is always a decision for people; the application has no function for sending.

## Problem catalogue

25 causes in `backend/app/domain/problem_catalog.json`, each with category, priority, team, finding,
hypothesis, next steps and one runbook (`RB-DE-001` to `RB-DE-025`). Anything that is not recognized becomes
`UNKNOWN_CAUSE` with an empty hypothesis.
