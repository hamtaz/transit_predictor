# Problem and Requirements



## 1. Problem statement

Bus passengers in Agder can only see reliable delay estimates shortly before departure. Entur's real-time expected times are only available roughly one hour ahead of a scheduled call (observed in the Journey Planner GraphQL Explorer, see notes/entur-data-exploration.md); beyond that, only the planned timetable is shown. The planned time is hypothesised to deviate systematically from actual times for certain lines, stops and times of day. Buses may also depart earlier than scheduled, which can cause passengers to miss them. Passengers therefore lack a way to plan trips days in advance based on how buses actually tend to run.

## 2. Prediction target

- **What is predicted:** The delay in seconds (actual − scheduled) of a given trip at a given stop. Negative values indicate early arrival/departure. Departure delay at a boarding stop and arrival delay at a destination stop are both instances of this single target.
- **Prediction horizon:** From the moment Entur's real-time estimates are unavailable (~1 hour before the call) up to 7 days ahead.
- **Scope:** All AKT bus lines in Agder.
- **Baselines to beat:**
  - **B0 – Schedule:** predicted delay = 0 (the planned time).
  - **B1 – Historical average:** median delay of the same trip at the same stop over the last 28 days of training, for the same day type, with fallbacks (see [section 9](#9-data-used-for-training-and-evaluation)).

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
| QA3 | Prediction accuracy | MAE on held-out test data at least 10% lower than B1, i.e. ≤ 104.5 s (B1 = 116.1 s, set 2026-12-22) | The model must add value over a simple historical average; test data is unseen, so this also guards against overfitting |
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
- ~~Where does Entur publish the planned timetable for the next 7 days?~~ Resolved: [ADR-0007](adr/0007-planned-timetable-gtfs.md)
- ~~What are Entur's rate limits and client identification requirements?~~ Resolved: [ADR-0003](adr/0003-data-source.md)
- Are untracked journeys concentrated on certain lines? If so, the training data is biased against those lines (QA1a)
- ~~Outlier check before training: Entur data can contain aimed times from the wrong day (seen in monthly/2026-01 shard 4, ~5 h false delay). Measure how many |delay| > 2 h exist and decide a filter rule in the baseline phase.~~ Resolved: [section 9](#9-data-used-for-training-and-evaluation)
- Web/API stack: ASP.NET, Python, or both? (→ ADR)

## 9. Data used for training and evaluation

Delay is `actual_departure − aimed_departure` in seconds. The baselines are implemented in `src/evaluation/baselines.py`, with results in [results/baselines.md](results/baselines.md).

**Row filters**

| Rule | Why |
|---|---|
| `estimated` is not true | The time is Entur's guess, not a measurement (876 such calls on 2026-12-15) |
| Not cancelled | The bus did not run |
| Aimed and actual departure are present | Delay cannot be computed without both |
| \|delay\| ≤ 2 h | Larger values come from aimed times on the wrong day (7 of 31.2M rows, measured 2026-12-21) |

Delays of 30 min to 2 h (31,405 rows) and departures more than 5 min early (28,308 rows) are kept as real events. Early departures matter to passengers, because they can miss the bus.

**Delay distribution** (31.2M measured departures, 2026-12-21)

| p01 | p10 | Median | p90 | p99 | Mean |
|---|---|---|---|---|---|
| −68 s | 16 s | 130 s | 423 s | 1,007 s | 187 s |

The distribution is right-skewed, so MAE is the metric: a few very late buses would dominate a squared error.

**Time-based split**

| Set | Service dates |
|---|---|
| Training | 2025-12-01 to 2026-11-22 |
| B1 history (last 28 days of training) | 2026-10-26 to 2026-11-22 |
| Test | 2026-11-23 to 2026-12-20 |

A random split would leak: calls from the same day share conditions such as snow, so a day's conditions would sit in both sets. The time-based split also matches real use, where the model only knows the past.

**B1 definition**

B1 is the median delay in the B1 history, from the first level that has data:

| Level | Same | Share of test calls |
|---|---|---|
| 1 | Trip, quay and day type | 96.3% |
| 2 | Line, quay, hour of scheduled departure (Europe/Oslo) and day type | 3.4% |
| 3 | Nothing: the prediction is 0 | 0.3% |

- **Day type:** Monday–Friday, Saturday or Sunday, from the service date.
- **Direction:** `stop_calls` does not store it, so the quay stands in for it at level 2.
- **Trip IDs:** 96.5% of the trip IDs from 15–21 December 2026 are also in the planned timetable (6,954 of 7,209, see [notes](notes/fr2-timetable.md)), so level 1 can be looked up for most planned departures.
- **Why the median:** it minimises absolute error, and the delays are right-skewed, which pulls the mean up. B1-mean, with the same levels, is reported alongside for comparison.

**Holidays** count as their weekday for now. The planned timetable has reduced service on 25–30 December 2026: Friday 25 December has 30,425 calls and 28–30 December about 89,500 per day, against about 115,000 on an ordinary weekday in mid-December. A holiday feature is therefore planned for the model.

## 10. Changes

- **2026-12-16, FR1:** changed from continuous real-time collection to a daily import of completed calls. The original wording assumed that Entur provides no history, but Entur publishes daily files with the same data. Predictions start ~1 hour ahead, so no requirement needs live data. The 24/7 constraint was relaxed to one import per day for the same reason. See [ADR-0006](adr/0006-entur-daily-files.md).
- **2026-12-16, QA1:** split into QA1a (source coverage within tracked journeys) and QA1b (import integrity), because with Entur's files as the source, gaps at Entur and failed imports are separate problems. Older ADRs that refer to QA1 mean the original target: ≥ 95% of scheduled calls have a recorded actual time. The live collector's 99.90% (106,964/107,072 measured calls, 2026-12-15) is kept as a historical validation result in [ADR-0006](adr/0006-entur-daily-files.md).
- **2026-12-22, B1:** changed from the mean to the median, because the median minimises absolute error and the delays are right-skewed. B1-mean is still reported (117.1 s against 116.1 s).
- **2026-12-22, QA3:** target set to 10% below B1, i.e. MAE ≤ 104.5 s.
