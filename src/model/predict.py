"""Predict delays for the planned departures of today and the next days."""

import argparse
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import lightgbm as lgb
import numpy as np
import psycopg
from dotenv import load_dotenv

from evaluation.baselines import DAY_TYPE, DELAY, MEASURED
from importer.timetable import OSLO, window
from model.features import PLANNED_CALLS, history_window, temporary_history
from model.tune import KEYS, load_frame

VERSION = "v2"
MIN_TRIP_DAYS = 3

STORE = f"""
WITH own_trip AS (
    SELECT service_journey_id, quay_id, {DAY_TYPE} AS day_type
    FROM stop_calls
    WHERE service_date BETWEEN %(first)s AND %(last)s AND {MEASURED}
    GROUP BY 1, 2, 3
    HAVING count(DISTINCT service_date) >= %(min_days)s
)
INSERT INTO predictions (service_date, service_journey_id, stop_sequence,
    quay_id, line_ref, aimed_departure, predicted_delay_s,
    predicted_departure, model_version, history_level)
SELECT service_date, p.service_journey_id, stop_sequence,
    p.quay_id, line_ref, aimed_departure, delay,
    aimed_departure + delay * interval '1 second', %(version)s,
    CASE WHEN o.day_type IS NOT NULL THEN 1 ELSE history_level END
FROM (SELECT *, {DAY_TYPE} AS day_type FROM planned_calls) p
JOIN scored USING (service_date, service_journey_id, stop_sequence)
LEFT JOIN own_trip o ON o.service_journey_id = p.service_journey_id
    AND o.quay_id = p.quay_id AND o.day_type = p.day_type
"""

# How much delay buses on a line usually gain or lose before each last stop.
STORE_LAST_STOPS = f"""
WITH final_stretch AS (
    SELECT line_ref, quay_id,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY arrival - delay) AS change
    FROM (
        SELECT service_date, service_journey_id, stop_sequence - 1 AS stop_sequence,
            line_ref, quay_id,
            extract(epoch FROM actual_arrival - aimed_arrival) AS arrival
        FROM stop_calls
        WHERE service_date BETWEEN %(first)s AND %(last)s
            AND aimed_departure IS NULL AND actual_arrival IS NOT NULL
            AND estimated IS NOT TRUE AND cancelled IS NOT TRUE
    ) l
    JOIN (
        SELECT service_date, service_journey_id, stop_sequence, {DELAY} AS delay
        FROM stop_calls
        WHERE service_date BETWEEN %(first)s AND %(last)s AND {MEASURED}
    ) b USING (service_date, service_journey_id, stop_sequence)
    WHERE abs(arrival) <= 7200
    GROUP BY line_ref, quay_id
),
last_stop AS (
    SELECT DISTINCT ON (service_date, service_journey_id) *
    FROM planned_calls WHERE service_date = ANY(%(days)s)
    ORDER BY service_date, service_journey_id, stop_sequence DESC
),
stop_before AS (
    SELECT DISTINCT ON (service_date, service_journey_id)
        service_date, service_journey_id, predicted_delay_s, history_level
    FROM predictions WHERE service_date = ANY(%(days)s)
    ORDER BY service_date, service_journey_id, stop_sequence DESC
)
INSERT INTO last_stop_predictions
SELECT service_date, service_journey_id, stop_sequence,
    round(predicted_delay_s + coalesce(change, 0)), history_level
FROM last_stop
JOIN stop_before USING (service_date, service_journey_id)
LEFT JOIN final_stretch USING (line_ref, quay_id)
"""

log = logging.getLogger("model.predict")


def predict(conn, model, known, days, version=VERSION):
    """Replace the predictions for the given days, all or nothing; return rows per day."""
    with conn.transaction():
        with temporary_history(conn, days[0]):
            rows = load_frame(conn, days[0], days[0], days[-1], known, PLANNED_CALLS)
        if rows.empty:
            raise ValueError(f"no planned departures for {days[0]}..{days[-1]}")
        last_stops = conn.execute(
            "SELECT count(DISTINCT (service_date, service_journey_id))"
            " FROM planned_calls WHERE service_date = ANY(%s)",
            (days,),
        ).fetchone()[0]
        log.info("last stops=%d (predicted from the stop before)", last_stops)
        delays = model.predict(rows[model.feature_name()])
        history = rows["trip_count"].notna() | rows["line_count"].notna()
        levels = np.where(history, 2, 3).tolist()  # STORE raises 2 to 1
        conn.execute(
            "CREATE TEMP TABLE scored (service_date date, service_journey_id text,"
            " stop_sequence integer, delay integer, history_level smallint)"
        )
        with conn.cursor().copy("COPY scored FROM STDIN") as copy:
            for *key, sequence, delay, level in zip(
                *(rows[k] for k in KEYS),
                rows["stop_sequence"],
                delays,
                levels,
                strict=True,
            ):
                copy.write_row((*key, int(sequence), round(delay), level))
        for table in ("predictions", "last_stop_predictions"):
            conn.execute(f"DELETE FROM {table} WHERE service_date = ANY(%s)", (days,))
        first, last = history_window(days[0])
        params = {
            "version": version,
            "first": first,
            "last": last,
            "min_days": MIN_TRIP_DAYS,
            "days": days,
        }
        conn.execute(STORE, params)
        conn.execute(STORE_LAST_STOPS, params)
        conn.execute("DROP TABLE scored")
        return dict(
            conn.execute(
                "SELECT service_date, count(*) FROM predictions"
                " WHERE service_date = ANY(%s) GROUP BY service_date",
                (days,),
            ).fetchall()
        )


def main():
    parser = argparse.ArgumentParser(prog="model.predict")
    parser.add_argument("--days", type=int, default=7, help="days ahead of today")
    args = parser.parse_args()
    if args.days < 0:
        parser.error("--days must not be negative")
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    started = time.perf_counter()
    days = window(datetime.now(OSLO).date(), args.days)
    model_dir = Path(os.environ.get("MODEL_DIR", "data/models"))
    model = lgb.Booster(model_file=model_dir / f"model_{VERSION}.txt")
    known = json.loads(
        (model_dir / f"model_{VERSION}_categories.json").read_text(encoding="utf-8")
    )
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        latest = conn.execute(
            "SELECT max(service_date) FROM stop_calls WHERE service_date < %s",
            (days[0],),
        ).fetchone()[0]
        if latest != days[0] - timedelta(days=1):
            log.warning(
                "history is not up to date: the last imported day is %s", latest
            )
        counts = predict(conn, model, known, days)
    for day in days:
        if day not in counts:
            log.warning("no planned departures for %s", day)
        log.info("service_date=%s rows=%d", day, counts.get(day, 0))
    log.info(
        "total rows=%d seconds=%.0f",
        sum(counts.values()),
        time.perf_counter() - started,
    )


if __name__ == "__main__":
    main()
