# Decisions log

Small decisions that don't warrant an ADR. One line each, newest last.

- 2026-12-14: Python tooling is uv, Python 3.12, ruff and pytest; see [ADR-0005](adr/0005-python-tooling.md).
- 2026-12-16: Entur's daily files are the primary history source, replacing the live collector; see [ADR-0006](adr/0006-entur-daily-files.md).
- 2026-12-16: Schema changes are numbered, idempotent SQL files in `db/migrations/`, applied by hand, and `db/schema.sql` is kept up to date for new databases. Alembic (fixed stack) is to be adopted before the API phase.
- 2026-12-22: The live collector is disabled after two clean daily-import runs; see [ADR-0006](adr/0006-entur-daily-files.md).
- 2026-12-22: B1 uses the median, and the QA3 target is 10% below B1; see [requirements, section 9](01-problem-and-requirements.md#9-data-used-for-training-and-evaluation).
- 2026-12-24: The planned timetable comes from AKT's GTFS export; see [ADR-0007](adr/0007-planned-timetable-gtfs.md).
