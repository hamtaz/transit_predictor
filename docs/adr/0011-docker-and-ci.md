# ADR-0011: Docker Compose for self-hosting and GitHub Actions for CI

- **Status:** Proposed
- **Date:** 2026-12-25
- **Related requirements:** FR1, FR2, FR5, QA5

## Context

Running the system needs PostgreSQL, Python, uv, seven SQL files in the right order and a trained model. Others should be able to try it with a few commands and without a local PostgreSQL. The tests should also run on every push, including the database tests, which are skipped when no test database is set.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: Docker Compose + GitHub Actions | One file describes the whole system; the same PostgreSQL version everywhere; free (QA5) | Docker is needed to run it; image of its own to maintain |
| B: Setup instructions only | Nothing new to maintain | Many manual steps; differs per machine; no automatic tests |

## Decision

Option A.

1. **One image**, `python:3.12-slim` with uv and a non-root user, is used by two services: `api` (always on, port 8000 on localhost only) and `pipeline` (on demand: `docker compose run --rm pipeline`).
2. **Database:** `postgres:19`, the same major version as the local installation, with a named volume and no published port. `db/init.sh` applies `db/schema.sql` and all migrations when the volume is empty. Later migrations are applied by hand, as before.
3. **Model files** are not in git. They are attached to the GitHub release `v0.1-model`, downloaded with `scripts/get_model`, and mounted read-only.
4. **CI:** ruff and pytest on every push and pull request, with a PostgreSQL service container. In CI, a missing test database is an error instead of a skip.

The scheduled task on the developer's PC (ADR-0002, ADR-0010) is unchanged. Docker is an alternative for others.

## Consequences

- **Easier:** a working copy with 30 days of history from a few commands; untested code is noticed on push.
- **Harder:** a new model version needs a new release and new script URLs. With 30 days of history the model can be used, but not trained again.
- **Revisit if:** the system is hosted publicly (passwords, TLS and backups are not covered here).
