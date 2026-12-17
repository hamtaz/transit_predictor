from typing import NamedTuple

from importer.daily_file import read_rows

KEYS = ["service_date", "service_journey_id", "stop_sequence"]
MERGED = ["line_ref", "quay_id", "aimed_arrival", "aimed_departure", "cancelled"]
ACTUALS = ["actual_arrival", "actual_departure"]
COLUMNS = [*KEYS, *MERGED, *ACTUALS, "estimated"]

HAS_ACTUAL = "({0}.actual_arrival IS NOT NULL OR {0}.actual_departure IS NOT NULL)"
NEW_ACTUAL = HAS_ACTUAL.format("EXCLUDED")
OLD_ACTUAL = HAS_ACTUAL.format("stop_calls")
KEEP_MEASURED = (
    f"{OLD_ACTUAL} AND stop_calls.estimated IS NOT TRUE AND EXCLUDED.estimated IS TRUE"
)
REPLACE_ESTIMATE = (
    f"{NEW_ACTUAL} AND EXCLUDED.estimated IS NOT TRUE AND stop_calls.estimated IS TRUE"
)


def _merge(column):
    return f"{column} = COALESCE(EXCLUDED.{column}, stop_calls.{column})"


def _merge_actual(column):
    return f"""{column} = CASE
        WHEN {KEEP_MEASURED} THEN stop_calls.{column}
        WHEN {REPLACE_ESTIMATE} THEN EXCLUDED.{column}
        ELSE COALESCE(EXCLUDED.{column}, stop_calls.{column})
    END"""


# Upsert rules: see ADR-0006. xmax = 0 only for newly inserted rows.
UPSERT = f"""
WITH upserted AS (
    INSERT INTO stop_calls ({", ".join(COLUMNS)})
    SELECT {", ".join(COLUMNS)} FROM import_rows
    ON CONFLICT ({", ".join(KEYS)}) DO UPDATE SET
    {", ".join(map(_merge, MERGED))},
    {", ".join(map(_merge_actual, ACTUALS))},
    estimated = CASE
        WHEN NOT {NEW_ACTUAL} OR ({KEEP_MEASURED}) THEN stop_calls.estimated
        ELSE EXCLUDED.estimated IS TRUE
    END,
    last_updated = now()
    RETURNING xmax = 0 AS inserted
)
SELECT count(*) FILTER (WHERE inserted), count(*) FILTER (WHERE NOT inserted) FROM upserted
"""

# QA1b: every actual time present in the file must be stored unchanged.
INTEGRITY = f"""
SELECT count(*), count(*) FILTER (
    WHERE (f.actual_arrival IS NULL OR f.actual_arrival = s.actual_arrival)
      AND (f.actual_departure IS NULL OR f.actual_departure = s.actual_departure)
      AND s.service_date IS NOT NULL
      AND s.estimated IS NOT TRUE
)
FROM import_rows f LEFT JOIN stop_calls s USING ({", ".join(KEYS)})
WHERE {HAS_ACTUAL.format("f")} AND f.estimated IS NOT TRUE
"""


class Result(NamedTuple):
    read: int
    inserted: int
    updated: int
    measured: int
    matched: int


def import_file(conn, path):
    """Upsert one daily file into stop_calls, all or nothing."""
    read = 0
    with conn.transaction(), conn.cursor() as cur:
        # The copied primary key rejects files with duplicate calls.
        cur.execute("CREATE TEMP TABLE import_rows (LIKE stop_calls INCLUDING ALL)")
        with cur.copy(f"COPY import_rows ({', '.join(COLUMNS)}) FROM STDIN") as copy:
            for row in read_rows(path):
                copy.write_row([row[c] for c in COLUMNS])
                read += 1
        cur.execute("ANALYZE import_rows")
        inserted, updated = cur.execute(UPSERT).fetchone()
        measured, matched = cur.execute(INTEGRITY).fetchone()
        cur.execute("DROP TABLE import_rows")
    return Result(read, inserted, updated, measured, matched)
