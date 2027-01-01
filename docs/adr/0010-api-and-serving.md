# ADR-0010: Serve daily batch predictions through FastAPI

- **Status:** Accepted
- **Date:** 2026-12-25
- **Related requirements:** FR5, FR6, QA2, QA4, QA5

## Context

FR5 and FR6 need predictions for departures up to 7 days ahead, and QA4 requires a p95 below 500 ms per API request. The model is a LightGBM model trained in Python ([ADR-0009](0009-delay-model.md)). Its history features come from about 2.4M rows, the last 28 days in `stop_calls`, which takes far longer than 500 ms to compute. New history arrives once a day ([ADR-0006](0006-entur-daily-files.md)), and so does the planned timetable ([ADR-0007](0007-planned-timetable-gtfs.md)).

## Options considered

**API**

| Option | Pros | Cons |
|---|---|---|
| A: FastAPI | In the fixed stack; same language as the model | None that matter here |
| B: ASP.NET | Familiar to many employers; strong typing | The model is Python, so serving it from .NET adds work for no gain |

**Serving**

| Option | Pros | Cons |
|---|---|---|
| A: Daily batch into a table | A request is one database read; the API needs no model; the feature code is shared with training | Predictions are up to a day old; every planned departure is predicted, also those nobody asks for |
| B: Compute features and predict per request | Always uses the newest data | Slower and more complex, and the input only changes once a day, so a 7-day horizon gains nothing |

## Decision

FastAPI (A) with daily batch predictions (A).

1. `python -m model.predict --days 7` predicts the planned departures from today to today + 7, both included, with model v2. `python -m pipeline.daily` runs once a day: the history import, the timetable import, the prediction and a cleanup. *Changed 2026-12-27:* a failed step is logged and the next ones still run, and the exit code is 1 if any step failed. Before, the first failure stopped the job, so one rejected history file could block predictions for the 30 days it stays in the import window.
2. **History** is computed as of today: the 28 days ending yesterday. The SQL is the same as in training. It runs on temporary tables, so the stored training history (`hist_trip`, `hist_line`) does not change.
3. **Storage:** predictions are written to a new table, `predictions` (`db/migrations/0005_predictions.sql` and `0006_predictions_history_level.sql`), with one row per service date, trip and stop. `history_level` shows what each prediction is based on: 1 = own trip history from at least 3 different days, 2 = less than that, or line history only, 3 = none.
4. **Replace, not update:** the rows for the predicted dates are deleted and written again in one transaction. Trips removed from the timetable disappear, readers never see a half-written day, and a failed run leaves the old predictions in place. The cleanup deletes rows older than 30 days from `planned_calls`, `predictions` and `last_stop_predictions`, which otherwise grow by about 50 MB a day. `stop_calls` is never cleaned up.
5. **Last stops are skipped:** nothing departs from the last stop of a trip, and Entur has no actual departure there, so the model was not trained on such calls.
6. The API only reads from the database, over connections that PostgreSQL sets to read-only. It does not load the model.
7. **Names and signs** come from the same GTFS file as the timetable ([ADR-0007](0007-planned-timetable-gtfs.md)): a `stops` table, and `trip_headsign`, `stop_headsign` and `line_number` in `planned_calls` (`db/migrations/0007_stops_and_headsigns.sql`). The public line number differs from the line ID for 63 of 209 lines (`AKT:Line:1001` is M1), and 38% of the stop times have a sign text that differs from the trip's.

### Endpoints

All are `GET` and return JSON. The full schema is in the generated OpenAPI docs at `/docs`.

| Endpoint | Returns | Errors |
|---|---|---|
| `/health` | Last imported service date, time and model version of the newest predictions, date range of the planned timetable, last date with predictions, and `status`: `ok`, or `stale` if the import or the newest prediction is more than 2 days old, or there are no predictions | |
| `/stops?q=` | Up to 20 stops whose name contains the text, ignoring case, with quay ID, name, number of departures today and `towards`: the up to 3 most common headsigns today, which tells stops with the same name apart. Most departures first | 422 without a text |
| `/departures?quay_id=&date=` | Departures by planned time: line, headsign, planned and predicted departure, predicted delay in seconds, and what the prediction is based on: "this trip's history", "similar trips" or "no history" | 404 for an unknown quay, 422 for a date outside today to today + 7 |

*Changed 2027-01-01:* on all endpoints, `q` and stop IDs over 100 characters or with a NUL character give 422 (the longest real stop ID has 19 characters), and a query over 5 seconds or an unreachable database gives 503.

### QA4 result

Measured 2027-01-01 with `python -m api.benchmark`. QA4 (p95 < 500 ms) is met for all three endpoints:

| Endpoint | p50 | p95 | Searches |
|---|---|---|---|
| `/arrivals` | 19 ms | 24 ms | The 20 busiest stops |
| `/trips` | 47 ms | 60 ms | From each of those to the busiest stop it has a direct bus to |
| `/connections` | 274 ms | 378 ms | From each of those to the busiest stop it has no direct bus to |

Each endpoint got 1,000 sequential requests: 20 searches, 50 times each, for the 24 hours from 00:00 on 8 January. Parallel requests were not tested. If there is no direct bus, the page calls `/trips` first and then `/connections`, so passengers wait for both.

**Machine:** a desktop PC with an AMD Ryzen 7 7800X3D (8 cores), 30 GiB of usable memory and an NVMe SSD, on Ubuntu 26.04. PostgreSQL 19 ran in Docker with 30 days of history. The API and the test ran on the same PC.

The first measurement, on 2026-12-25, gave p95 266 ms and p50 157 ms. It is not comparable: it used `/departures`, before the index on `predictions (quay_id, service_date)` was added.

## Consequences

- **Easier:** QA4 depends on one database read. The API and the model can be changed and deployed separately.
- **Harder:**
  - If the last day in `stop_calls` is not yesterday, the job logs a warning and uses the history it has.
  - The feature SQL must work for both `stop_calls` and `planned_calls`. A test checks that both give the same features.
  - FR6 needs an arrival time at the destination, which can be the last stop of a trip. Solved in [ADR-0013](0013-trip-planner-and-arrivals.md).
  - If an import fails, predictions are made from older history or an older timetable. Only the log and the exit code show it, until `/health` turns `stale`.
- **If latency grows:** add connection pooling. The index on `predictions (quay_id, service_date)` was added with [ADR-0013](0013-trip-planner-and-arrivals.md), after the first QA4 measurement.
- **Revisit if:** predictions are needed within Entur's real-time window, or history is imported more often than once a day.
