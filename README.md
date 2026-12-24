# Transit Delay Predictor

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

Measured on 2,407,915 departures from 2026-11-23 to 2026-12-20; details in [docs/results/baselines.md](docs/results/baselines.md). The model's target is an MAE of 104.5 s or lower, 10% below B1.

## Run it

<!-- Exact commands from clone to running -->

### Run the collector

Requires [uv](https://docs.astral.sh/uv/) and PostgreSQL. uv installs Python 3.12 (pinned in `.python-version`) and the package in editable mode.

```bash
uv sync                           # creates .venv with runtime + dev dependencies
cp .env.example .env              # then fill in DATABASE_URL and ET_CLIENT_NAME
psql "$DATABASE_URL" -f db/schema.sql
uv run python -m collector
```

The collector is no longer run in production: the [daily import](#daily-import) replaced it on 2026-12-22 (see [ADR-0006](docs/adr/0006-entur-daily-files.md)). The code is kept as a reference implementation.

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

### Checks

```bash
createdb -U postgres transit_delay_test   # once, then set TEST_DATABASE_URL in .env
uv run ruff check .
uv run pytest
```

Database tests are skipped when `TEST_DATABASE_URL` is not set. They apply `db/schema.sql` and the migrations, and roll back their changes.

## Operations

### Daily import

On the Windows host, the scheduled task "Transit Daily Import" imports the last 30 days at 09:00 every day (see [ADR-0006](docs/adr/0006-entur-daily-files.md#how-the-daily-import-runs)). Register it from the repo root in PowerShell as administrator:

```powershell
$repo = (Get-Location).Path
New-Item -ItemType Directory -Force "$repo\data\logs" | Out-Null
$command = "`"$repo\.venv\Scripts\python.exe`" -m importer.backfill --datasource AKT --days 30 >> `"$repo\data\logs\daily_import.log`" 2>&1"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$command`"" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Daily -At 09:00
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Transit Daily Import" -Action $action -Trigger $trigger -Principal $principal -Settings $settings
```

Run it once and check the result (`LastTaskResult` is 0 on success, 1 if any file failed):

```powershell
Start-ScheduledTask -TaskName "Transit Daily Import"
Get-ScheduledTaskInfo -TaskName "Transit Daily Import"
Get-Content data\logs\daily_import.log -Tail 5
```

## Docs

- [Problem and requirements](docs/01-problem-and-requirements.md)
- [Architecture](docs/02-architecture.md)
- [ADR template](docs/adr/0000-template.md)
- [ADR-0001: Record architecture decisions](docs/adr/0001-record-architecture-decisions.md)
- [Entur data exploration notes](docs/notes/entur-data-exploration.md)
