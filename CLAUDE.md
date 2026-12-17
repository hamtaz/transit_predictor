# CLAUDE.md

Predicts AKT (Agder) bus delays from Entur SIRI-ET data. Python + PostgreSQL, running on Windows (must stay portable to Linux).

## Before any task
- Read docs/01-problem-and-requirements.md, docs/02-architecture.md and docs/adr/.

## Decisions
- Only implement what an Accepted ADR covers. If a task needs a new component, library or interface change, stop and tell me an ADR is needed. Don't decide it yourself.
- Never change API contracts in docs/02-architecture.md §7 without an ADR.
- Never change the database schema (db/schema.sql) without telling me first.

## Code
- All configuration from environment variables; no hardcoded paths, credentials or Windows-specific code.
- Keep comments minimal.
- Add or update tests for parsing and database logic.

## Safety
- Never read, print or commit .env or any credentials.
- Don't commit or push; I review and commit myself.

## Commands
- Tests: `uv run pytest`
- Lint: `uv run ruff check .`
- Import daily files: `uv run python -m importer <file> [<file> ...]`
- Run collector: `uv run python -m collector` (on the host: scheduled task "Transit Collector")

## When done
- List the files changed, what changed and why, and how to verify it.