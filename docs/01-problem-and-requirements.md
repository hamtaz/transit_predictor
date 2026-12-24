# Problem and Requirements



## 1. Problem statement

Bus passengers in Agder can only see reliable delay estimates shortly before departure. Entur's real-time expected times are only available roughly one hour ahead of a scheduled call (observed in the Journey Planner GraphQL Explorer, see notes/entur-data-exploration.md); beyond that, only the planned timetable is shown. The planned time is hypothesised to deviate systematically from actual times for certain lines, stops and times of day. Buses may also depart earlier than scheduled, which can cause passengers to miss them. Passengers therefore lack a way to plan trips days in advance based on how buses actually tend to run.

## 2. Prediction target

- **What is predicted:** The delay in seconds (actual − scheduled) of a given trip at a given stop. Negative values indicate early arrival/departure. Departure delay at a boarding stop and arrival delay at a destination stop are both instances of this single target.
- **Prediction horizon:** From the moment Entur's real-time estimates are unavailable (~1 hour before the call) up to 7 days ahead.
- **Scope:** All AKT bus lines in Agder.
- **Baselines to beat:**
  - **B0 – Schedule:** predicted delay = 0 (the planned time).
  - **B1 – Historical average:** mean delay of the same trip at the same stop over the last *n* comparable days (same weekday type).

## 3. Users

Passengers who plan public transport trips in advance, such as students and commuters. The predictions support decisions such as whether to take an earlier bus to arrive on time, or whether a later bus is a safe option. This is especially relevant for lines with infrequent departures, where missing or misjudging a bus has a high cost.
## 4. Functional requirements

| ID | Requirement | Priority |
|---|---|---|
| FR1 | The system shall import completed AKT call data (aimed and actual times) from Entur daily and store it as delay history. | Must |
| FR2 | The system shall import the planned AKT timetable for at least the next 7 days. | Must |
| FR3 | The system shall train a delay prediction model from the stored history. | Must |
| FR4 | The system shall evaluate each trained model against baselines B0 and B1 and record the results. | Must |
| FR5 | The system shall, for a given stop and date up to 7 days ahead, list scheduled departures with their predicted departure delay. | Must |
| FR6 | The system shall, for a given origin stop, destination stop and date up to 7 days ahead, return trips with predicted departure and arrival times. | Should |
| FR7 | The system shall retrain the model periodically as new history is collected. | Could |


## 5. Quality attributes

| ID | Attribute | Target | Why |
|---|---|---|---|
| QA1a | Source coverage within tracked journeys (provisional) | ≥ 95% of non-cancelled calls in tracked journeys have a measured actual time. Result 2026-12-15: 95.57% (107,072/112,040) | Gaps in history bias the model and baselines |
| QA1b | Import integrity | 100% of the measured calls in a day's file exist in `stop_calls` with the same actual time; checked after each import | A failed or partial import would leave gaps that source coverage does not show |
| QA2 | Model freshness | Model retrained at least weekly on the last N weeks of history | Captures recent conditions (roadworks, weather, timetable changes) while keeping enough data to learn patterns |
| QA3 | Prediction accuracy | MAE on held-out test data at least X% lower than B1 (X set after measuring B1) | The model must add value over a simple historical average; test data is unseen, so this also guards against overfitting |
| QA4 | Prediction latency | p95 < 500 ms per API request | Users expect near-instant results when searching |
| QA5 | Cost | 0 NOK/month | Student project with no budget |

**Notes on QA1a**

- A journey is tracked if at least one of its calls has a time in Entur's daily file. Calls with `estimated=true` count as not measured.
- **Reported separately, no target yet:** untracked journeys, i.e. journeys with no time at any stop. 2026-12-15: 322 journeys (3,345 calls).
- **Provisional:** the file only contains calls Entur received real-time data for, so the true denominator is the planned timetable (FR2). QA1a will be recomputed once FR2 is in place.

Non-cancelled calls in the file for 2026-12-15:

| Group | Calls |
|---|---|
| Measured | 107,072 |
| Estimated | 876 |
| No time, in 1,016 partially tracked journeys | 4,092 |
| **Tracked journeys, total** | **112,040** |
| No time, in 322 untracked journeys | 3,345 |
| **All** | **115,385** |

## 6. Constraints

- **Budget:** 0 NOK/month
- **Team:** Solo developer
- **Time available:** ≥ 6 h/week; target portfolio-ready v1 by 31.01.2027
- **Platform:** Must run on free/local infrastructure; data import must run at least once per day

## 7. Out of scope (for now)

- Predictions within Entur's real-time window (~1 hour before departure); Entur's own estimates cover this
- Probability/range predictions (single value only in v1)
- Operators and regions outside AKT
- Native mobile app
- User accounts and saved trips
- Live vehicle tracking

## 8. Open questions

- ~~Where does the collector run 24/7 at zero cost?~~ Resolved: 24/7 operation is no longer needed ([ADR-0006](adr/0006-entur-daily-files.md))
- Where does Entur publish the planned timetable for the next 7 days?
- ~~What are Entur's rate limits and client identification requirements?~~ Resolved: [ADR-0003](adr/0003-data-source.md)
- Are untracked journeys concentrated on certain lines? If so, the training data is biased against those lines (QA1a)
- Outlier check before training: Entur data can contain aimed times from the wrong day (seen in monthly/2026-01 shard 4, ~5 h false delay). Measure how many |delay| > 2 h exist and decide a filter rule in the baseline phase.
- Web/API stack: ASP.NET, Python, or both? (→ ADR)

## 9. Changes

- **2026-12-16, FR1:** changed from continuous real-time collection to a daily import of completed calls. The original wording assumed that Entur provides no history, but Entur publishes daily files with the same data. Predictions start ~1 hour ahead, so no requirement needs live data. The 24/7 constraint was relaxed to one import per day for the same reason. See [ADR-0006](adr/0006-entur-daily-files.md).
- **2026-12-16, QA1:** split into QA1a (source coverage within tracked journeys) and QA1b (import integrity), because with Entur's files as the source, gaps at Entur and failed imports are separate problems. Older ADRs that refer to QA1 mean the original target: ≥ 95% of scheduled calls have a recorded actual time. The live collector's 99.90% (106,964/107,072 measured calls, 2026-12-15) is kept as a historical validation result in [ADR-0006](adr/0006-entur-daily-files.md).
