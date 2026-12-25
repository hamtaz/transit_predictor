"""Compare model variants on the validation weeks. Never loads the test period.

Rows, datasets and results are cached in data/tuning; delete it to start over.
"""

import argparse
import csv
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv

from evaluation.baselines import DAY_TYPE, DELAY, MEASURED
from model.features import (
    CALLS,
    CATEGORICAL,
    FEATURES,
    HISTORY_JOINS,
    SAMPLE_PERCENT,
    SPLIT,
    WORK_MEM,
    categories,
    history_window,
    training_weeks,
)
from model.holidays import HOLIDAYS
from model.train import EARLY_STOPPING, PARAMS, VALIDATION_WEEKS

CACHE = Path("data/tuning")
CONNECTIONS = 2
MIN_FREE_GB = 5
TREND_DAYS = 7
MAX_ROUNDS = 3000
WEEKDAY = ["weekday_median", "weekday_count"]
TREND = ["trend"]
COLUMNS = ["delay", "bucket", *FEATURES, *WEEKDAY, *TREND]

KEYS = ["service_date", "service_journey_id"]

ROWS = f"""
COPY (
    WITH calls AS ({{calls}}),
    past AS MATERIALIZED (
        SELECT service_date, service_journey_id, quay_id, {DAY_TYPE} AS day_type,
            extract(isodow FROM service_date)::int - 1 AS weekday, {DELAY} AS delay
        FROM stop_calls
        WHERE service_date BETWEEN %(history_first)s AND %(history_last)s
            AND {MEASURED}
    ),
    by_weekday AS (
        SELECT service_journey_id, quay_id, weekday, count(*) AS weekday_count,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY delay) AS weekday_median
        FROM past GROUP BY service_journey_id, quay_id, weekday
    ),
    recent AS (
        SELECT service_journey_id, quay_id, day_type,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY delay) AS recent_median
        FROM past WHERE service_date >= %(trend_first)s
        GROUP BY service_journey_id, quay_id, day_type
    )
    SELECT {", ".join(KEYS)}, delay, bucket, {", ".join(FEATURES)}, weekday_median, weekday_count,
        recent_median - trip_median AS trend
    FROM calls {HISTORY_JOINS}
    LEFT JOIN by_weekday USING (service_journey_id, quay_id, weekday)
    LEFT JOIN recent USING (service_journey_id, quay_id, day_type)
) TO STDOUT (FORMAT csv, HEADER)
"""


def check_disk():
    free = shutil.disk_usage(".").free / 1024**3
    if free < MIN_FREE_GB + 1:
        raise SystemExit(f"stopped: only {free:.1f} GB free")


def load_frame(conn, as_of, first, last, known, calls=CALLS):
    """KEYS and COLUMNS for each call, with history as of as_of."""
    if first < as_of:
        raise ValueError("history must end before the first row")
    history_first, history_last = history_window(as_of)
    params = {
        "as_of": as_of,
        "first": first,
        "last": last,
        "history_first": history_first,
        "history_last": history_last,
        "trend_first": as_of - timedelta(days=TREND_DAYS),
        "percent": 100,
        "holidays": HOLIDAYS,
    }
    conn.execute(WORK_MEM)
    with conn.cursor() as cur, cur.copy(ROWS.format(calls=calls), params) as copy:
        data = BytesIO(b"".join(copy))
    rows = pd.read_csv(
        data,
        dtype=dict.fromkeys(COLUMNS, "float32")
        | dict.fromkeys(CATEGORICAL + KEYS, "str"),
        keep_default_na=False,
        na_values=[""],
    )
    for c in CATEGORICAL:
        codes = pd.Index(known[c]).get_indexer(rows[c])
        rows[c] = np.where(codes < 0, np.nan, codes)
    return rows


def load_array(conn, as_of, first, last, known):
    """Measured departures, with history as of as_of, as a float32 array of COLUMNS."""
    rows = load_frame(conn, as_of, first, last, known)
    return rows[COLUMNS].to_numpy("float32")


def load_week(conn, week, known):
    """One training week, with history as of its Monday."""
    last = week + timedelta(days=6)
    if last >= SPLIT:
        raise ValueError("the test period must not be loaded")
    return load_array(conn, week, week, last, known)


def cache_weeks(url):
    CACHE.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(url) as conn:
        known = categories(conn)

    def save(week):
        path = CACHE / f"{week}.npy"
        if path.exists():
            return
        check_disk()
        with psycopg.connect(url) as conn:
            rows = load_week(conn, week, known)
        temporary = path.with_suffix(".tmp")
        with temporary.open("wb") as file:
            np.save(file, rows)
        temporary.replace(path)
        print(f"{week}: {len(rows):,} rows", flush=True)

    with ThreadPoolExecutor(CONNECTIONS) as pool:
        list(pool.map(save, training_weeks()))


