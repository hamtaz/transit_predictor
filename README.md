# Transit Delay Predictor

<!-- One line: what it predicts, for whom, using which data -->

## Status

<!-- Current phase and what works today -->

## Architecture

<!-- 2–3 sentence summary of the system -->

See [docs/02-architecture.md](docs/02-architecture.md) for details.

## Results

<!-- Real measured numbers only -->

| Metric | Baseline | Model |
|---|---|---|
| MAE (seconds) | | |
| API latency p95 (ms) | | |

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

On the Windows host the collector runs as the scheduled task "Transit Collector" (see [ADR-0002](docs/adr/0002-collector-hosting.md)); its output is appended to `task.log`.

### Import Entur daily files

Accepts `.csv` and `.csv.gz`; safe to repeat (see [ADR-0006](docs/adr/0006-entur-daily-files.md)).

```bash
uv run python -m importer data/akt_2026-12-15.csv
```

### Backfill history

Downloads Entur's monthly and daily files to `RAW_DIR` (default `data/raw`) and imports them, oldest first. Safe to repeat; files already downloaded are not fetched again. Without `--from`, history goes back to 2020-01.

```bash
uv run python -m importer.backfill --datasource AKT --from 2025-12-01 --dry-run
```

### Checks

```bash
createdb -U postgres transit_delay_test   # once, then set TEST_DATABASE_URL in .env
uv run ruff check .
uv run pytest
```

Database tests are skipped when `TEST_DATABASE_URL` is not set. They apply `db/schema.sql` and the migrations, and roll back their changes.

## Docs

- [Problem and requirements](docs/01-problem-and-requirements.md)
- [Architecture](docs/02-architecture.md)
- [ADR template](docs/adr/0000-template.md)
- [ADR-0001: Record architecture decisions](docs/adr/0001-record-architecture-decisions.md)
- [Entur data exploration notes](docs/notes/entur-data-exploration.md)
