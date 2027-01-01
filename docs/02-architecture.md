# Architecture

## 1. Overview

A daily job imports bus history and the planned timetable from Entur, predicts the delay of every planned departure for today and the next 7 days, and stores the result in PostgreSQL. A read-only API serves the stored predictions and a web page that uses them. The model is trained separately, by hand, and is given to the daily job as a file.

## 2. System context (C4 Level 1)

```mermaid
flowchart LR
    user[Passenger] --> tdp[Transit Delay Predictor]
    tdp -->|history, timetable, stop register| entur[Entur open data]
    user -->|map images, loaded by the browser| kv[Kartverket]
```

## 3. Containers (C4 Level 2)

```mermaid
flowchart LR
    entur[Entur open data] --> job[Daily job: pipeline.daily]
    files[Model files] --> job
    job --> db[(PostgreSQL)]
    db --> train[Training: python -m model]
    train --> files
    db --> api[API and page: FastAPI]
    api --> browser[Browser]
```

| Container | Runs | In Docker Compose |
|---|---|---|
| PostgreSQL | Always | `db` |
| API and page | Always | `api` |
| Daily job | Once a day | `pipeline`, on demand |
| Training | By hand | Not included |

## 4. Components

| Component | Responsibility | Talks to | Decided in |
|---|---|---|---|
| `importer.backfill` | Downloads Entur's daily and monthly history files and imports them | Entur, `stop_calls` | [ADR-0006](adr/0006-entur-daily-files.md) |
| `importer` | Parses one history file, merges it into the database and checks that every measured time was stored | `stop_calls` | [ADR-0004](adr/0004-storage.md), [ADR-0006](adr/0006-entur-daily-files.md) |
| `importer.timetable` | Imports the planned timetable, the stops and their municipality | Entur, `planned_calls`, `stops` | [ADR-0007](adr/0007-planned-timetable-gtfs.md), [ADR-0015](adr/0015-stop-municipality.md) |
| `evaluation` | Measures the baselines B0 and B1 | `stop_calls` | [ADR-0008](adr/0008-evaluation-baselines.md) |
| `model` | Trains and evaluates the model | `stop_calls`, `hist_trip`, `hist_line`, model files | [ADR-0009](adr/0009-delay-model.md) |
| `model.predict` | Predicts planned departures, and arrivals at last stops | Model files, `stop_calls`, `planned_calls`, `predictions`, `last_stop_predictions` | [ADR-0010](adr/0010-api-and-serving.md), [ADR-0013](adr/0013-trip-planner-and-arrivals.md) |
| `pipeline.daily` | Runs the steps of the daily job | The modules above | [ADR-0010](adr/0010-api-and-serving.md) |
| `pipeline.cleanup` | Deletes old timetable and prediction rows | `planned_calls`, `predictions`, `last_stop_predictions` | [ADR-0010](adr/0010-api-and-serving.md) |
| `api` | Read-only JSON API, and serves the page | PostgreSQL | [ADR-0010](adr/0010-api-and-serving.md), [ADR-0013](adr/0013-trip-planner-and-arrivals.md) |
| `api.connections` | Finds trips with one change of bus | Rows loaded by `api` | [ADR-0016](adr/0016-trips-with-a-change.md) |
| `api/static` | The web page: trip planner, single stop and map | `api`, Kartverket | [ADR-0012](adr/0012-frontend.md), [ADR-0014](adr/0014-map.md) |
| `collector` | Retired live collector, kept for reference | Entur, `stop_calls` | [ADR-0003](adr/0003-data-source.md), [ADR-0006](adr/0006-entur-daily-files.md) |

Docker and CI are described in [ADR-0011](adr/0011-docker-and-ci.md).

## 5. Data flow

1. **History in:** `importer.backfill` lists Entur's files, downloads new or changed ones and merges them into `stop_calls`. Each file is one transaction. Measured times are never overwritten by estimates or empty values.
2. **Timetable in:** `importer.timetable` downloads AKT's GTFS file and Entur's stop register for Agder. It replaces `stops`, and `planned_calls` for today to today + 7, in one transaction.
3. **Prediction:** `model.predict` computes history features from the 28 days ending yesterday, with the same SQL as in training. It runs model v2 on the planned departures and replaces `predictions` and `last_stop_predictions` for those dates in one transaction.
4. **To the user:** the page calls the API, which reads the stored predictions and joins them with the timetable and stop names. No model runs during a request. If there are no direct buses, the page asks for trips with one change.

