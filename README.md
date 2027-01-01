# Agder Transit

[![CI](https://github.com/hamtaz/transit_predictor/actions/workflows/ci.yml/badge.svg)](https://github.com/hamtaz/transit_predictor/actions/workflows/ci.yml)

Predicts how late AKT buses in Agder, Norway, will be, for every planned departure from today to 7 days ahead. It learns from Entur's records of when the buses really ran, and shows the predicted times in a trip planner for passengers who plan ahead.

![Trip planner with a change of bus, predicted times and a map, from Universitetet in Grimstad to Idda](docs/img/frontend.png)

## Results

Mean absolute error (MAE) on 2,407,915 departures from 2026-11-23 to 2026-12-20, which the model was not trained on:

| Prediction | MAE |
|---|---|
| **Model v2 (LightGBM)** | **112.2 s** |
| B1: median delay of the same trip over 28 days | 116.1 s |
| Timetable: every bus is on time | 223.7 s |

The model's error is about half the timetable's.

**The accuracy target was not met.** The target was an error 10% below B1, which is 104.5 s or lower. Model v2 is 3.3% below B1. It does better on trips without their own history, where B1 has to use a fallback: 9.3% below B1.

Details: [baselines](docs/results/baselines.md), [model v2](docs/results/model_v2.md) and the earlier [model v1](docs/results/model_v1.md).

**Response time:** the target is a p95 below 500 ms, and all three search endpoints meet it:

| Endpoint | p95 |
|---|---|
| `/arrivals`: all buses at one stop | 24 ms |
| `/trips`: direct buses between two stops | 60 ms |
| `/connections`: trips with one change | 378 ms |

Measured on 2027-01-01 with 1,000 requests per endpoint, one at a time, on a desktop PC with an AMD Ryzen 7 7800X3D; see [ADR-0010](docs/adr/0010-api-and-serving.md#qa4-result).

## How it works

```mermaid
flowchart LR
    entur[Entur open data] -->|actual times, timetable, stops| job[Daily job]
    model[Trained model v2] --> job
    job -->|history and predictions| db[(PostgreSQL)]
    db --> api[FastAPI]
    api --> page[Web page]
```

Once a day, a job imports the newest actual times and the timetable, predicts the delay of every planned departure, and stores the predictions in PostgreSQL. The API only reads stored predictions, so it never runs the model. The model is trained separately, on departures from 2026-01-05 to 2026-11-22.

More in [the architecture document](docs/02-architecture.md).

## Run it yourself

Needs [Docker](https://docs.docker.com/get-docker/) with Compose. PostgreSQL and Python are not needed.

```bash
git clone https://github.com/hamtaz/transit_predictor.git
cd transit_predictor
sh scripts/get_model.sh             # Windows: powershell -ExecutionPolicy Bypass -File scripts/get_model.ps1
docker compose run --rm pipeline    # starts the database, imports 30 days and predicts
docker compose up -d api
```

**Download the model first**, as above: it is not in git, and the pipeline can't predict without it.

Then open <http://localhost:8000> and plan a trip, for example from "Grimstad Odden" to "Lund torv". The API docs are at <http://localhost:8000/docs>.

**Time:** the pipeline took 2 min 42 s, including building the image, on the PC above with the PostgreSQL image already downloaded.

**Disk:** about 4.04 GB in total after one run, from `docker system df -v`. The rows below add up to more, because the two images share 88 MB and all but 64.5 MB of the build cache is also part of the app image.

| What | Size |
|---|---|
| App image | 1.05 GB |
| PostgreSQL image | 681 MB |
| Database, with 30 days of history | 2.275 GB |
| Downloaded Entur files | 54 MB |
| Build cache | 1.027 GB |

- **New data:** run the pipeline again, at most once a day. Without it, `/health` turns `stale` after 2 days.
- **After `git pull`**, rebuild with `docker compose up -d --build api`. Without `--build`, Docker keeps running the old code. The pipeline uses the same image.
- **If the update has new files in `db/migrations/`**, apply them to an existing database, for example `docker compose exec db psql -U postgres -d transit_delay -f /db/migrations/0010_predictions_created_at.sql`.
- **Settings:** `ET_CLIENT_NAME` and `POSTGRES_PASSWORD` can be set in `.env`. Entur asks clients to identify themselves, so set your own `ET_CLIENT_NAME` (`company-application`) if you keep it running. The password only applies when the database is created.
- **Remove the containers and all data:** `docker compose --profile pipeline down -v`.

To run it without Docker, train the model or schedule the daily job, see [development and operations](docs/development.md).

## Known limitations

- **Accuracy:** the model is off by 112 s on average, so a predicted change of bus can still be missed.
- **No live data:** predictions are made once a day. In the last hour before departure, Entur's own real-time estimates are the better source.
- **No weather:** the model does not know about snow or other conditions on the day.
- **Public holidays are untested:** the test period has none. The holiday list ends in May 2027 and must be extended by hand.
- **Retraining is manual:** the daily job updates the history behind the predictions, but not the model.
- **At most one change of bus**, and walks between stops are estimated from the straight line.
- **Not ready for public hosting:** see [what to fix first](docs/before-hosting.md). Response times with parallel requests were not tested.

## Documentation

- [Problem and requirements](docs/01-problem-and-requirements.md)
- [Architecture](docs/02-architecture.md) and the [decision records (ADRs)](docs/adr/)
- [Development and operations](docs/development.md)
- [Before hosting](docs/before-hosting.md)
- [Notes on Entur's data](docs/notes/entur-data-exploration.md)

## Data and credits

Data made available by [Entur](https://entur.no), under the [Norwegian Licence for Open Government Data (NLOD)](https://data.norge.no/nlod/en). Map images are from [Kartverket](https://www.kartverket.no). This is a student project, and not an official AKT or Entur service.
