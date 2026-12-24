# ADR-0005: Use uv, Python 3.12, ruff and pytest for Python tooling

- **Status:** Accepted
- **Date:** 2026-12-14
- **Related requirements:** FR1, QA1

## Context

The fixed v1 stack is uv with Python 3.12. The collector was first set up differently: a pip-created venv on Python 3.13, deps in `requirements.txt`, no `pyproject.toml`, and the package not installed. As a result the scheduled task (ADR-0002) failed with `No module named collector`. The workaround was to set `PYTHONPATH` inside the task action, which made the task fragile and different from how the code runs anywhere else. An outage longer than about 10 minutes permanently loses trips (ADR-0003), so setup and runs must be reproducible.

## Options considered

**Environment, dependencies and lockfile**

| Option | Pros | Cons |
|---|---|---|
| A: pip + venv + `requirements.txt` | Built in; no extra tool | No lockfile; Python version not pinned; package not installed without extra steps |
| B: uv + `pyproject.toml` + `uv.lock` | One command creates the venv, installs the pinned Python, deps and the package; lockfile | Extra tool to install |
| C: Poetry | Lockfile; mature | Slower; does not install Python itself |

**Lint and format**

| Option | Pros | Cons |
|---|---|---|
| A: ruff | One tool for lint and format; fast | Another dev dependency |
| B: flake8 + black | Established | Two tools to configure |

## Decision

- **uv** manages the virtual environment, dependencies and the lockfile, using `pyproject.toml` and `uv.lock`.
- **Python 3.12**, pinned in `.python-version` and limited by `requires-python = ">=3.12,<3.13"`.
- **ruff** for lint and format, as a dev dependency.
- **pytest** for tests, as a dev dependency.

### Additions

*Added 2026-12-24.*

- **httpx** (fixed stack) is the HTTP client for the history import, `importer.backfill`.
- **PostgreSQL 19** is the installed database version (19.0 on Windows).

## Consequences

- **Easier:** the package is installed editable from the `src` layout, so `python -m collector` works from any directory without `PYTHONPATH`, including in the scheduled task. `uv.lock` is committed, so every machine gets the same versions. `uv sync` is the only setup step.
- **Harder:** uv must be installed on every machine that runs the code; dependency changes go through `uv add`/`uv lock` instead of editing a requirements file.
- **Revisit if:** a dependency needs a Python version other than 3.12, or the project moves to a host where uv is not available.
