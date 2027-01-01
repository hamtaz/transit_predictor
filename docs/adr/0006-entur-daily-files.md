# ADR-0006: Use Entur's daily files as the primary history source

- **Status:** Accepted
- **Date:** 2026-12-16
- **Related requirements:** FR1, FR3, QA1a, QA1b, QA5
- **Supersedes in part:** ADR-0002 (24/7 collector hosting) and ADR-0003 (2-minute polling)

## Context

ADR-0003 assumed that Entur provides no historical real-time data, so it had to be captured live. That is not the case: Entur publishes gzip-compressed CSV files of SIRI-ET data per datasource, including AKT. There is one file per day for the last 62 days, and monthly files before that.

The live collector needs the developer's PC on 24/7, and any outage longer than about 10 minutes permanently loses trips (ADR-0002). The prediction horizon is ~1 hour to 7 days, and Entur's ~1 hour real-time window is out of scope, so no requirement needs live data.

**Mapping to `stop_calls`** (ADR-0004). Timestamps are UTC strings, e.g. `2026-12-14 04:00:27 UTC`.

| `stop_calls` column | CSV column |
|---|---|
| `service_date` (key) | `operatingDate` |
| `service_journey_id` (key) | `serviceJourneyId` |
| `stop_sequence` (key) | `sequenceNr` |
| `line_ref` | `lineRef` |
| `quay_id` | `stopPointRef` |
| `aimed_arrival`, `actual_arrival` | `aimedArrivalTime`, `arrivalTime` |
| `aimed_departure`, `actual_departure` | `aimedDepartureTime`, `departureTime` |
| `cancelled` | `journeyCancellation`, `stopCancellation` |
| `estimated` (new, nullable; `db/migrations/0002_add_estimated.sql`) | `estimated` |

**Estimated rows.** Rows with `estimated=true` hold Entur's last prediction, not a measured time. Verified on 2026-12-15: there were 876 such calls, and none had a measured actual time in the collector's data.

**Validation.** The collector's data was compared with Entur's daily file on 2026-12-15:

| Measure | Result |
|---|---|
| Finished, non-cancelled calls with an actual time in the file | 107,948 |
| Of those, found in `stop_calls` | 107,072 |
| Of those, with an actual time in `stop_calls` | 106,964 |
| Calls in the file with `estimated=true` | 876 |
| Measured calls in the file (107,948 − 876) | 107,072 |
| Collector completeness, measured calls only (106,964 / 107,072) | 99.90% |
| Mean absolute difference in actual departure time | 0.0 s |

The 99.90% is a historical validation of the collector, not a QA1 result. The two sources agree, so the files can replace the collector without changing what the history means.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: Keep the live collector as primary | Already running and validated; same-day data | Needs the PC on 24/7; outages leave permanent gaps; history starts only when the collector did |
| B: Run the collector and the daily import permanently | Same-day data; the import fills the collector's gaps | Two pipelines to maintain; still needs the PC on 24/7; no requirement needs same-day data |
| C: Entur's daily files as primary, collector retired | Backfills existing history; a missed day can be imported later; one simple batch job | No same-day data; depends on Entur continuing to publish the files |

## Decision

Option C, because it meets FR1 without 24/7 operation and adds history from before the collector started:

1. **Backfill:** a one-off import of the last 12 months of AKT history (daily and monthly files) into `stop_calls`. *Changed 2026-12-24 from all available history:* older data does not match the current timetables, and all years would take about 67 GB.
2. **Daily import:** yesterday's file is imported into `stop_calls` every day.
3. **Estimated rows:** rows with `estimated=true` are imported with `estimated = true`, but excluded from training and evaluation. They count as not measured in QA1a and are not checked by QA1b.
4. **Collector:** retired from production once the daily import runs reliably. Until then it keeps running as described in ADR-0002 and ADR-0003. The code stays in the repo as a validated reference implementation.

