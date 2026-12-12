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
| FR1 | The system shall continuously collect real-time call data for AKT trips from Entur and store it as delay history. | Must |
| FR2 | The system shall import the planned AKT timetable for at least the next 7 days. | Must |
| FR3 | The system shall train a delay prediction model from the stored history. | Must |
| FR4 | The system shall evaluate each trained model against baselines B0 and B1 and record the results. | Must |
| FR5 | The system shall, for a given stop and date up to 7 days ahead, list scheduled departures with their predicted departure delay. | Must |
| FR6 | The system shall, for a given origin stop, destination stop and date up to 7 days ahead, return trips with predicted departure and arrival times. | Should |
| FR7 | The system shall retrain the model periodically as new history is collected. | Could |



## 5. Quality attributes

| ID | Attribute | Target | Why |
|---|---|---|---|
| QA1 | Data completeness | ≥ 95% of scheduled AKT calls have a recorded actual time | Gaps in history bias the model and baselines |
| QA2 | Model freshness | Model retrained at least weekly on the last N weeks of history | Captures recent conditions (roadworks, weather, timetable changes) while keeping enough data to learn patterns |
| QA3 | Prediction accuracy | MAE on held-out test data at least X% lower than B1 (X set after measuring B1) | The model must add value over a simple historical average; test data is unseen, so this also guards against overfitting |
| QA4 | Prediction latency | p95 < 500 ms per API request | Users expect near-instant results when searching |
| QA5 | Cost | 0 NOK/month | Student project with no budget |

## 6. Constraints

- **Budget:** 0 NOK/month
- **Team:** Solo developer
- **Time available:** ≥ 6 h/week; target portfolio-ready v1 by 31.01.2027
- **Platform:** Must run on free/local infrastructure; the collector must run continuously (24/7)

## 7. Out of scope (for now)

- Predictions within Entur's real-time window (~1 hour before departure); Entur's own estimates cover this
- Probability/range predictions (single value only in v1)
- Operators and regions outside AKT
- Native mobile app
- User accounts and saved trips
- Live vehicle tracking

## 8. Open questions

- Where does the collector run 24/7 at zero cost?
- Where does Entur publish the planned timetable for the next 7 days?
- What are Entur's rate limits and client identification requirements?
- Web/API stack: ASP.NET, Python, or both? (→ ADR)
