# ADR-0008: Evaluate baselines in one PostgreSQL query

- **Status:** Accepted
- **Date:** 2026-12-24
- **Related requirements:** FR4, QA3

## Context

FR4 requires every model to be evaluated against baselines B0 and B1, and QA3 sets its target relative to B1. The baselines therefore need fixed rules for which rows count, how the data is split and how B1 is computed, and they must give the same numbers on every run. The history is about 35M rows in PostgreSQL (ADR-0004).

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: One SQL query in PostgreSQL | Data stays in the database; no new dependency; medians and grouping are built in | One long query; harder to step through than Python |
| B: pandas | Familiar for data analysis; easy to inspect step by step | New dependency; millions of rows must be loaded into memory first |

## Decision

Option A, because PostgreSQL already holds the data and can do the whole calculation:

1. A new `evaluation` package computes B0, B1 and B1-mean in one query. It is run with `python -m evaluation`.
2. The rules (row filters, time-based split, B1 levels with the median, day types) are defined in [requirements, section 9](../01-problem-and-requirements.md#9-data-used-for-training-and-evaluation).
3. Results are written to [docs/results/baselines.md](../results/baselines.md), which is generated and not edited by hand.

B1 has an MAE of 116.1 s against 223.7 s for B0, so the QA3 target is 104.5 s or lower (10% below B1). The results were reproduced exactly on a second machine.

## Consequences

- **Easier:** no new dependency; the results can be regenerated with one command.
- **Harder:** changing a rule means changing the query, its tests and section 9 together. The periods are constants, so a new split is a code change, and B1 and the QA3 target must then be measured again.
- **Revisit if:** the evaluation needs something SQL does not do well.
