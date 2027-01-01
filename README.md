# Transit Delay Predictor

[![CI](https://github.com/hamtaz/transit_predictor/actions/workflows/ci.yml/badge.svg)](https://github.com/hamtaz/transit_predictor/actions/workflows/ci.yml)

![Trip planner with a change of bus, predicted times and a map, from Universitetet in Grimstad to Idda](docs/img/frontend.png)

<!-- One line: what it predicts, for whom, using which data -->

## Status

Ingests 12 months of AKT stop-call data (35M rows) from Entur's daily SIRI-ET exports, with 100% measured import integrity and a daily scheduled refresh.

## Architecture

<!-- 2–3 sentence summary of the system -->

See [docs/02-architecture.md](docs/02-architecture.md) for details.

## Results

| Baseline | MAE (seconds) |
|---|---|
| B0 (schedule) | 223.7 |
| B1 (median) | 116.1 |
| B1-mean | 117.1 |
| Model v1 (LightGBM) | 113.2 |
| Model v2 (LightGBM) | 112.2 |

Measured on 2,407,915 departures from 2026-11-23 to 2026-12-20; details in [docs/results/baselines.md](docs/results/baselines.md).

**Neither model meets the accuracy target (QA3)**, which is an MAE of 104.5 s or lower, 10% below B1. Model v2 has 112.2 s against 116.1 s for B1 (-3.3%), and model v1 has 113.2 s (-2.4%). On trips without their own history, where B1 uses a fallback, v2 is 9.3% better than B1 and v1 8.1%. Details in [model_v2.md](docs/results/model_v2.md) and [model_v1.md](docs/results/model_v1.md).

## Run it yourself

Needs [Docker](https://docs.docker.com/get-docker/) with Compose, about 5 GB of disk and 4 GB of memory for Docker. PostgreSQL and Python are not needed. See [ADR-0011](docs/adr/0011-docker-and-ci.md).

```bash
git clone https://github.com/hamtaz/transit_predictor.git
cd transit_predictor
sh scripts/get_model.sh             # Windows: powershell -ExecutionPolicy Bypass -File scripts/get_model.ps1
docker compose up -d db             # creates the tables on the first start
docker compose run --rm pipeline    # builds the image, imports 30 days and predicts: about 13 minutes
docker compose up -d api
```

Then open <http://localhost:8000> and plan a trip, for example from "Grimstad Odden" to "Lund torv". The API docs are at <http://localhost:8000/docs>.

- **New data:** run the pipeline again, at most once a day. Without it, `/health` turns `stale` after 2 days.
- **Settings:** `ET_CLIENT_NAME` and `POSTGRES_PASSWORD` can be set in `.env`. Entur asks clients to identify themselves, so set your own `ET_CLIENT_NAME` (`company-application`) if you keep it running. The password only applies when the database is created.
- **After an update with new files in `db/migrations/`**, apply them to an existing database, for example `docker compose exec db psql -U postgres -d transit_delay -f /db/migrations/0009_stop_municipality.sql`.
- **Remove everything**, including the data: `docker compose --profile pipeline down -v`.

## Run it

Without Docker, for development.

<!-- Exact commands from clone to running -->

### Run the collector

Requires [uv](https://docs.astral.sh/uv/) and PostgreSQL. uv installs Python 3.12 (pinned in `.python-version`) and the package in editable mode.

```bash
uv sync                           # creates .venv with runtime + dev dependencies
cp .env.example .env              # then fill in DATABASE_URL and ET_CLIENT_NAME
psql "$DATABASE_URL" -f db/schema.sql
uv run python -m collector
```

The collector is no longer run in production: the [daily import](#daily-pipeline) replaced it on 2026-12-22 (see [ADR-0006](docs/adr/0006-entur-daily-files.md)). The code is kept as a reference implementation.

### Import Entur daily files

Accepts `.csv` and `.csv.gz`; safe to repeat (see [ADR-0006](docs/adr/0006-entur-daily-files.md)).

```bash
uv run python -m importer data/akt_2026-12-15.csv
```

### Backfill history

Downloads Entur's monthly and daily files to `RAW_DIR` (default `data/raw`) and imports them, oldest first. Safe to repeat; files already downloaded are only fetched again if Entur has changed them (MD5). Without `--from`, history goes back to 2020-01.

```bash
uv run python -m importer.backfill --datasource AKT --from 2025-12-01 --dry-run
```

`--days N` imports only the daily files for the last N days, and can't be combined with `--from`/`--to`.

### Train and evaluate the model

Trains model v2 on the imported history, writes [docs/results/model_v2.md](docs/results/model_v2.md) and saves the model to `MODEL_DIR` (default `data/models`); see [ADR-0009](docs/adr/0009-delay-model.md). The first run also builds the history tables `hist_trip` and `hist_line`; later runs reuse them. Don't run it twice at the same time.

Training takes about 40 minutes. The first run also caches the training rows in `data/tuning` (about 2 GB), which takes about 20 minutes more. The cache can be deleted afterwards. Add `--v1` to train model v1 instead.

```bash
uv run python -m model
```

The daily import can change rows up to 30 days old, but stored history is not updated. Add `--rebuild-history` to clear the row cache and compute both tables again from `stop_calls` before training:

```bash
uv run python -m model --rebuild-history
```

A database created before these tables existed needs `db/migrations/0004_model_history.sql` first.

### Predict the next 7 days

Predicts every planned departure from today to today + 7 with model v2 and replaces those dates in the `predictions` table; see [ADR-0010](docs/adr/0010-api-and-serving.md). The [daily pipeline](#daily-pipeline) runs it after both imports. It needs `model_v2.txt` and `model_v2_categories.json` in `MODEL_DIR`. A database created before the table existed needs `db/migrations/0005_predictions.sql` and `0006_predictions_history_level.sql` first.

```bash
uv run python -m importer.timetable --days 7
uv run python -m model.predict --days 7
```

### Run the API and the page

Read-only API on top of the predictions (see [ADR-0010](docs/adr/0010-api-and-serving.md#endpoints)), and the page that uses it at <http://127.0.0.1:8000> (see [ADR-0012](docs/adr/0012-frontend.md), [ADR-0013](docs/adr/0013-trip-planner-and-arrivals.md) and [ADR-0014](docs/adr/0014-map.md)). The API docs are at <http://127.0.0.1:8000/docs>. An older database needs the migrations in `db/migrations/` from `0007` on first, and then one run of the [daily pipeline](#daily-pipeline).

```bash
uv run uvicorn api.main:app --reload --no-access-log
```

With the API running, measure QA4 (p95 below 500 ms) on the 20 busiest stops:

```bash
uv run python -m api.benchmark
```

### Checks

```bash
createdb -U postgres transit_delay_test   # once, then set TEST_DATABASE_URL in .env
uv run ruff check .
uv run pytest
```

Database tests are skipped when `TEST_DATABASE_URL` is not set. They apply `db/schema.sql` and the migrations, and roll back their changes.

## Operations

### Daily pipeline

`python -m pipeline.daily` is the single job to schedule on the main machine. It runs these steps in order:

1. `importer.backfill --datasource AKT --days 30`: history (see [ADR-0006](docs/adr/0006-entur-daily-files.md#how-the-daily-import-runs))
2. `importer.timetable --days 7`: planned timetable (see [ADR-0007](docs/adr/0007-planned-timetable-gtfs.md))
3. `model.predict --days 7`: predictions (see [ADR-0010](docs/adr/0010-api-and-serving.md))
4. `pipeline.cleanup`: deletes timetable and prediction rows older than 30 days; the history in `stop_calls` is kept

A failed step is logged and the next ones still run. The exit code is 1 if any step failed.

The machine needs the migrations in `db/migrations/`, and `model_v2.txt` and `model_v2_categories.json` in `MODEL_DIR`. When the prediction step fails, the old predictions stay in place.

On the Windows host, schedule it at 09:00 every day as the task "Transit Daily Pipeline". Register it from the repo root in PowerShell as administrator. The first line removes the old import-only task, which the pipeline replaces:

```powershell
Unregister-ScheduledTask -TaskName "Transit Daily Import" -Confirm:$false -ErrorAction SilentlyContinue
$repo = (Get-Location).Path
New-Item -ItemType Directory -Force "$repo\data\logs" | Out-Null
$command = "`"$repo\.venv\Scripts\python.exe`" -m pipeline.daily >> `"$repo\data\logs\daily_pipeline.log`" 2>&1"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$command`"" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Daily -At 09:00
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Transit Daily Pipeline" -Action $action -Trigger $trigger -Principal $principal -Settings $settings
```

Run it once and check the result (`LastTaskResult` is 0 on success):

```powershell
Start-ScheduledTask -TaskName "Transit Daily Pipeline"
Get-ScheduledTaskInfo -TaskName "Transit Daily Pipeline"
Get-Content data\logs\daily_pipeline.log -Tail 15
```

## Docs

- [Problem and requirements](docs/01-problem-and-requirements.md)
- [Architecture](docs/02-architecture.md)
- [Before hosting](docs/before-hosting.md)
- [ADR template](docs/adr/0000-template.md)
- [ADR-0001: Record architecture decisions](docs/adr/0001-record-architecture-decisions.md)
- [Entur data exploration notes](docs/notes/entur-data-exploration.md)