The rest of ADR-0002 (PostgreSQL on the developer's PC) and ADR-0004, extended with the estimated flag column, still apply.

### Upsert rule

The loader extends the ADR-0004 upsert. An actual time is measured when it is present and `estimated` is false or NULL (collector rows have NULL).

| # | Rule | Planned test |
|---|---|---|
| 1 | A measured value is never overwritten by an estimated one | Store a measured row (once with `estimated` false, once NULL), upsert an estimated row with other times: actual times and flag are unchanged |
| 2 | An estimated value is overwritten by a measured one | Store an estimated row, upsert a measured row: actual times are the measured ones and `estimated` is false |
| 3 | Nulls never overwrite anything (existing `COALESCE` behaviour), except in rule 4 | Store a complete row, upsert the same key with nulls: all stored values are kept |
| 4 | A measured row replaces an estimated row's actual times as a unit, including nulls. Between two measured rows, rule 3 applies: nulls never overwrite | Store an estimated row with both actual times, upsert a measured row with only an arrival time: the arrival is the measured one, the departure is NULL and `estimated` is false |

Rule 4 is needed because `estimated` covers the whole row: keeping one estimated time in a row marked as measured would let an estimate into training. A row without any actual time is not measured, so it never clears a stored estimate or changes its flag.

### The files are not a perfect superset

*Added 2026-12-24.* 185 calls (14 journeys) existed only in the collector's data, not in Entur's files. `stop_calls` must therefore never be rebuilt from the files alone (see Backup under Consequences).

### Duplicate keys within a file

*Added 2026-12-18.* The upsert rule covers conflicts between a file and the database. A file can also contain the same key more than once. Of 106 files (36,790,646 rows), this happens for one key: `monthly/2026-01/AKT/000000000004.csv.gz`, 2026-01-30, `AKT:ServiceJourney:47137_71_2_175800_176400_3932612`, sequence 2. One of its two rows is an estimate with an aimed time from the previous day.

One whole row per key is kept, chosen before the upsert:

| # | Rule | Test |
|---|---|---|
| 1 | A measured row beats one that is not measured (measured as defined above, so `estimated=false` without an actual time is not enough) | A measured row and later rows with an estimate and without times: the measured one is stored |
| 2 | Then the latest `recordedAtTime` wins | An earlier estimate and a later row without times: the later row is stored, with no times from the estimate |
| 3 | Rows that still tie and are identical in all imported columns collapse into one | The same row twice: stored once |
| 4 | Rows that still tie but differ fail the whole file | Two measured rows with the same `recordedAtTime` and different times: error, nothing is stored |

Fields are not merged, because that could combine the aimed time of one row with the actual time of another. An estimate is not ranked above a row without times, so a later row without times can replace a valid estimate within a file. This is acceptable because estimates are excluded from training. `recordedAtTime` is only used for this choice and is not stored. The number of dropped rows is logged per file, since QA1b only checks the rows that are kept.

### How the daily import runs

*Changed 2026-12-25:* the import now runs as the first step of `python -m pipeline.daily` ([ADR-0010](0010-api-and-serving.md)). The reasons below still apply.

*Added 2026-12-24.* The Windows Task Scheduler task "Transit Daily Import" runs `python -m importer.backfill --datasource AKT --days 30` every day at 09:00. It uses S4U logon, like the collector task in ADR-0002, and `StartWhenAvailable`, so a run missed while the PC was off starts when it is back on. Output is appended to `data/logs/daily_import.log`. The registration commands are in the [development guide](../development.md#operations).

- **Why 09:00:** Entur publishes yesterday's file at about 07:00 local time (06:00 UTC, so 08:00 in summer).
- **Why 30 days, not 7:** Entur republishes older files. The files for 1–24 November 2026 were rewritten on 26 November. Files are compared with the MD5 in Entur's listing, so only new and rewritten files are downloaded, also when the size is unchanged. All files in the window are imported again, which is safe because the import is idempotent.
- **Retries:** the task's restart-on-failure setting does not react to exit code 1, so it is not used. The rolling window is the retry: a day that fails is imported by the next successful run within 30 days.

## Consequences

- **Easier:** the PC only needs to be on once per day. Imports build on the `COALESCE` upsert from ADR-0004, so they can be repeated safely and nulls never overwrite existing data. Our own database keeps history beyond Entur's 62-day daily window.
- **Harder:** `stop_calls` gets a new `estimated` column, and training, evaluation and QA1 queries must take it into account (measured = has an actual time and `estimated IS NOT TRUE`). The upsert is more complex than plain `COALESCE`. History depth depends on Entur's retention. Same-day or live predictions would need the collector again (v2).
- **Backup:** the 2026-12-23 `pg_dump` (~500 MB) is kept off-machine (USB); it holds the 185 collector-only calls, the only data not recoverable from Entur's files. Everything else is rebuilt with `importer.backfill`. A scheduled backup is to be set up on the main data machine.
- **Revisit if:** Entur stops publishing the files or changes their format or retention, or a requirement for same-day predictions is added.
