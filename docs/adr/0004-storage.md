# ADR-0004: Store stop calls in PostgreSQL with field-level upserts

- **Status:** Accepted
- **Date:** 2026-12-13
- **Related requirements:** FR1, FR3, QA1, QA5

## Context

The collector (ADR-0003) polls SIRI-ET every 2 minutes, and the same trip and stop appear in many consecutive polls. Early polls have no actual times (the bus has not passed yet); later polls do. The first stop of a trip has no arrival time and the last stop has no departure time. The data must support training (actual − aimed per trip per stop), completeness measurement (QA1), and a later move to a cloud host (ADR-0002).

## Options considered

**Database**

| Option | Pros | Cons |
|---|---|---|
| PostgreSQL | Industry standard; native upserts (`ON CONFLICT`); runs on Windows and Linux; `pg_dump`/`pg_restore` for migration | Separate service to install |
| SQLite | Single file, zero setup | Weaker with concurrent writers (collector + API) |
| SQL Server Express | Familiar to the developer | Windows-centric; harder to move to a Linux VM |

**Update rule when the same stop call arrives again**

| Option | Pros | Cons |
|---|---|---|
| Overwrite the whole row | Simple | A missing value in a later poll erases a known actual time |
| Discard the new row if any field is null | Protects existing values | First stops (no arrival) and last stops (no departure) never update |
| Field-level merge: new non-null values win, nulls never overwrite | Keeps every known value; updates as data arrives | Slightly more complex SQL |

**Raw snapshot archive**

| Option | Pros | Cons |
|---|---|---|
| None | Least disk | A parser bug permanently loses data |
| Keep all, compressed | Full replay | Storage grows without bound |
| Keep 7 days, compressed (rolling) | Parser bugs can be fixed and data re-parsed; flat storage | Cleanup job required |

## Decision

1. **PostgreSQL**, installed as a Windows service (ADR-0002).
2. **One row per stop call per trip per operating day:**

| Column | SIRI-ET source |
|---|---|
| `service_date` | `DataFrameRef` |
| `service_journey_id` | `DatedVehicleJourneyRef` |
| `line_ref` | `LineRef` |
| `stop_sequence` | `Order` |
| `quay_id` | `StopPointRef` |
| `aimed_arrival`, `actual_arrival` | `AimedArrivalTime`, `ActualArrivalTime` |
| `aimed_departure`, `actual_departure` | `AimedDepartureTime`, `ActualDepartureTime` |
| `cancelled` | `Cancellation` |
| `last_updated` | Set by the collector |

   Primary key: `(service_date, service_journey_id, stop_sequence)`. Delay is not stored; it is computed as actual − aimed.
3. **Field-level upsert:** `INSERT ... ON CONFLICT DO UPDATE` with `COALESCE(new, old)` per column, so non-null values overwrite and nulls never erase a known value. `last_updated` is always refreshed.
4. **Rolling raw archive:** each poll's XML is saved gzip-compressed; files older than 7 days are deleted.
5. **Rows without actual times are stored**, and filtered out at training time. They are needed for completeness measurement (QA1) and cancelled trips.
6. **Portability:** all configuration (connection string, poll interval, client name, archive path) comes from environment variables; no OS-specific code.

## Consequences

- **Easier:** repeated polls are idempotent; collectors can run in parallel during a cloud migration without duplicates; parser bugs within 7 days are recoverable.
- **Harder:** upsert SQL is more complex than plain inserts; a cleanup step must run.
- **Revisit if:** the table grows enough to slow queries (consider partitioning by `service_date` or TimescaleDB), or the archive window proves too short or too long.