MERGED = [
    "line_ref", "quay_id",
    "aimed_arrival", "actual_arrival",
    "aimed_departure", "actual_departure",
    "cancelled",
]
KEYS = ["service_date", "service_journey_id", "stop_sequence"]
COLUMNS = KEYS + MERGED

UPSERT = f"""
INSERT INTO stop_calls ({", ".join(COLUMNS)}, last_updated)
VALUES ({", ".join(f"%({c})s" for c in COLUMNS)}, now())
ON CONFLICT ({", ".join(KEYS)}) DO UPDATE SET
    {", ".join(f"{c} = COALESCE(EXCLUDED.{c}, stop_calls.{c})" for c in MERGED)},
    last_updated = now()
"""


def upsert(conn, rows):
    """Merge rows into stop_calls; caller commits."""
    with conn.cursor() as cur:
        cur.executemany(UPSERT, rows)
    return len(rows)