def read(weeks, percent=100):
    parts = []
    for week in weeks:
        rows = np.load(CACHE / f"{week}.npy", mmap_mode="r")
        parts.append(np.array(rows[rows[:, 1] < percent]))
    return np.concatenate(parts)


class Week(lgb.Sequence):
    """Reads one cached week from disk in batches, to keep memory use low."""

    batch_size = 65536

    def __init__(self, week, columns):
        self.rows = np.load(CACHE / f"{week}.npy", mmap_mode="r")
        self.columns = columns

    def __getitem__(self, index):
        return np.asarray(self.rows[index], "float64")[..., self.columns]

    def __len__(self):
        return len(self.rows)


def build_dataset(names, percent):
    """Return a training set and its validation set."""
    columns = [COLUMNS.index(n) for n in names]
    options = {
        "feature_name": names,
        "categorical_feature": CATEGORICAL,
        "params": {"feature_pre_filter": False, "verbosity": -1},
    }
    weeks = training_weeks()[:-VALIDATION_WEEKS]
    if percent == 100:
        source = [Week(w, columns) for w in weeks]
        label = np.concatenate([w.rows[:, 0] for w in source])
    else:
        rows = read(weeks, percent)
        source, label = rows[:, columns], rows[:, 0]
    train = lgb.Dataset(source, label, **options).construct()
    valid = read(training_weeks()[-VALIDATION_WEEKS:])
    return train, lgb.Dataset(
        valid[:, columns], valid[:, 0], reference=train, **options
    ).construct()


def dataset(features, percent):
    """As build_dataset, but binned once and then read from disk to save memory."""
    paths = [CACHE / f"{features}-{percent}pct.{s}.bin" for s in ("train", "valid")]
    if not all(p.exists() for p in paths):
        for path, data in zip(
            paths, build_dataset(FEATURE_SETS[features], percent), strict=True
        ):
            path.unlink(missing_ok=True)
            data.save_binary(path)
    params = {"feature_pre_filter": False, "verbosity": -1}
    train = lgb.Dataset(str(paths[0]), params=params).construct()
    valid = lgb.Dataset(str(paths[1]), reference=train, params=params).construct()
    return train, valid


def finished():
    path = CACHE / "results.csv"
    return {r[0] for r in csv.reader(path.open())} if path.exists() else set()


def baseline():
    """MAE of B1, with history as of each week, on the validation rows."""
    rows = pd.DataFrame(read(training_weeks()[-VALIDATION_WEEKS:]), columns=COLUMNS)
    b1 = rows["trip_median"].fillna(rows["line_median"]).fillna(0)
    return float((rows["delay"] - b1).abs().astype("float64").mean())


def run(name, data, **changes):
    """Train one variant, save it and append its result to results.csv."""
    check_disk()
    train, valid = data
    started = time.perf_counter()
    model = lgb.train(
        PARAMS | {"feature_pre_filter": False} | changes,
        train,
        num_boost_round=MAX_ROUNDS,
        valid_sets=[valid],
        callbacks=[lgb.early_stopping(EARLY_STOPPING, verbose=False)],
    )
    mae = model.best_score["valid_0"]["l1"]
    model.save_model(CACHE / f"{name}.txt")
    row = [name, train.num_data(), model.best_iteration, round(mae, 3)]
    row.append(round((time.perf_counter() - started) / 60, 1))
    with (CACHE / "results.csv").open("a", newline="") as file:
        csv.writer(file).writerow(row)
    print(*row, flush=True)
    return mae


FEATURE_SETS = {
    "v1": FEATURES,
    "weekday": FEATURES + WEEKDAY,
    "trend": FEATURES + TREND,
    "both": FEATURES + WEEKDAY + TREND,
}


def main():
    parser = argparse.ArgumentParser(prog="model.tune")
    parser.add_argument("--features", choices=FEATURE_SETS, default="both")
    parser.add_argument("--percent", type=int, default=SAMPLE_PERCENT)
    parser.add_argument(
        "variants",
        nargs="*",
        metavar="LEAVES,RATE,MIN_DATA",
        help="without any, only cache the rows and print B1",
    )
    args = parser.parse_args()
    load_dotenv()
    cache_weeks(os.environ["DATABASE_URL"])
    print(f"B1 validation MAE: {baseline():.3f}", flush=True)
    if not args.variants:
        return
    data = dataset(args.features, args.percent)
    for variant in args.variants:
        leaves, rate, min_data = variant.split(",")
        name = f"{args.features}-{args.percent}pct-{leaves}-{rate}-{min_data}"
        if name in finished():
            continue
        run(
            name,
            data,
            num_leaves=int(leaves),
            learning_rate=float(rate),
            min_data_in_leaf=int(min_data),
        )


if __name__ == "__main__":
    main()
