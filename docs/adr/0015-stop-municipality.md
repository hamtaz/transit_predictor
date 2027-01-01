# ADR-0015: Municipality of each stop from Entur's stop register

- **Status:** Accepted
- **Date:** 2026-12-26
- **Related requirements:** FR5, FR6

## Context

161 stop names are used by more than one stop, for example Universitetet in Kristiansand and in Grimstad. The page told them apart by the direction of their buses, which does not say where they are. The GTFS timetable ([ADR-0007](0007-planned-timetable-gtfs.md)) has no place name for a stop.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: Entur's stop register, file for Agder | Same stop IDs as the timetable; one 2.8 MB file, updated daily; no key | A second daily download; stops outside Agder are missing (16 of 3,696) |
| B: Entur's stop register, all of Norway | Covers every stop | 38 MB a day for 16 more stops |
| C: Kartverket's lookup from coordinates | Covers every stop | One request per stop, about 3,700 |

## Decision

Option A.

1. `importer.timetable` downloads the file once a day and stores the municipality in a new column, `stops.municipality` (`db/migrations/0009_stop_municipality.sql`).
2. If the download fails, the timetable is still imported, and stops keep the municipality they had.
3. `/places` returns a `label`: the name alone if it is unique, otherwise with the municipality, as in "Universitetet (Kristiansand)". Directions are never part of a stop's name on the page.

## Consequences

- **Easier:** passengers can pick the right stop by where it is.
- **Harder:** one more file from Entur to depend on. 14 names are used more than once in the same municipality, so those stops share a label. Only the map and the results tell them apart.
- **Revisit if:** stops outside Agder start to share names with others.
