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

Tests: `uv run pytest`. The upsert test runs only when `TEST_DATABASE_URL` is set; it rolls back its changes.

## Docs

- [Problem and requirements](docs/01-problem-and-requirements.md)
- [Architecture](docs/02-architecture.md)
- [ADR template](docs/adr/0000-template.md)
- [ADR-0001: Record architecture decisions](docs/adr/0001-record-architecture-decisions.md)
- [Entur data exploration notes](docs/notes/entur-data-exploration.md)
