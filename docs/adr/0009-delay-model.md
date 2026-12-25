# ADR-0009: Predict delays with LightGBM on weekly as-of history

- **Status:** Accepted
- **Date:** 2026-12-25
- **Related requirements:** FR3, FR4, QA2, QA3

## Context

FR3 requires a delay model, and QA3 requires an MAE at least 10% below B1 (≤ 104.5 s). The row filters, the split, the day types and B1 are fixed by [ADR-0008](0008-evaluation-baselines.md) and [requirements, section 9](../01-problem-and-requirements.md#9-data-used-for-training-and-evaluation).

B1 is already a strong predictor, so the model should start from the same history and learn when to deviate from it. That creates a leakage risk: if a training row's history includes its own delay, or later ones, the model learns to trust the history more than it can in real use.

## Options considered

**Model**

| Option | Pros | Cons |
|---|---|---|
| A: LightGBM | Handles NULLs and categoricals natively; optimises MAE directly; trains on millions of rows on a PC | New dependency; cannot extrapolate beyond the delays it has seen |
| B: Linear model | Simple; easy to explain | Interactions (line × hour × stop) must be built by hand; needs imputation and encoding |
| C: Neural network | Can learn stop and line embeddings | More tuning and compute; harder to explain |

**History features**

| Option | Pros | Cons |
|---|---|---|
| A: One history for all training rows | Computed once | Leaks: rows see their own and later delays |
| B: As of each service date | Freshest history | About 7 times the computation of C |
| C: As of each Monday | No leakage; matches weekly retraining (QA2); about 47 computations | History is up to 6 days older than it could be |

## Decision

LightGBM (A) with history as of each Monday (C), in a new `model` package run with `python -m model`. The numbered points and the result below describe v1 (`python -m model --v1`); [model v2](#model-v2) builds on it and is the default.

1. **As-of history:** for a week starting on Monday W, history covers the 28 days W−28 to W−1. Training weeks run from 2026-01-05, the first Monday used after enough history exists. The whole test period uses history as of the split, 2026-11-23, exactly like B1.
2. **Storage:** the history is computed in SQL and kept in two derived tables, `hist_trip` and `hist_line`. They are defined in `db/schema.sql` and `db/migrations/0004_model_history.sql`, and can be rebuilt from `stop_calls` at any time with `python -m model --rebuild-history`.
3. **Features:**

| Feature | Source |
|---|---|
| Median, p10, p90 and count per trip, quay and day type | `hist_trip` |
| Median and count per line, quay, hour and day type | `hist_line` |
| Hour, minute of day (Europe/Oslo), weekday, stop sequence | Aimed departure and the timetable |
| Line, quay | Categoricals |
| Norwegian public holiday | Fixed list, 2025-12 to 2027-05 |

   Missing history stays NULL. Every feature is known before the trip runs.

4. **Objective:** `l1` (MAE), the metric in QA3. The delays are right-skewed, and squared error would be dominated by a few very late buses.
5. **Training rows:** a repeatable 20% random sample, to fit in memory. Sampling is only done inside training; the split stays time-based.
6. **Validation:** the last two training weeks (2026-11-09 to 2026-11-22), unsampled, decide early stopping. The test set is only used for the final report.
7. **Dependencies:** `lightgbm` and `pandas`.

Results are written to [docs/results/model_v1.md](../results/model_v1.md), which is generated and not edited by hand. The model file is saved in `MODEL_DIR` (default `data/models`, not in git).

### Result (v1)

Measured 2026-12-25 on the test period, 2026-11-23 to 2026-12-20:

| Test calls | B1 MAE | Model v1 MAE | Change |
|---|---|---|---|
| All | 116.1 s | 113.2 s | -2.4% |
| Fallback trips (B1 levels 2 and 3) | 111.3 s | 102.3 s | -8.1% |

**QA3 (10% below B1, ≤ 104.5 s) is not met.**

### Known limitations

- **Holiday feature untested:** the test period has no public holidays.
- **No tuning in v1:** the parameters are modest defaults; only the number of trees is chosen, by early stopping. v2 is lightly tuned.
- **Weather excluded:** training on it needs archived forecasts, because the observed weather is not known when predicting. Planned for a later version.

### Model v2

*Added 2026-12-25.* v2 keeps v1's design and rules, and changes three things:

1. **Two new history features**, from the same 28 days before the week, so no row sees its own week or later:
   - **Weekday history:** median and count per trip, quay and weekday (Monday to Sunday).
   - **Trend:** the median of the last 7 days minus the 28-day median, per trip, quay and day type.

   They are computed while loading instead of stored, because a weekday history table would be about 51M rows. The loaded rows are cached in `data/tuning` (about 2 GB, not in git).
2. **All training rows** instead of 20%. LightGBM reads them from disk in batches, which keeps memory use at about 2 GB.
3. **Configuration:** `num_leaves` 127, `learning_rate` 0.05, `min_data_in_leaf` 200.

**Why:** the variants were compared on the validation weeks only (2026-11-09 to 2026-11-22), where B1 is 103.80 s. The runs are made with `python -m model.tune`.

| Features | Rows | Leaves / rate / min data | Validation MAE | Against B1 |
|---|---|---|---|---|
| **Both** | **All** | **127 / 0.05 / 200** | **98.40 s** | **-5.2%** |
| Both | 20% | 127 / 0.05 / 200 | 99.04 s | -4.6% |
| Both | 20% | 127 / 0.1 / 200 | 99.11 s | -4.5% |
| Both | 20% | 63 / 0.1 / 200 | 99.14 s | -4.5% |
| v1 + trend | 20% | 63 / 0.1 / 200 | 99.22 s | -4.4% |
| v1 + weekday history | 20% | 63 / 0.1 / 200 | 99.25 s | -4.4% |
| Both | 20% | 31 / 0.1 / 200 | 99.31 s | -4.3% |
| v1 | 20% | 63 / 0.1 / 200 | 99.35 s | -4.3% |

Nine of the 12 parameter combinations were run; learning rate 0.05 was skipped for the three weakest. More rows helped most (0.64 s). The new features gave 0.21 s and tuning 0.10 s, and differences of about 0.1 s are close to noise.

**Final training:** training and validation weeks together (2026-01-05 to 2026-11-22), with a fixed 1,408 trees: the validation run's best iteration (1,280) plus 10% for the extra data. There was no early stopping.

**Result:** the test set was run once for v2, on 2026-12-25; see [model_v2.md](../results/model_v2.md).

| Test calls | B1 MAE | Model v1 MAE | Model v2 MAE | v2 against B1 |
|---|---|---|---|---|
| All | 116.1 s | 113.2 s | 112.2 s | -3.3% |
| Fallback trips (B1 levels 2 and 3) | 111.3 s | 102.3 s | 101.0 s | -9.3% |

**QA3 (10% below B1, ≤ 104.5 s) is still not met.** The small gains from features and tuning suggest that new information, such as weather forecasts, is needed.

The model stores lines and quays as positions in `model_v2_categories.json`, which is saved next to it and is needed to make predictions.

## Consequences

- **Easier:** B1 can be read directly from the features, so each run checks that it reproduces B1's MAE on the same rows before reporting.
- **Harder:**
  - History already stored is not recomputed. If older rows in `stop_calls` or the history rules change, it must be rebuilt with `--rebuild-history`, which also clears the row cache.
  - History is 0–6 days old in training but 0–27 days old in the test period, so the test is harder than weekly retraining (QA2) would be.
  - The holiday list must be extended before 2027-06.
- **Revisit if:** new features such as weather are added to reach QA3, or the split changes.
