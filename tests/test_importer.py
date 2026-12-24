import csv
import gzip
from datetime import UTC, date, datetime

import psycopg
import pytest

from importer.daily_file import map_row, parse_bool, parse_time
from importer.db import import_file

ROW = {
    "recordedAtTime": "2026-12-14 05:21:29.270796 UTC",
    "lineRef": "AKT:Line:100",
    "operatingDate": "2026-12-14",
    "serviceJourneyId": "AKT:ServiceJourney:1",
    "journeyCancellation": "false",
    "stopPointRef": "NSR:Quay:41204",
    "sequenceNr": "2",
    "stopCancellation": "false",
    "estimated": "false",
    "aimedArrivalTime": "2026-12-14 04:01:00 UTC",
    "arrivalTime": "2026-12-14 04:01:34 UTC",
    "aimedDepartureTime": "2026-12-14 04:01:00 UTC",
    "departureTime": "2026-12-14 04:02:03 UTC",
}
MEASURED = ROW
ESTIMATED = ROW | {
    "estimated": "true",
    "arrivalTime": "2026-12-14 04:09:00 UTC",
    "departureTime": "2026-12-14 04:10:00 UTC",
}
NO_TIMES = ROW | {"arrivalTime": "", "departureTime": ""}

MEASURED_ACTUALS = (
    datetime(2026, 12, 14, 4, 1, 34, tzinfo=UTC),
    datetime(2026, 12, 14, 4, 2, 3, tzinfo=UTC),
    False,
)
ESTIMATED_ACTUALS = (
    datetime(2026, 12, 14, 4, 9, tzinfo=UTC),
    datetime(2026, 12, 14, 4, 10, tzinfo=UTC),
    True,
)


@pytest.fixture
def load(conn, tmp_path):
    def _load(*rows, name="day.csv"):
        path = tmp_path / name
        opener = gzip.open if name.endswith(".gz") else open
        with opener(path, "wt", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(ROW))
            writer.writeheader()
            writer.writerows(rows)
        return import_file(conn, path)

    return _load


def actuals(conn):
    return conn.execute(
        "SELECT actual_arrival, actual_departure, estimated FROM stop_calls"
    ).fetchone()


def table(conn):
    return conn.execute(
        "SELECT service_date, service_journey_id, stop_sequence, line_ref, quay_id,"
        " aimed_arrival, actual_arrival, aimed_departure, actual_departure, cancelled, estimated"
        " FROM stop_calls ORDER BY 1, 2, 3"
    ).fetchall()


def test_parse_time():
    parsed = parse_time("2026-12-14 04:00:27 UTC")
    assert parsed == datetime(2026, 12, 14, 4, 0, 27, tzinfo=UTC)
    assert parsed.tzinfo is UTC
    assert parse_time("") is None
    with pytest.raises(ValueError):
        parse_time("2026-12-14 04:00:27")


def test_parse_bool():
    assert parse_bool("true") is True
    assert parse_bool("false") is False
    assert parse_bool("") is None


def test_map_row():
    assert map_row(ROW) == {
        "service_date": date(2026, 12, 14),
        "service_journey_id": "AKT:ServiceJourney:1",
        "stop_sequence": 2,
        "line_ref": "AKT:Line:100",
        "quay_id": "NSR:Quay:41204",
        "aimed_arrival": datetime(2026, 12, 14, 4, 1, tzinfo=UTC),
        "actual_arrival": datetime(2026, 12, 14, 4, 1, 34, tzinfo=UTC),
        "aimed_departure": datetime(2026, 12, 14, 4, 1, tzinfo=UTC),
        "actual_departure": datetime(2026, 12, 14, 4, 2, 3, tzinfo=UTC),
        "cancelled": False,
        "estimated": False,
        "recorded_at": datetime(2026, 12, 14, 5, 21, 29, 270796, tzinfo=UTC),
    }
    assert map_row(ESTIMATED)["estimated"] is True


