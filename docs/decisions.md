# Decisions log

Small decisions that don't warrant an ADR. One line each, newest last.

- 2026-12-14: Python tooling is uv, Python 3.12, ruff and pytest; see [ADR-0005](adr/0005-python-tooling.md).
- 2026-12-16: Entur's daily files are the primary history source, replacing the live collector; see [ADR-0006](adr/0006-entur-daily-files.md).
- 2026-12-16: Schema changes are numbered, idempotent SQL files in `db/migrations/`, applied by hand, and `db/schema.sql` is kept up to date for new databases. Alembic (fixed stack) is to be adopted before the API phase.
