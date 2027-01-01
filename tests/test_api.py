import os
from datetime import UTC, date, datetime, time, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import main
from api.main import app, get_conn, get_today

TODAY = date(2027, 1, 4)


@pytest.fixture
def client(conn):
    app.dependency_overrides = {get_conn: lambda: conn, get_today: lambda: TODAY}
    yield TestClient(app)
    app.dependency_overrides = {}


@pytest.fixture
def add(conn):
    def _add(table, **row):
        conn.execute(
            f"INSERT INTO {table} ({', '.join(row)})"
            f" VALUES ({', '.join(f'%({c})s' for c in row)})",
            row,
        )

    return _add


@pytest.fixture
def depart(add):
    """Insert a planned call with its prediction."""

    def _depart(trip, hour, delay=60, level=1, day=TODAY, quay="Q1", **planned):
        key = {"service_date": day, "service_journey_id": trip, "stop_sequence": 1}
        aimed = datetime.combine(day, time(hour), UTC)
        shared = key | {
            "quay_id": quay,
            "line_ref": "AKT:Line:1001",
            "aimed_departure": aimed,
        }
        add("planned_calls", **shared | {"line_number": "M1"} | planned)
        add(
            "predictions",
            **shared,
            predicted_delay_s=delay,
            predicted_departure=aimed + timedelta(seconds=delay),
            model_version="v2",
            history_level=level,
        )

    return _depart


@pytest.fixture
def stops(add):
    for quay, name in (("Q1", "Lund torv"), ("Q2", "Ålefjær"), ("Q3", "Lund 100%")):
        add("stops", quay_id=quay, stop_name=name)


def departures(client, quay_id="Q1", day=TODAY):
    return client.get("/departures", params={"quay_id": quay_id, "date": str(day)})


def test_departures(client, stops, depart):
    depart("T1", 9, delay=-30, level=2, trip_headsign="UiA", stop_headsign="UiA via X")
    depart("T2", 7, trip_headsign="UiA")
    depart("T3", 8, level=3)
    depart("T4", 6, quay="Q2")
    depart("T5", 6, day=TODAY + timedelta(1))
    response = departures(client)
    assert response.status_code == 200
    body = response.json()
    assert (body["quay_id"], body["name"]) == ("Q1", "Lund torv")
    assert body["service_date"] == "2027-01-04"
    rows = body["departures"]
    planned = [datetime.fromisoformat(r["planned_departure"]) for r in rows]
    assert planned == [datetime(2027, 1, 4, h, tzinfo=UTC) for h in (7, 8, 9)]
    assert [r["headsign"] for r in rows] == ["UiA", None, "UiA via X"]
    assert [r["history"] for r in rows] == [
        "this trip's history",
        "no history",
        "similar trips",
    ]
    assert (rows[2]["line"], rows[2]["predicted_delay_s"]) == ("M1", -30)
    predicted = datetime.fromisoformat(rows[2]["predicted_departure"])
    assert predicted == planned[2] - timedelta(seconds=30)


def test_a_known_quay_without_departures_is_empty(client, stops):
    response = departures(client, day=TODAY + timedelta(7))
    assert (response.status_code, response.json()["departures"]) == (200, [])


def test_unknown_quay_is_404(client, stops):
    assert departures(client, quay_id="nope").status_code == 404


@pytest.mark.parametrize(
    "day", [TODAY - timedelta(1), TODAY + timedelta(8), "tomorrow"]
)
def test_date_outside_the_window_is_422(client, stops, day):
    assert departures(client, day=day).status_code == 422


@pytest.mark.parametrize("params", [{"quay_id": "Q1"}, {"date": "2027-01-04"}])
def test_missing_parameters_are_422(client, params):
    assert client.get("/departures", params=params).status_code == 422


def test_stops(client, stops, depart):
    depart("T1", 8, quay="Q3")
    depart("T2", 9, quay="Q3")
    depart("T3", 9, day=TODAY + timedelta(1))  # not today
    response = client.get("/stops", params={"q": "LUND"})
    assert response.json() == [
        {
            "quay_id": "Q3",
            "name": "Lund 100%",
            "departures_today": 2,
            "towards": [],
        },
        {
            "quay_id": "Q1",
            "name": "Lund torv",
            "departures_today": 0,
            "towards": [],
        },
    ]


