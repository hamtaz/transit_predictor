from contextlib import contextmanager
from datetime import date, timedelta
from io import BytesIO

import pandas as pd

from evaluation.baselines import DAY_TYPE, DELAY, MEASURED, PERIODS
from model.holidays import HOLIDAYS

FIRST_WEEK = date(2026, 1, 5)
SPLIT = PERIODS["test_start"]
HISTORY_DAYS = 28
SAMPLE_PERCENT = 20

CATEGORICAL = ["line_ref", "quay_id"]
FEATURES = [
    "trip_median",
    "trip_p10",
    "trip_p90",
    "trip_count",
    "line_median",
    "line_count",
    "hour",
    "minute_of_day",
    "weekday",
    "stop_sequence",
    "holiday",
    *CATEGORICAL,
]

# The 4 MB default makes every week a scan of the whole stop_calls table.
WORK_MEM = "SET LOCAL work_mem = '128MB'"

HOUR = "extract(hour FROM aimed_departure AT TIME ZONE 'Europe/Oslo')::int"

# One statement, so a week is stored in both tables or in neither.
HISTORY = f"""
WITH calls AS MATERIALIZED (
    SELECT service_journey_id, line_ref, quay_id, {DAY_TYPE} AS day_type,
        {HOUR} AS hour, {DELAY} AS delay
    FROM stop_calls
    WHERE service_date BETWEEN %(first)s AND %(last)s AND {MEASURED}
),
trip AS (
    INSERT INTO hist_trip
    SELECT %(as_of)s, service_journey_id, quay_id, day_type, p[2], p[1], p[3], n
    FROM (
        SELECT service_journey_id, quay_id, day_type, count(*) AS n,
            percentile_cont(ARRAY[0.1, 0.5, 0.9]) WITHIN GROUP (ORDER BY delay) AS p
        FROM calls GROUP BY service_journey_id, quay_id, day_type
    ) t
)
INSERT INTO hist_line
SELECT %(as_of)s, line_ref, quay_id, hour, day_type,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY delay), count(*)
FROM calls GROUP BY line_ref, quay_id, hour, day_type
"""

# Stable 0-99 number per call, so that a sample is repeatable.
BUCKET = """abs(mod(hashtextextended(
    concat_ws('|', service_date, service_journey_id, stop_sequence), 0), 100))"""

CALL_COLUMNS = f"""service_date, service_journey_id, line_ref, quay_id, stop_sequence,
        {DAY_TYPE} AS day_type, {HOUR} AS hour,
        {HOUR} * 60 + extract(minute FROM aimed_departure)::int AS minute_of_day,
        extract(isodow FROM service_date)::int - 1 AS weekday,
        (service_date = ANY(%(holidays)s::date[]))::int AS holiday"""

CALLS = f"""
    SELECT {CALL_COLUMNS}, {DELAY} AS delay, {BUCKET} AS bucket
    FROM stop_calls
    WHERE service_date BETWEEN %(first)s AND %(last)s AND {MEASURED}
        AND {BUCKET} < %(percent)s
"""

# Without each trip's last stop: nothing departs there, and training has none either.
PLANNED_CALLS = f"""
    SELECT {CALL_COLUMNS}, NULL AS delay, NULL AS bucket
    FROM (
        SELECT *, max(stop_sequence) OVER (
            PARTITION BY service_date, service_journey_id) AS last_stop
        FROM planned_calls
        WHERE service_date BETWEEN %(first)s AND %(last)s
    ) p
    WHERE stop_sequence < last_stop AND aimed_departure IS NOT NULL
"""

HISTORY_JOINS = """
    LEFT JOIN (SELECT * FROM hist_trip WHERE as_of = %(as_of)s) t
        USING (service_journey_id, quay_id, day_type)
    LEFT JOIN (SELECT * FROM hist_line WHERE as_of = %(as_of)s) l
        USING (line_ref, quay_id, hour, day_type)
"""

ROWS = f"""
COPY (
    WITH calls AS ({CALLS})
    SELECT delay, {", ".join(FEATURES)} FROM calls {HISTORY_JOINS}
) TO STDOUT (FORMAT csv, HEADER)
"""


def training_weeks():
    """Every Monday from FIRST_WEEK up to, but not including, the split."""
    count = (SPLIT - FIRST_WEEK).days // 7
    return [FIRST_WEEK + timedelta(weeks=n) for n in range(count)]


def history_window(as_of):
    """First and last service date that history as of a date may use."""
    return as_of - timedelta(days=HISTORY_DAYS), as_of - timedelta(days=1)


def missing_history(conn):
    """Return the as-of dates that are not computed yet."""
    done = {d for (d,) in conn.execute("SELECT DISTINCT as_of FROM hist_line")}
    return [d for d in [*training_weeks(), SPLIT] if d not in done]


def clear_history(conn):
    conn.execute("TRUNCATE hist_trip, hist_line")


def build_history(conn, as_of):
    first, last = history_window(as_of)
    conn.execute(WORK_MEM)
    conn.execute(HISTORY, {"as_of": as_of, "first": first, "last": last})


@contextmanager
def temporary_history(conn, as_of):
    """History as of a date in temporary tables that hide the stored ones."""
    for table in ("hist_trip", "hist_line"):
        conn.execute(f"CREATE TEMP TABLE {table} (LIKE {table})")
    build_history(conn, as_of)
    conn.execute("ANALYZE pg_temp.hist_trip, pg_temp.hist_line")
    yield
    conn.execute("DROP TABLE pg_temp.hist_trip, pg_temp.hist_line")


def categories(conn):
    """Known lines and quays; every history window ends before the split."""
    return {
        c: [
            v
            for (v,) in conn.execute(
                f"SELECT DISTINCT {c} FROM hist_line WHERE {c} IS NOT NULL ORDER BY 1"
            )
        ]
        for c in CATEGORICAL
    }


def load_rows(conn, as_of, last, known, percent=100):
    """Measured departures from as_of to last, with history as of as_of."""
    params = {
        "as_of": as_of,
        "first": as_of,
        "last": last,
        "percent": percent,
        "holidays": HOLIDAYS,
    }
    conn.execute(WORK_MEM)
    with conn.cursor() as cur, cur.copy(ROWS, params) as copy:
        data = BytesIO(b"".join(copy))
    numeric = {c: "float32" for c in ["delay", *FEATURES] if c not in CATEGORICAL}
    rows = pd.read_csv(
        data,
        dtype=numeric | dict.fromkeys(CATEGORICAL, "category"),
        keep_default_na=False,
        na_values=[""],
    )
    for c, values in known.items():
        rows[c] = rows[c].cat.set_categories(values)  # unseen values become NULL
    return rows
