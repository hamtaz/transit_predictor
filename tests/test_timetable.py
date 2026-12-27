import zipfile
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from importer import timetable
from importer.timetable import (
    download,
    import_timetable,
    municipalities,
    service_dates,
    to_timestamp,
    window,
)

DAY = date(2026, 12, 28)  # a Monday
FEED = {
    "routes.txt": "route_id,route_short_name\nAKT:Line:1,M1\nAKT:Line:2,2\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,"
    "platform_code\n"
    "Q1,Lund torv,58.1,8.0,,S1,A\nQ2,UiA,58.2,8.1,,,\nS1,Lund torv,58.1,8.0,1,,\n",
    "trips.txt": "route_id,trip_id,service_id,direction_id,trip_headsign\n"
    "AKT:Line:1,T1,S1,0,UiA\nAKT:Line:2,T2,S2,,\n",
    "stop_times.txt": "trip_id,stop_id,arrival_time,departure_time,stop_sequence,"
    "stop_headsign,pickup_type,drop_off_type\n"
    "T1,Q1,23:50:00,23:50:00,1,,,1\nT1,Q2,25:10:00,25:11:00,2,UiA via Lund,1,\n"
    "T2,Q1,08:00:00,08:00:00,1,,,\n",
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
        "UiA",
        "UiA via Lund",
        "M1",
        False,
        True,
    )
    assert before[0][-5:] == ("UiA", None, "M1", True, False)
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


def test_municipalities(tmp_path):
    path = tmp_path / "register.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "stops.xml",
            """<PublicationDelivery xmlns="http://www.netex.org.uk/netex">
            <TopographicPlace id="T1"><Descriptor><Name>Grimstad</Name></Descriptor>
            </TopographicPlace>
            <StopPlace id="S1"><Name>UiA</Name><TopographicPlaceRef ref="T1"/></StopPlace>
            <StopPlace id="S2"><Name>No ref</Name></StopPlace>
            <StopPlace id="S3"><Name>Unknown</Name><TopographicPlaceRef ref="T9"/>
            </StopPlace></PublicationDelivery>""",
        )
    assert municipalities(path) == {"S1": "Grimstad"}


def test_municipalities_are_kept_when_the_register_is_missing(conn, feed):
    import_timetable(conn, feed(), window(DAY, 1), {"S1": "Kristiansand"})
    import_timetable(conn, feed(), window(DAY, 1))
    query = "SELECT municipality FROM stops WHERE quay_id = 'Q1'"
    assert conn.execute(query).fetchone()[0] == "Kristiansand"


def test_stops_are_replaced_and_hold_only_quays(conn, feed):
    import_timetable(conn, feed(), window(DAY, 1), {"S1": "Kristiansand"})
    stops = "SELECT * FROM stops ORDER BY quay_id"
    assert conn.execute(stops).fetchall() == [
        ("Q1", "Lund torv", "S1", 58.1, 8.0, "A", "Kristiansand"),
        ("Q2", "UiA", None, 58.2, 8.1, None, None),
    ]
    trimmed = "\n".join(FEED["stops.txt"].splitlines()[:2])
    import_timetable(conn, feed(**{"stops.txt": trimmed}), window(DAY, 1))
    assert [r[0] for r in conn.execute(stops)] == ["Q1"]
