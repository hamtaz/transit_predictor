import os
from datetime import UTC, date, datetime, time, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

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
    }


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


def test_every_endpoint_is_get_and_documented():
    paths = app.openapi()["paths"]
    assert set(paths) == {"/health", "/stops", "/departures"}
    for path in paths.values():
        assert list(path) == ["get"]
        assert path["get"]["responses"]["200"]["content"]["application/json"]["schema"]
