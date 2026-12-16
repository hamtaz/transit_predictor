# ADR-0003: Collect real-time data from the SIRI-ET feed every 2 minutes

- **Status:** Accepted
- **Note:** Superseded in part by [ADR-0006](0006-entur-daily-files.md): the 2-minute polling, and the assumption that Entur provides no historical real-time data.
- **Date:** 2026-12-13
- **Related requirements:** FR1, QA1

## Context

Training data requires the actual arrival and departure times of every AKT trip at every stop. Entur provides no historical real-time data, so it must be captured live (see `docs/notes/entur-data-exploration.md`). Findings:
- Stop queries return upcoming calls only; actual times are never present.
- Trip queries return actual times while a trip runs, but require one request per trip.
- The SIRI-ET feed returns all AKT journeys (~500) in one request, with actual times in `RecordedCall`s.
- A finished trip stays in the SIRI-ET feed for 10–19 minutes after its last stop (retention window).
- The REST endpoint is limited to 4 requests per minute.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| Journey Planner stop queries | Simple GraphQL | No actual times |
| Journey Planner trip queries | Actual times per trip | Thousands of requests per day; requires a separate list of running trips |
| SIRI-ET REST feed (`datasetId=AKT`) | All trips in one request; actual times included | XML parsing; same-day data only; short retention window |

**Poll interval**

| Interval | Polls within a 10-min window | Tolerance |
|---|---|---|
| 5 min | ~2 | Two consecutive failures lose data |
| 2 min | ~5 | Five consecutive failures needed to lose data |
| 1 min | ~10 | Little extra safety for double the requests |

## Decision

Poll `GET https://api.entur.io/realtime/v1/rest/et?datasetId=AKT` every 2 minutes, identifying with the `ET-Client-Name` header. The interval is roughly one fifth of the worst-case retention window, which tolerates several failed polls while staying well below the rate limit. CPU load was considered: one poll takes about a second of work, under 1% of the time.

## Consequences

- **Easier:** one request captures the whole operator; a simple, single-source collector.
- **Harder:** requires SIRI XML parsing; each trip must be captured within ~10 minutes of finishing.
- **Revisit if:** weekday or rush-hour measurements show a shorter retention window; data volume per poll becomes a problem (use `requestorId` to fetch only changes).