def test_stops_towards_the_3_most_common_headsigns_today(client, stops, depart):
    signs = ["UiA", "Kjos", "Kjos", "Kjos", "Vennesla", "Vennesla", "Aust"]
    for n, sign in enumerate(signs):
        depart(f"T{n}", 8, trip_headsign=sign)
    depart("T8", 8, trip_headsign="UiA", stop_headsign="UiA via X")
    for n in range(4):  # tomorrow does not count
        depart(f"N{n}", 8, day=TODAY + timedelta(1), trip_headsign="Tomorrow")
    [stop] = client.get("/stops", params={"q": "torv"}).json()
    assert stop["departures_today"] == 8
    assert stop["towards"] == ["Kjos", "Vennesla", "Aust"]


@pytest.mark.parametrize(
    ("q", "quays"), [("åle", ["Q2"]), ("%", ["Q3"]), ("_", []), ("oslo", [])]
)
def test_stops_match_literally_and_ignore_case(client, stops, q, quays):
    response = client.get("/stops", params={"q": q})
    assert [s["quay_id"] for s in response.json()] == quays


def test_stops_returns_at_most_20(client, add):
    for n in range(25):
        add("stops", quay_id=f"Q{n}", stop_name="Lund")
    assert len(client.get("/stops", params={"q": "lund"}).json()) == 20


def test_stops_needs_a_text(client):
    assert client.get("/stops", params={"q": ""}).status_code == 422


@pytest.mark.parametrize(("age", "status"), [(1, "ok"), (2, "ok"), (3, "stale")])
def test_health(client, add, depart, age, status):
    last = TODAY - timedelta(age)
    add("stop_calls", service_date=last, service_journey_id="T1", stop_sequence=1)
    depart("T1", 8)
    depart("T1", 8, day=TODAY + timedelta(7))
    body = client.get("/health").json()
    assert body.pop("predictions_created_at")
    assert body == {
        "status": status,
        "last_imported_date": str(last),
        "model_version": "v2",
        "planned_from": "2027-01-04",
        "planned_to": "2027-01-11",
        "predicted_to": "2027-01-11",
    }


@pytest.mark.parametrize(("hours", "status"), [(47, "ok"), (49, "stale")])
def test_health_is_stale_when_the_predictions_are_old(
    client, conn, add, depart, hours, status
):
    add("stop_calls", service_date=TODAY, service_journey_id="T1", stop_sequence=1)
    depart("T1", 8)
    conn.execute(
        "UPDATE predictions SET created_at = clock_timestamp() - %s",
        (timedelta(hours=hours),),
    )
    assert client.get("/health").json()["status"] == status


def test_health_is_stale_without_predictions(client, add):
    add("stop_calls", service_date=TODAY, service_journey_id="T1", stop_sequence=1)
    body = client.get("/health").json()
    assert (body["status"], body["predicted_to"]) == ("stale", None)


def test_health_is_stale_for_an_empty_database(client):
    body = client.get("/health").json()
    assert body["status"] == "stale"
    assert body["last_imported_date"] is None


