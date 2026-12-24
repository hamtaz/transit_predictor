# FR2: planned timetable

Supports [ADR-0007](../adr/0007-planned-timetable-gtfs.md).

## Findings

| Question | Answer |
|---|---|
| Source | Entur's daily AKT GTFS export |
| Date range | 2026-12-22 to 2027-05-21, updated daily, so the next 7 days are always covered |
| Join keys | `trip_id` = `service_journey_id`, `stop_id` = `quay_id`, `stop_sequence` |
| Bonus | `direction_id`, so B1 level 2 can use real direction later |
| Download limit | At most once a day |

## Join check

**Result:** 96.5% of the trip IDs from 15–21 December 2026 in `stop_calls` are in the GTFS file (6,954 of 7,209; 255 are not).

**Service dates checked:** 2026-12-15 to 2026-12-21. <!-- TODO: date the check was run -->

**Query:**

```sql
-- TODO: paste the query
```

**Conclusion:** the planned timetable joins directly onto the history, with the same trip IDs, quays and stop sequence. The 96.5% measures trip IDs only.
