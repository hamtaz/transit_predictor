import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector.siri import parse

FIXTURE = Path(__file__).parent / "fixtures" / "et_sample.xml"
SCHEMA = Path(__file__).parent.parent / "db" / "schema.sql"
CET = timezone(timedelta(hours=1))


def test_parse_recorded_and_estimated_calls():
    journeys, rows = parse(FIXTURE.read_bytes())
    assert journeys == 2
    assert len(rows) == 3

    first, second, cancelled = rows
    assert first["service_date"] == date(2026, 12, 13)
    assert first["service_journey_id"] == "AKT:ServiceJourney:1"
    assert first["line_ref"] == "AKT:Line:1010"
    assert first["stop_sequence"] == 1
    assert first["quay_id"] == "NSR:Quay:41562"
    assert first["aimed_arrival"] is None
    assert first["actual_departure"] == datetime(2026, 12, 13, 14, 1, 30, tzinfo=CET)
    assert first["cancelled"] is None

    assert second["stop_sequence"] == 2
    assert second["aimed_arrival"] == datetime(2026, 12, 13, 14, 30, tzinfo=CET)
    assert second["actual_arrival"] is None

    assert cancelled["cancelled"] is True


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_upsert_nulls_never_overwrite():
    import psycopg
    from collector.db import upsert

    _, rows = parse(FIXTURE.read_bytes())
    row = rows[0]
    with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn:
        try:
            conn.execute(SCHEMA.read_text())
            upsert(conn, [row])
            later = dict(row, actual_departure=None, quay_id=None, cancelled=True)
            upsert(conn, [later])
            got = conn.execute(
                "SELECT actual_departure, quay_id, cancelled FROM stop_calls"
                " WHERE service_date = %s AND service_journey_id = %s AND stop_sequence = %s",
                (row["service_date"], row["service_journey_id"], row["stop_sequence"]),
            ).fetchone()
            assert got == (row["actual_departure"], "NSR:Quay:41562", True)
        finally:
            conn.rollback()