@pytest.mark.parametrize(
    ("journey", "stop", "cancelled"),
    [
        ("false", "false", False),
        ("true", "false", True),
        ("false", "true", True),
        ("true", "true", True),
    ],
)
def test_cancelled_is_journey_or_stop(journey, stop, cancelled):
    row = ROW | {"journeyCancellation": journey, "stopCancellation": stop}
    assert map_row(row)["cancelled"] is cancelled


@pytest.mark.parametrize("flag", [False, None])
def test_measured_is_never_overwritten_by_estimated(conn, load, flag):
    load(MEASURED)
    conn.execute("UPDATE stop_calls SET estimated = %s", (flag,))
    load(ESTIMATED)
    assert actuals(conn) == (*MEASURED_ACTUALS[:2], flag)


def test_estimated_is_overwritten_by_measured(conn, load):
    load(ESTIMATED)
    load(MEASURED)
    assert actuals(conn) == MEASURED_ACTUALS


def test_nulls_never_overwrite(conn, load):
    load(MEASURED)
    before = table(conn)
    keys = ("operatingDate", "serviceJourneyId", "sequenceNr")
    load({k: v if k in keys else "" for k, v in ROW.items()})
    assert table(conn) == before


def test_measured_replaces_both_estimated_times_as_a_unit(conn, load):
    load(ESTIMATED)
    load(MEASURED | {"departureTime": ""})
    assert actuals(conn) == (MEASURED_ACTUALS[0], None, False)


def test_estimate_does_not_fill_gaps_in_measured_row(conn, load):
    load(MEASURED | {"departureTime": ""})
    load(ESTIMATED)
    assert actuals(conn) == (MEASURED_ACTUALS[0], None, False)


def test_row_without_actual_times_keeps_estimate_and_flag(conn, load):
    load(ESTIMATED)
    load(NO_TIMES)
    assert actuals(conn) == ESTIMATED_ACTUALS


def test_importing_same_file_twice_is_idempotent(conn, load):
    rows = [
        MEASURED,
        ESTIMATED | {"sequenceNr": "3"},
        NO_TIMES | {"sequenceNr": "4", "stopCancellation": "true"},
    ]
    first = load(*rows, name="day.csv.gz")
    before = table(conn)
    second = load(*rows, name="day.csv.gz")
    assert table(conn) == before
    assert (first.read, first.inserted, first.updated) == (3, 3, 0)
    assert (second.read, second.inserted, second.updated) == (3, 0, 3)
    assert (second.measured, second.matched) == (1, 1)


EARLIER = {"recordedAtTime": "2026-12-14 05:00:00.99419 UTC"}
LATER = {"recordedAtTime": "2026-12-14 06:00:00.5 UTC"}


@pytest.mark.parametrize("order", [1, -1])
def test_duplicate_in_file_measured_beats_later_not_measured(conn, load, order):
    rows = [MEASURED | EARLIER, ESTIMATED | LATER, NO_TIMES | LATER]
    result = load(*rows[::order])
    assert actuals(conn) == MEASURED_ACTUALS
    assert (result.read, result.dropped, result.inserted) == (3, 2, 1)


@pytest.mark.parametrize("order", [1, -1])
def test_duplicate_in_file_latest_recorded_wins_as_whole_row(conn, load, order):
    rows = [ESTIMATED | EARLIER, NO_TIMES | LATER]
    result = load(*rows[::order])
    assert actuals(conn) == (None, None, False)
    assert result.dropped == 1


def test_exact_duplicates_in_file_collapse(conn, load):
    result = load(MEASURED, MEASURED)
    assert actuals(conn) == MEASURED_ACTUALS
    assert (result.read, result.dropped, result.inserted) == (2, 1, 1)


def test_differing_duplicates_that_tie_fail_the_file(conn, load):
    other = MEASURED | {"arrivalTime": "2026-12-14 04:05:00 UTC"}
    with pytest.raises(psycopg.errors.UniqueViolation):
        load(MEASURED, other, ROW | {"sequenceNr": "3"})
    assert table(conn) == []
