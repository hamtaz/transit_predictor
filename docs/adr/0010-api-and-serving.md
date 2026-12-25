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

1. `python -m model.predict --days 7` predicts the planned departures from today to today + 7, both included, with model v2. `python -m pipeline.daily` runs once a day: the history import, the timetable import and then the prediction, stopping at the first failure.
2. **History** is computed as of today: the 28 days ending yesterday. The SQL is the same as in training. It runs on temporary tables, so the stored training history (`hist_trip`, `hist_line`) does not change.
3. **Storage:** predictions are written to a new table, `predictions` (`db/migrations/0005_predictions.sql` and `0006_predictions_history_level.sql`), with one row per service date, trip and stop. `history_level` shows what each prediction is based on: 1 = own trip history, 2 = line history only, 3 = none.
4. **Replace, not update:** the rows for the predicted dates are deleted and written again in one transaction. Trips removed from the timetable disappear, readers never see a half-written day, and a failed run leaves the old predictions in place.
5. **Last stops are skipped:** nothing departs from the last stop of a trip, and Entur has no actual departure there, so the model was not trained on such calls.
6. The API only reads from the database. It does not load the model.

## Consequences

- **Easier:** QA4 depends on one indexed read. The API and the model can be changed and deployed separately.
- **Harder:**
  - If the last day in `stop_calls` is not yesterday, the job logs a warning and uses the history it has.
  - The feature SQL must work for both `stop_calls` and `planned_calls`. A test checks that both give the same features.
  - FR6 needs an arrival time at the destination, which can be the last stop of a trip. That needs its own solution.
  - If one history file fails to import, the pipeline stops and there are no new predictions that day.
- **Revisit if:** predictions are needed within Entur's real-time window, or history is imported more often than once a day.
