# Development and operations

How to run each part without Docker, and how the daily job is scheduled. To only try the project, use Docker as described in the [README](../README.md#run-it-yourself).

## Run the collector

Requires [uv](https://docs.astral.sh/uv/) and PostgreSQL. uv installs Python 3.12 (pinned in `.python-version`) and the package in editable mode.

```bash
uv sync                           # creates .venv with runtime + dev dependencies
cp .env.example .env              # then fill in DATABASE_URL and ET_CLIENT_NAME
psql "$DATABASE_URL" -f db/schema.sql
uv run python -m collector
```

The collector is no longer run in production: the [daily import](#daily-pipeline) replaced it on 2026-12-22 (see [ADR-0006](adr/0006-entur-daily-files.md)). The code is kept as a reference implementation.

## Import Entur daily files

Accepts `.csv` and `.csv.gz`; safe to repeat (see [ADR-0006](adr/0006-entur-daily-files.md)).

```bash
uv run python -m importer data/akt_2026-12-15.csv
```

## Backfill history

Downloads Entur's monthly and daily files to `RAW_DIR` (default `data/raw`) and imports them, oldest first. Safe to repeat; files already downloaded are only fetched again if Entur has changed them (MD5). Without `--from`, history goes back to 2020-01.

```bash
uv run python -m importer.backfill --datasource AKT --from 2025-12-01 --dry-run
```

`--days N` imports only the daily files for the last N days, and can't be combined with `--from`/`--to`.

## Train and evaluate the model

Trains model v2 on the imported history, writes [docs/results/model_v2.md](results/model_v2.md) and saves the model to `MODEL_DIR` (default `data/models`); see [ADR-0009](adr/0009-delay-model.md). The first run also builds the history tables `hist_trip` and `hist_line`; later runs reuse them. Don't run it twice at the same time.

Training takes about 40 minutes. The first run also caches the training rows in `data/tuning` (about 2 GB), which takes about 20 minutes more. The cache can be deleted afterwards. Add `--v1` to train model v1 instead.

```bash
uv run python -m model
```

The daily import can change rows up to 30 days old, but stored history is not updated. Add `--rebuild-history` to clear the row cache and compute both tables again from `stop_calls` before training:

```bash
uv run python -m model --rebuild-history
```

A database created before these tables existed needs `db/migrations/0004_model_history.sql` first.

## Predict the next 7 days

Predicts every planned departure from today to today + 7 with model v2 and replaces those dates in the `predictions` table; see [ADR-0010](adr/0010-api-and-serving.md). The [daily pipeline](#daily-pipeline) runs it after both imports. It needs `model_v2.txt` and `model_v2_categories.json` in `MODEL_DIR`. A database created before the table existed needs `db/migrations/0005_predictions.sql` and `0006_predictions_history_level.sql` first.

```bash
uv run python -m importer.timetable --days 7
uv run python -m model.predict --days 7
```

## Run the API and the page

Read-only API on top of the predictions (see [ADR-0010](adr/0010-api-and-serving.md#endpoints)), and the page that uses it at <http://127.0.0.1:8000> (see [ADR-0012](adr/0012-frontend.md), [ADR-0013](adr/0013-trip-planner-and-arrivals.md) and [ADR-0014](adr/0014-map.md)). The API docs are at <http://127.0.0.1:8000/docs>. An older database needs the migrations in `db/migrations/` from `0007` on first, and then one run of the [daily pipeline](#daily-pipeline).

```bash
uv run uvicorn api.main:app --reload --no-access-log
```

With the API running, measure QA4 (p95 below 500 ms) for `/arrivals`, `/trips` and `/connections`, which takes about 6 minutes:

```bash
uv run python -m api.benchmark
```

## Checks

```bash
createdb -U postgres transit_delay_test   # once, then set TEST_DATABASE_URL in .env
uv run ruff check .
uv run pytest
```

Database tests are skipped when `TEST_DATABASE_URL` is not set. They apply `db/schema.sql` and the migrations, and roll back their changes.

## Operations

### Daily pipeline

`python -m pipeline.daily` is the single job to schedule on the main machine. It runs these steps in order:

1. `importer.backfill --datasource AKT --days 30`: history (see [ADR-0006](adr/0006-entur-daily-files.md#how-the-daily-import-runs))
2. `importer.timetable --days 7`: planned timetable (see [ADR-0007](adr/0007-planned-timetable-gtfs.md))
3. `model.predict --days 7`: predictions (see [ADR-0010](adr/0010-api-and-serving.md))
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