**Training** is separate: `python -m model` computes weekly history in `hist_trip` and `hist_line`, trains on `stop_calls` and writes the model files. The files are published as a GitHub release and downloaded with `scripts/get_model`, which checks their SHA-256.

### The daily job

`python -m pipeline.daily` runs four steps, each in its own process:

| Step | Command | If it fails |
|---|---|---|
| 1. History | `importer.backfill --datasource AKT --days 30` | The other files are still imported. The next run tries again |
| 2. Timetable | `importer.timetable --days 7` | The old timetable stays. If only the stop register fails, stops keep the municipality they had |
| 3. Predictions | `model.predict --days 7` | The old predictions stay |
| 4. Cleanup | `pipeline.cleanup` | Old rows stay until the next run |

Step 1 covers 30 days because Entur sometimes republishes older files. Step 4 deletes rows with a service date more than 30 days ago, but never from `stop_calls`. A failed step does not stop the next ones; the job then ends with exit code 1. `/health` turns `stale` when the last imported day or the newest prediction is more than 2 days old.

Scheduling is described in [development and operations](development.md#daily-pipeline).

## 6. Data model

The schema is in `db/schema.sql`, and changes to existing databases are numbered files in `db/migrations/`.

| Table | One row per | Written by | Kept |
|---|---|---|---|
| `stop_calls` | Service date, trip and stop: planned and actual times | `importer` | Forever |
| `planned_calls` | Service date, trip and stop: planned times, signs, and if passengers can get on or off | `importer.timetable` | 30 days |
| `stops` | Platform (quay): name, whole stop, coordinates, municipality | `importer.timetable` | Replaced by every import |
| `predictions` | Service date, trip and stop, except last stops: predicted delay and departure | `model.predict` | 30 days |
| `last_stop_predictions` | Service date and trip: predicted arrival delay at the last stop | `model.predict` | 30 days |
| `hist_trip` | Week, trip, quay and day type: median, p10, p90 and count | `model` | Until rebuilt |
| `hist_line` | Week, line, quay, hour and day type: median and count | `model` | Until rebuilt |

- **Keys:** `stop_calls`, `planned_calls`, `predictions` and `last_stop_predictions` share the primary key `(service_date, service_journey_id, stop_sequence)`, so they join directly. `quay_id` is the key of `stops`. There are no foreign keys.
- **Delay is not stored in the history:** it is computed as actual minus planned time.
- **Whole stops:** `stops.parent_station` groups the platforms of one stop.
- **Service date:** a trip that starts before midnight keeps its date after midnight.
- **Only for training:** `hist_trip` and `hist_line` are empty in a database that has only run the daily job, which computes its history in temporary tables.

## 7. Interfaces

All endpoints are `GET` and return JSON. Changing them needs an ADR. Parameters, responses and errors are specified in the ADRs, and the full schema is generated at `/docs`.

| Endpoint | Returns | Specified in |
|---|---|---|
| `/health` | How fresh the data is | [ADR-0010](adr/0010-api-and-serving.md#endpoints) |
| `/stops?q=` | Platforms by name | [ADR-0010](adr/0010-api-and-serving.md#endpoints) |
| `/departures?quay_id=&date=` | Departures from one platform on one date | [ADR-0010](adr/0010-api-and-serving.md#endpoints) |
| `/places?q=` | Whole stops by name | [ADR-0013](adr/0013-trip-planner-and-arrivals.md), [ADR-0015](adr/0015-stop-municipality.md) |
| `/nearby?lat=&lon=` | The nearest whole stops | [ADR-0013](adr/0013-trip-planner-and-arrivals.md) |
| `/trips?from=&to=&time=` | Direct buses between two stops | [ADR-0013](adr/0013-trip-planner-and-arrivals.md) |
| `/arrivals?stop=&time=` | All buses at one stop | [ADR-0013](adr/0013-trip-planner-and-arrivals.md) |
| `/connections?from=&to=&time=` | Trips with one change | [ADR-0016](adr/0016-trips-with-a-change.md) |

The page itself is served at `/`.

## 8. Known limitations

- **Accuracy target (QA3) not met:** 112.2 s against a target of 104.5 s; see [model v2](results/model_v2.md).
- **Retraining (QA2) is manual:** the daily job does not train the model.
- **Predictions are up to a day old**, or older if the daily job fails.
- **Searches late on the last day** show less than 24 hours, because predictions end at today + 7.
- **One database connection per request**, without pooling. Parallel load was not tested.
- **Migrations are applied by hand.**
- **Not ready for public hosting:** see [before hosting](before-hosting.md).
