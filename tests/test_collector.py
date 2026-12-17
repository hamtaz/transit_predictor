from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from collector.db import upsert
from collector.siri import parse

FIXTURE = Path(__file__).parent / "fixtures" / "et_sample.xml"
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


def test_upsert_nulls_never_overwrite(conn):
    _, rows = parse(FIXTURE.read_bytes())
    row = rows[0]
    upsert(conn, [row])
    later = dict(row, actual_departure=None, quay_id=None, cancelled=True)
    upsert(conn, [later])
    got = conn.execute(
        "SELECT actual_departure, quay_id, cancelled FROM stop_calls"
        " WHERE service_date = %s AND service_journey_id = %s AND stop_sequence = %s",
        (row["service_date"], row["service_journey_id"], row["stop_sequence"]),
    ).fetchone()
    assert got == (row["actual_departure"], "NSR:Quay:41562", True)