def test_the_api_connection_cannot_write(conn, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    connections = get_conn()
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        next(connections).execute("CREATE TABLE not_allowed (id integer)")
    connections.close()


def test_an_unreachable_database_is_503(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:hidden@127.0.0.1:1/nope")
    response = TestClient(app).get("/health")
    assert response.status_code == 503
    assert response.json() == {"detail": "the database is unavailable"}


def test_a_slow_query_is_503(client, conn, monkeypatch):
    conn.execute("SET statement_timeout = 50")
    monkeypatch.setattr(
        main, "query", lambda conn, *_: conn.execute("SELECT pg_sleep(5)")
    )
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"detail": "the query took too long"}


def test_the_api_connection_has_timeouts(conn, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    connections = get_conn()
    connection = next(connections)
    assert connection.execute("SHOW statement_timeout").fetchone() == ("5s",)
    assert connection.info.get_parameters()["connect_timeout"] == "5"
    connections.close()


TEXT_PARAMETERS = [
    ("/stops", "q"),
    ("/places", "q"),
    ("/departures", "quay_id"),
    ("/trips", "from"),
    ("/trips", "to"),
    ("/connections", "from"),
    ("/connections", "to"),
    ("/arrivals", "stop"),
]


@pytest.mark.parametrize(("path", "name"), TEXT_PARAMETERS)
def test_long_texts_and_nul_are_422(client, torv, path, name):
    valid = {
        "/stops": {},
        "/places": {},
        "/departures": {"date": "2027-01-04"},
        "/trips": {"from": "G", "to": "K", "time": "2027-01-04T00:00"},
        "/connections": {"from": "G", "to": "K", "time": "2027-01-04T00:00"},
        "/arrivals": {"time": "2027-01-04T00:00"},
    }[path]

    def status(text):
        return client.get(path, params=valid | {name: text}).status_code

    assert status("a" * 100) in (200, 404)
    assert status("a" * 101) == 422
    assert status("a\x00b") == 422


@pytest.mark.parametrize("path", ["/trips", "/connections", "/arrivals"])
@pytest.mark.parametrize(
    "at", ["9999-12-31T23:59:59-12:00", "0001-01-01T00:00:00+14:00"]
)
def test_a_time_that_overflows_is_422(client, torv, path, at):
    stops = {"stop": "G"} if path == "/arrivals" else {"from": "G", "to": "K"}
    response = client.get(path, params=stops | {"time": at})
    assert response.status_code == 422
    assert response.json() == {"detail": "time must be from 2027-01-04 to 2027-01-11"}


def test_every_endpoint_is_get_and_documented():
    paths = app.openapi()["paths"]
    assert set(paths) == {
        "/health",
        "/stops",
        "/departures",
        "/places",
        "/trips",
        "/arrivals",
        "/nearby",
        "/connections",
    }
    for path in paths.values():
        assert list(path) == ["get"]
        assert path["get"]["responses"]["200"]["content"]["application/json"]["schema"]


def test_the_page_is_served_with_its_files(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "<title>Agder bus delays</title>" in page.text
    assert page.headers["cache-control"] == "no-cache"
    for file in (
        "fonts/overpass.woff2",
        "vendor/leaflet/leaflet.js",
        "vendor/leaflet/leaflet.css",
    ):
        assert client.get(f"/{file}").status_code == 200
    for file, kind in (("style.css", "css"), ("app.js", "javascript")):
        assert f'"{file}"' in page.text
        response = client.get(f"/{file}")
        assert response.status_code == 200
        assert kind in response.headers["content-type"]


def test_the_page_does_not_hide_the_api(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/health").json()["status"] == "stale"
    assert client.get("/nope").status_code == 404


@pytest.fixture
def torv(add):
    """Lund torv with platforms A and B, and three stops with one platform."""
    for quay, code in (("QA", "A"), ("QB", "B")):
        add(
            "stops",
            lat=58.1,
            lon=8.0,
            quay_id=quay,
            stop_name="Lund torv",
            parent_station="LT",
            platform_code=code,
        )
    for quay, name in (("G", "Grimstad"), ("K", "Kristiansand"), ("E", "Lunde")):
        add("stops", quay_id=quay, stop_name=name, parent_station=f"P{quay}")


@pytest.fixture
def run(add):
    """Insert a trip: (quay, minutes after start) per stop, delays 60, 61, ..."""

    def _run(trip, hour, calls, day=TODAY, line="100", closed=()):
        start = datetime.combine(day, time(), UTC) + timedelta(hours=hour)
        for n, (quay, minutes) in enumerate(calls, 1):
            aimed = start + timedelta(minutes=minutes)
            key = {"service_date": day, "service_journey_id": trip, "stop_sequence": n}
            add(
                "planned_calls",
                **key,
                quay_id=quay,
                line_number=line,
                trip_headsign=calls[-1][0],
                aimed_arrival=aimed,
                aimed_departure=aimed,
                boarding=n < len(calls) and quay not in closed,
                alighting=n > 1 and quay not in closed,
            )
            delay = {"predicted_delay_s": 59 + n, "history_level": 1}
            if n == len(calls):
                add("last_stop_predictions", **key, **delay)
            else:
                add(
                    "predictions",
                    **key,
                    **delay,
                    quay_id=quay,
                    aimed_departure=aimed,
                    predicted_departure=aimed,
                    model_version="v2",
                )

    return _run


def trips(client, origin, destination, at="2027-01-04T00:00"):
    params = {"from": origin, "to": destination, "time": at}
    return client.get("/trips", params=params)


def test_places_have_their_platforms(client, torv, run):
    run("T1", 8, [("QA", 0), ("K", 10)])
    body = client.get("/places", params={"q": "lund"}).json()
    assert [p["name"] for p in body] == ["Lund torv", "Lunde"]
    assert body[0] == {
        "place_id": "LT",
        "name": "Lund torv",
        "label": "Lund torv",
        "platforms": [
            {"quay_id": "QA", "code": "A", "lat": 58.1, "lon": 8.0},
            {"quay_id": "QB", "code": "B", "lat": 58.1, "lon": 8.0},
        ],
    }


def test_stops_with_the_same_name_get_their_municipality(client, add):
    for n, (name, town) in enumerate(
        (
            ("UiA", "Grimstad"),
            ("UiA", "Kristiansand"),
            ("Foss", "Lindesnes"),
            ("Foss", "Lindesnes"),
            ("Foss", None),
            ("Odden", "Grimstad"),
        )
    ):
        add(
            "stops",
            quay_id=f"Q{n}",
            parent_station=f"S{n}",
            stop_name=name,
            municipality=town,
        )

    def labels(q):
        places = client.get("/places", params={"q": q}).json()
        return {p["place_id"]: p["label"] for p in places}

    assert labels("uia") == {"S0": "UiA (Grimstad)", "S1": "UiA (Kristiansand)"}
    assert labels("foss") == {
        "S2": "Foss (Lindesnes)",
        "S3": "Foss (Lindesnes)",
        "S4": "Foss",
    }
    assert labels("odden") == {"S5": "Odden"}


def test_nearby_stops_are_sorted_by_distance(client, add):
    for quay, lat in (("far", 58.13), ("near", 58.101), ("too far", 58.2)):
        add("stops", quay_id=quay, stop_name=quay, lat=lat, lon=8.0)
    body = client.get("/nearby", params={"lat": 58.1, "lon": 8.0}).json()
    assert [(p["label"], p["distance_m"]) for p in body] == [
        ("near", 111),
        ("far", 3340),
    ]
    assert client.get("/nearby", params={"lat": 91, "lon": 8}).status_code == 422


def test_a_whole_stop_uses_the_platform_on_the_right_side(client, torv, run):
    run("west", 8, [("G", 0), ("QB", 40), ("K", 50)])
    run("east", 9, [("K", 0), ("QA", 10), ("G", 50)])
    [west] = trips(client, "PG", "LT").json()["trips"]
    assert (west["from_platform"], west["to_platform"]) == (None, "B")
    assert (west["from_quay_id"], west["to_quay_id"]) == ("G", "QB")
    [east] = trips(client, "LT", "PG").json()["trips"]
    assert east["from_platform"] == "A"
    assert trips(client, "PG", "QA").json()["trips"] == []


def test_trip_has_departure_and_arrival_delay_also_at_the_last_stop(client, torv, run):
    run("T1", 8, [("G", 0), ("QB", 40), ("K", 50)])
    body = trips(client, "G", "PK").json()
    assert (body["from_name"], body["to_name"]) == ("Grimstad", "Kristiansand")
    [trip] = body["trips"]
    assert (trip["departure_delay_s"], trip["arrival_delay_s"]) == (60, 62)
    leaves = datetime.fromisoformat(trip["planned_departure"])
    arrives = datetime.fromisoformat(trip["planned_arrival"])
    assert arrives - leaves == timedelta(minutes=50)
    [middle] = trips(client, "G", "QB").json()["trips"]
    assert middle["arrival_delay_s"] == 61


def test_a_trip_that_uses_two_platforms_is_listed_once(client, torv, run):
    run("T1", 8, [("G", 0), ("QA", 40), ("QB", 42), ("K", 50)])
    [there] = trips(client, "PG", "LT").json()["trips"]
    assert there["to_platform"] == "A"  # first place to get off
    [onwards] = trips(client, "LT", "PK").json()["trips"]
    assert onwards["from_platform"] == "B"  # last place to get on


def test_trips_without_boarding_or_alighting_are_left_out(client, torv, run):
    run("T1", 8, [("G", 0), ("QB", 40), ("K", 50)], closed=["QB"])
    assert trips(client, "PG", "LT").json()["trips"] == []
    assert trips(client, "LT", "PK").json()["trips"] == []
    assert len(trips(client, "PG", "PK").json()["trips"]) == 1


def test_trips_cover_24_hours_by_planned_departure(client, torv, run):
    calls = [("G", 0), ("K", 50)]
    run("night", 24.5, calls, day=TODAY - timedelta(1))  # 01:30 in Oslo
    run("before", 6.9, calls)
    run("second", 9, calls)
    run("first", 7, calls)  # 08:00 in Oslo
    run("tomorrow", 6.9, calls, day=TODAY + timedelta(1))
    run("too late", 7, calls, day=TODAY + timedelta(1))
    body = trips(client, "G", "K", "2027-01-04T08:00").json()["trips"]
    hours = [datetime.fromisoformat(t["planned_departure"]) for t in body]
    assert hours == [
        datetime(2027, 1, 4, 7, tzinfo=UTC),
        datetime(2027, 1, 4, 9, tzinfo=UTC),
        datetime(2027, 1, 5, 6, 54, tzinfo=UTC),
    ]
    assert len(trips(client, "G", "K", "2027-01-04T01:00").json()["trips"]) == 4


def test_trips_errors(client, torv):
    assert trips(client, "nope", "K").status_code == 404
    assert trips(client, "QA", "QB").status_code == 422  # the same stop
    assert trips(client, "G", "K", "2027-01-03T23:59").status_code == 422
    assert trips(client, "G", "K", "2027-01-12T00:00").status_code == 422
    assert trips(client, "G", "K", "soon").status_code == 422


def test_arrivals_per_platform(client, torv, run):
    run("T1", 8, [("G", 0), ("QB", 40), ("K", 50)])
    run("T2", 9, [("K", 0), ("QA", 10)])
    run("T3", 10, [("QA", 0), ("K", 10)])
    params = {"stop": "LT", "time": "2027-01-04T00:00"}
    body = client.get("/arrivals", params=params).json()
    assert body["name"] == "Lund torv"
    a, b = body["platforms"]
    assert (a["code"], b["code"]) == ("A", "B")
    assert (a["lat"], a["lon"]) == (58.1, 8.0)
    assert [(x["call"], x["predicted_delay_s"]) for x in a["arrivals"]] == [
        ("ends here", 61),
        ("starts here", 60),
    ]
    assert [x["call"] for x in b["arrivals"]] == ["passes"]
    one = client.get("/arrivals", params=params | {"stop": "QB"}).json()
    assert [p["code"] for p in one["platforms"]] == ["B"]
    late = client.get("/arrivals", params=params | {"time": "2027-01-04T10:30"}).json()
    assert [len(p["arrivals"]) for p in late["platforms"]] == [1, 0]


def test_arrivals_errors(client, torv):
    for stop, at, status in (
        ("nope", "2027-01-04T00:00", 404),
        ("QA", "2027-01-12T00:00", 422),
    ):
        response = client.get("/arrivals", params={"stop": stop, "time": at})
        assert response.status_code == status


def connections(client, origin, destination, at="2027-01-04T00:00"):
    params = {"from": origin, "to": destination, "time": at}
    return client.get("/connections", params=params)


def summary(response):
    return [
        (c["first"]["line"], c["first"]["to_name"], c["second"]["line"], c["walk_m"])
        for c in response.json()
    ]


def test_change_at_the_first_shared_stop(client, torv, run):
    add_stop = [("K", 0), ("QA", 10), ("E", 30)]
    run("T1", 8, [("G", 0), ("K", 40), ("QB", 50)], line="100")
    run("T2", 8.8, add_stop, line="15")  # K at 08:48, Lund torv at 08:58
    response = connections(client, "PG", "PE")
    assert summary(response) == [("100", "Kristiansand", "15", 0)]
    [connection] = response.json()
    assert connection["first"]["from_name"] == "Grimstad"
    assert connection["second"]["to_name"] == "Lunde"
    assert connection["second"]["arrival_delay_s"] == 62


def test_change_later_when_the_first_shared_stop_is_too_tight(client, torv, run):
    run("T1", 8, [("G", 0), ("K", 40), ("QB", 41)], line="100")
    run("T2", 8, [("K", 42), ("QA", 60), ("E", 80)], line="15")  # 2 min at K
    assert summary(connections(client, "PG", "PE")) == [("100", "Lund torv", "15", 0)]


def test_a_second_bus_that_left_or_is_too_far_off_is_not_used(client, torv, run):
    run("T1", 8, [("G", 0), ("K", 40)])
    run("left", 8, [("K", 40), ("E", 60)])
    run("late", 11, [("K", 0), ("E", 20)])  # more than 2 h later
    assert connections(client, "PG", "PE").json() == []


def test_a_bus_within_the_limit_is_not_hidden_by_a_faster_one_after_it(
    client, torv, run
):
    run("T1", 8, [("G", 0), ("K", 40)], line="1")
    run("slow", 9, [("K", 0), ("E", 180)], line="2")
    run("fast", 11, [("K", 0), ("E", 20)], line="3")  # more than 2 h later
    assert summary(connections(client, "PG", "PE")) == [("1", "Kristiansand", "2", 0)]


def test_only_the_last_useful_first_bus_is_listed(client, torv, run):
    run("early", 7, [("G", 0), ("K", 40)], line="1")
    run("later", 7.5, [("G", 0), ("K", 40)], line="2")
    run("T3", 8.5, [("K", 0), ("E", 20)], line="3")
    assert summary(connections(client, "PG", "PE")) == [("2", "Kristiansand", "3", 0)]


@pytest.fixture
def two_sides(add):
    """Stops W1 and W2 are 334 m from each other, and W3 is 111 m from W1."""
    for quay, lat in (("W1", 58.1), ("W2", 58.103), ("W3", 58.101)):
        add("stops", quay_id=quay, stop_name=quay, lat=lat, lon=8.0)


def test_walk_the_shortest_distance_without_a_shared_stop(client, torv, run, two_sides):
    run("T1", 8, [("G", 0), ("W1", 40)], line="100")
    run("near", 9, [("W3", 0), ("E", 30)], line="15")
    run("far", 8.9, [("W2", 0), ("E", 10)], line="16")  # arrives first
    assert summary(connections(client, "PG", "PE")) == [("100", "W1", "15", 145)]


def test_no_walk_when_there_is_a_shared_stop(client, torv, run, two_sides):
    run("T1", 8, [("G", 0), ("W1", 40), ("K", 60)], line="100")
    run("walk", 9, [("W3", 0), ("E", 10)], line="15")
    run("shared", 9.5, [("K", 0), ("E", 30)], line="16")
    assert summary(connections(client, "PG", "PE")) == [
        ("100", "Kristiansand", "16", 0)
    ]


def test_connections_errors(client, torv):
    assert connections(client, "nope", "K").status_code == 404
    assert connections(client, "QA", "QB").status_code == 422
    assert connections(client, "G", "K", "2027-01-12T00:00").status_code == 422
