# ADR-0016: Trips with one change of bus

- **Status:** Accepted
- **Date:** 2026-12-27
- **Related requirements:** FR6, QA4
- **Supersedes in part:** [ADR-0013](0013-trip-planner-and-arrivals.md) (direct buses only)

## Context

The trip planner only found direct buses, so many pairs of stops had no answer, for example Universitetet in Grimstad to Idda in Kristiansand.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: One change, computed from `planned_calls` and the predictions | No new data or service; uses our predicted times to decide if a bus can be caught | No trips with two or more changes |
| B: Entur's Journey Planner | Any number of changes | Does not use our predictions; depends on an outside service for each search |
| C: A routing engine such as OpenTripPlanner | Complete | A large service to run for one feature |

## Decision

Option A, in `src/api/connections.py`:

1. Direct buses come first. Trips with a change are only searched for if there are none.
2. **Shared stop:** if the first bus serves a stop that the second bus leaves from, passengers change there. For each first bus, the second bus that arrives first is chosen, at the first shared stop where it can be caught.
3. **No change at a shared stop works:** because the buses share none, or no second bus can be caught there. Passengers then take the shortest walk that reaches a bus they can catch, between stops at most 1 km apart in a straight line. This is not always the closest stop. Walks are estimated as 1.3 times the straight line, at 1.3 m/s.
4. A bus can be caught if the *predicted* times leave at least 3 minutes, plus the walk. The second bus must leave within 2 hours after that, so the time between the buses can be up to 2 hours and 3 minutes, plus the walk. The limit is applied before the bus that arrives first is chosen.
5. Trips that leave earlier but arrive no sooner than another one are left out.
6. New endpoint `/connections?from=&to=&time=`, with the same parameters and errors as `/trips`. It returns both rides with their predicted delays, and the walk in metres.

## Consequences

- **Easier:** more pairs of stops get an answer, without new data.
- **Harder:**
  - A change of 3 minutes can still be missed: the model is off by 112 s on average.
  - Walks ignore rivers, motorways and other obstacles.
  - It is the slowest endpoint: p95 378 ms for searches from the busiest stops, measured 2027-01-01, which is below the QA4 target of 500 ms. Before that, some searches took over 1 s, mostly those that need a walk. See [ADR-0010](0010-api-and-serving.md#qa4-result).
- **Revisit if:** passengers need more than one change, or the slow searches become a problem.
