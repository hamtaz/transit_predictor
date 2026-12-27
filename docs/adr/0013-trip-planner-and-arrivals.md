# ADR-0013: Trip planner and arrivals per stop

- **Status:** Accepted
- **Note:** Superseded in part by [ADR-0016](0016-trips-with-a-change.md): trips with one change.
- **Date:** 2026-12-26
- **Related requirements:** FR5, FR6, QA4

## Context

FR6 asks for trips between two stops with predicted departure and arrival times, and passengers also want every bus at one stop after a given time. Three things are missing for that:

- **Arrivals:** model v2 predicts departure delay, and the last stop of a trip has no departure ([ADR-0010](0010-api-and-serving.md)).
- **Whole stops:** the API only knows single platforms. In the AKT app, "Lund torv" can be picked as a whole or per platform (A, B, C).
- **Boarding rules:** at about 7.5% of the stops along the routes, passengers can only get on or only get off.

## Options considered

**Arrival delay.** Measured on 14-16 December 2026 (stops along the way) and 14-20 December 2026 (last stops):

| Option | Mean difference from the real arrival delay | Cost |
|---|---|---|
| Stops along the way: use the departure delay | 11.5 s | None |
| Last stop, A: use the delay at the stop before | 107.3 s | None |
| Last stop, B: A plus the usual change on the final stretch | 18.5 s | One query in the daily job |
| Last stop, C: a second model for arrivals | Not measured | Training, one more model file and release |

These compare real delays with each other. The error of the predicted delay comes on top.

**Which platform to use:** the trip's real stops decide. The alternative, working out the side of the road from the direction, needs data the timetable does not have.

## Decision

1. **Arrivals:** at stops along the way, the predicted departure delay is also the arrival delay. At the last stop, option B: the predicted delay at the stop before, plus the median change for the same line and last stop over the 28 days before today (0 without history). `model.predict` writes it to a new table, `last_stop_predictions`, in the same transaction as `predictions`.
2. **Whole stops:** a stop is chosen as a whole (`place_id`) or as one platform (`quay_id`). For a whole stop, the planner finds each bus at the platform it really uses, so a platform on the wrong side of the road never appears. If a bus uses several platforms of one stop, passengers get on at the last and off at the first.
3. **Direct buses only**, in the 24 hours after the chosen time, by planned time. Stops where passengers can't get on or off are left out.
4. **New endpoints.** The existing ones are unchanged.

| Endpoint | Returns | Errors |
|---|---|---|
| `/places?q=` | Up to 10 whole stops with their platforms: letter and coordinates | 422 without a text |
| `/nearby?lat=&lon=` | The 5 nearest whole stops within 5 km, as in `/places`, with the distance in metres. Added 2026-12-27 for "Use your location" | 422 for invalid coordinates |
| `/trips?from=&to=&time=` | Direct buses with planned time and predicted delay for both departure and arrival, and the platforms | 404 for an unknown stop, 422 for the same stop twice or a time outside today to today + 7 |
| `/arrivals?stop=&time=` | Per platform: every bus with planned time and predicted delay, and whether it starts, ends or passes there | 404 for an unknown stop, 422 for a time outside today to today + 7 |

5. **Database** (`db/migrations/0008_trip_planner.sql`): `platform_code` in `stops`, `boarding` and `alighting` in `planned_calls`, `last_stop_predictions`, and indexes on quay and date for `predictions` and `planned_calls`.
6. **Page:** the page from [ADR-0012](0012-frontend.md) offers the trip planner and the single stop search. It shows 7 results and loads 5 more at a time. All results come in one response, so loading more needs no new request. Only stops with lettered platforms can be picked per platform; other stops appear once, with the buses in both directions in one list.

## Consequences

- **Easier:** FR6 is covered without a new model.
- **Harder:**
  - Searches late on the last day show less than 24 hours, because predictions end at today + 7.
  - Stops with the same name in different places have to be told apart: see [ADR-0015](0015-stop-municipality.md).
- **Revisit if:** passengers need changes between buses, or the arrival error at last stops turns out too large.
