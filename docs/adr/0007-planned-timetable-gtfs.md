# ADR-0007: Use AKT GTFS as the planned timetable source

- **Status:** Proposed
- **Date:** 2026-12-24
- **Related requirements:** FR2, QA1a

## Context

FR2 requires the planned AKT timetable for at least the next 7 days. Entur's daily files (ADR-0006) only contain calls Entur received real-time data for, so they cannot supply it. QA1a is also provisional until the planned timetable is available as its denominator.

Entur publishes a daily AKT GTFS export that covers several months ahead. 96.5% of last week's trip IDs in `stop_calls` are in it (6,954 of 7,209), and it joins on `trip_id`, `stop_id` and `stop_sequence`; see [the FR2 notes](../notes/fr2-timetable.md).

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: GTFS | Has everything FR2 needs | Less complete than NeTEx; times need careful conversion |
| B: NeTEx | More complete | XML-heavy; the extra content is not needed for FR2 |

## Decision

Option A: AKT's GTFS data is the source for FR2, downloaded once a day. NeTEx is more complete, but GTFS already has everything FR2 needs without the XML parsing.

## Consequences

- **Easier:** no XML parsing for the timetable.
- **Harder:**
  - A new `planned_calls` table is needed, with one row per date × trip × stop. It is built by expanding `calendar_dates` × `stop_times` for the next 7 days.
  - GTFS times are local and can go past 24:00 (e.g. `25:10:00` for a trip after midnight), so they must be converted carefully, including on days when the clocks change.
  - There is another daily download to run.
- **Revisit if:** FR2 or a later requirement needs data that GTFS does not have.
