import zipfile
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from importer import timetable
from importer.timetable import (
    download,
    import_timetable,
    service_dates,
    to_timestamp,
    window,
)

DAY = date(2026, 12, 28)  # a Monday
FEED = {
    "trips.txt": "route_id,trip_id,service_id,direction_id\n"
    "AKT:Line:1,T1,S1,0\nAKT:Line:2,T2,S2,\n",
    "stop_times.txt": "trip_id,stop_id,arrival_time,departure_time,stop_sequence\n"
    "T1,Q1,23:50:00,23:50:00,1\nT1,Q2,25:10:00,25:11:00,2\nT2,Q1,08:00:00,08:00:00,1\n",
    "calendar_dates.txt": "service_id,date,exception_type\n"
    "S1,20261228,1\nS1,20261229,1\nS2,20261229,1\nS1,20270105,1\n",
}


@pytest.fixture
def feed(tmp_path):
    def _feed(**changes):
        path = tmp_path / "gtfs.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, text in (FEED | changes).items():
                z.writestr(name, text)
        return path

    return _feed


def table(conn):
    return conn.execute(
        "SELECT * FROM planned_calls ORDER BY service_date, service_journey_id, stop_sequence"
    ).fetchall()


@pytest.mark.parametrize(
    ("day", "value", "expected"),
    [
        (DAY, "08:00:00", datetime(2026, 12, 28, 7, 0, tzinfo=UTC)),
        (DAY, "25:10:00", datetime(2026, 12, 29, 0, 10, tzinfo=UTC)),
        # 2027-03-28: 02:00 CET becomes 03:00 CEST
        (date(2027, 3, 27), "25:10:00", datetime(2027, 3, 28, 0, 10, tzinfo=UTC)),
        (date(2027, 3, 28), "08:00:00", datetime(2027, 3, 28, 6, 0, tzinfo=UTC)),
        (date(2027, 3, 28), "25:10:00", datetime(2027, 3, 28, 23, 10, tzinfo=UTC)),
        (DAY, "", None),
    ],
)
def test_to_timestamp(day, value, expected):
    assert to_timestamp(day, value) == expected


def test_window_includes_both_ends():
    assert window(DAY, 7)[0] == DAY
    assert window(DAY, 7)[-1] == date(2027, 1, 4)
    assert len(window(DAY, 7)) == 8


def test_calendar_with_added_and_removed_dates(feed):
    path = feed(
        **{
            "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,"
            "saturday,sunday,start_date,end_date\nS1,1,1,1,0,0,0,0,20261229,20270131\n",
            "calendar_dates.txt": "service_id,date,exception_type\n"
            "S1,20261230,2\nS1,20270102,1\nS2,20261228,1\nS2,20270201,1\n",
        }
    )
    with zipfile.ZipFile(path) as z:
        assert service_dates(z, window(DAY, 7)) == {
            "S1": {date(2026, 12, 29), date(2027, 1, 2), date(2027, 1, 4)},
            "S2": {DAY},
        }


def test_import_and_rerun_give_the_same_table(conn, feed):
    counts = import_timetable(conn, feed(), window(DAY, 7))
    before = table(conn)
    assert counts == {DAY: 2, date(2026, 12, 29): 3}
    assert before[1] == (
        DAY,
        "T1",
        2,
        "Q2",
        "AKT:Line:1",
        0,
        datetime(2026, 12, 29, 0, 10, tzinfo=UTC),
        datetime(2026, 12, 29, 0, 11, tzinfo=UTC),
    )
    import_timetable(conn, feed(), window(DAY, 7))
    assert table(conn) == before


def test_import_replaces_only_the_window(conn, feed):
    import_timetable(conn, feed(), window(DAY, 1))
    trimmed = FEED["calendar_dates.txt"].replace("S1,20261228,1\nS1,20261229,1\n", "")
    import_timetable(
        conn, feed(**{"calendar_dates.txt": trimmed}), [date(2026, 12, 29)]
    )
    assert [r[:3] for r in table(conn)] == [
        (DAY, "T1", 1),
        (DAY, "T1", 2),
        (date(2026, 12, 29), "T2", 1),
    ]


def test_feed_without_trips_keeps_existing_rows(conn, feed):
    import_timetable(conn, feed(), window(DAY, 1))
    before = table(conn)
    empty = feed(**{"calendar_dates.txt": "service_id,date,exception_type\n"})
    with pytest.raises(ValueError, match="no trips"):
        import_timetable(conn, empty, window(DAY, 1))
    assert table(conn) == before


def test_download_happens_once_per_day(monkeypatch, tmp_path):
    calls = []

    def get(url, timeout):
        calls.append(url)
        return SimpleNamespace(content=b"zip", raise_for_status=lambda: None)

    monkeypatch.setattr(timetable.requests, "get", get)
    path = download(tmp_path, DAY)
    assert download(tmp_path, DAY) == path
    assert path.read_bytes() == b"zip"
    assert calls == [timetable.URL]
