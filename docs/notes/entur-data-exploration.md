# Entur data exploration

## 2026-12-12 – Journey Planner GraphQL, stop queries

**Goal:** see what real-time data a stop query returns.

```graphql
{
  stopPlace(id: "NSR:StopPlace:23776") {
    name
    estimatedCalls(arrivalDeparture: both, numberOfDepartures: 100) {
      actualArrivalTime
      actualDepartureTime
      date
      aimedArrivalTime
      aimedDepartureTime
      realtime
      serviceJourney { id line { publicCode } }
    }
  }
}
```

**Observations**
- Queried Lund Torv at 13:17. Expected times differed from aimed times only up to ~1 h 7 min ahead; beyond that, expected = aimed. Real-time estimates are only available roughly one hour before a call (single observation).
- `actualArrivalTime` / `actualDepartureTime` are always `null`: the query returns upcoming calls only, and a call drops off the list once the bus has passed.
- **Conclusion:** stop queries cannot be used to collect actual times.

## 2026-12-13 – Journey Planner GraphQL, trip queries

```graphql
{
  serviceJourney(id: "<id from stop query>") {
    estimatedCalls(date: "2026-12-13") {
      quay { id name }
      aimedDepartureTime
      actualDepartureTime
    }
  }
}
```

**Observations**
- While the trip was running, passed stops had actual times (e.g. Sørlandssenteret øst: aimed 10:51:00, actual 10:54:57).
- Re-queried ~2 h later: all actual times were `null` again.
- **Conclusion:** actuals exist only while (or shortly after) a trip runs. Collecting all AKT trips this way would need one request per trip, thousands per day.

## 2026-12-13 – SIRI-ET real-time feed

**Request:** `GET https://api.entur.io/realtime/v1/rest/et?datasetId=AKT`

**Observations**
- One request returns all AKT journeys (~500); `MoreData=false`, so no paging is needed.
- `RecordedCall` (passed stops) contains `ActualArrivalTime` / `ActualDepartureTime`. `EstimatedCall` (upcoming stops) contains aimed and expected times only.
- Feed covers the current operating day only.

**Fields mapped to the planned row**

| SIRI-ET element | Meaning |
|---|---|
| `DataFrameRef` | Service (operating) date |
| `DatedVehicleJourneyRef` | Trip ID |
| `LineRef` | Line, e.g. `AKT:Line:1010` |
| `StopPointRef` | Quay ID, e.g. `NSR:Quay:41562` |
| `Order` | Stop sequence within the trip |
| `AimedArrivalTime` / `AimedDepartureTime` | Scheduled times |
| `ActualArrivalTime` / `ActualDepartureTime` | Actual times (RecordedCall only) |

**API rules**
- REST GET is limited to 4 requests per minute.
- `requestorId` makes subsequent requests return only changes since the last request (possible later optimisation).
- Consumers must identify themselves with the `ET-Client-Name` header.

## 2026-12-13 – Retention window test

**Goal:** how long a finished trip stays in the SIRI-ET feed.

**Method:** saved three snapshots ~17 min apart and compared finished trips with a throwaway script (`retention.py`, outside the repo).

| File | ResponseTimestamp | MoreData | Journeys |
|---|---|---|---|
| et_akt.xml | 2026-12-13T14:22:37+01:00 | false | 523 |
| et_akt1440.xml | 2026-12-13T14:40:10+01:00 | false | 512 |
| et_akt1457.xml | 2026-12-13T14:57:01+01:00 | false | 504 |

**Result (21 finished trips)**
- Longest a finished trip was still present: 10.0 min after its last stop.
- Shortest time after which a trip was already gone: 19.0 min.
- **Retention window: 10–19 min.** Use 10 min as the worst case.

**Caveat:** small sample from a Sunday afternoon. Repeat on a weekday rush hour.

## Questions this raised

- Where does Entur publish the planned timetable for the next 7 days (needed for FR2)?
- Does the retention window differ on weekdays or during rush hour?
