"""Read-only API for predicted departures (ADR-0010, ADR-0013)."""

import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, StringConstraints

from api.connections import (
    FIRST_RIDES,
    MAX_WAIT,
    SECOND_RIDES,
    SHARED_STOPS,
    with_shared_stop,
    with_walk,
)
from importer.timetable import OSLO

DAYS_AHEAD = 7
STALE_AFTER = timedelta(days=2)
History = Literal["this trip's history", "similar trips", "no history"]
HISTORY = {1: "this trip's history", 2: "similar trips", 3: "no history"}

log = logging.getLogger("api")

load_dotenv()
app = FastAPI(
    title="Transit Delay Predictor",
    description="Predicted delays for AKT buses in Agder, up to 7 days ahead.",
)


class Health(BaseModel):
    status: Literal["ok", "stale"] = Field(
        description="stale if the last import or the newest prediction is more than"
        " 2 days old, or missing"
    )
    last_imported_date: date | None = Field(
        description="Newest service date in history"
    )
    predictions_created_at: datetime | None
    model_version: str | None
    planned_from: date | None = Field(description="First date in the planned timetable")
    planned_to: date | None = Field(description="Last date in the planned timetable")
    predicted_to: date | None = Field(description="Last date with predictions")


class Stop(BaseModel):
    quay_id: str = Field(examples=["NSR:Quay:101501"])
    name: str
    departures_today: int
    towards: list[str] = Field(
        description="Up to 3 most common headsigns today, most common first"
    )


class Departure(BaseModel):
    line: str = Field(description="Line number shown to passengers", examples=["M1"])
    headsign: str | None
    planned_departure: datetime
    predicted_departure: datetime
    predicted_delay_s: int = Field(
        description="Seconds after the planned time; negative means early"
    )
    history: History = Field(description="What the prediction is based on")


class Departures(BaseModel):
    quay_id: str
    name: str
    service_date: date = Field(
        description="Trips that start before midnight keep this date after midnight"
    )
    departures: list[Departure]


def get_today():
    return datetime.now(OSLO).date()


def get_conn():
    with psycopg.connect(
        os.environ["DATABASE_URL"],
        autocommit=True,
        connect_timeout=5,
        options="-c default_transaction_read_only=on -c TimeZone=Europe/Oslo"
        " -c statement_timeout=5000",
    ) as conn:
        yield conn


@app.exception_handler(psycopg.OperationalError)
def database_error(request, error):
    log.error("%s: %s: %s", request.url.path, type(error).__name__, error)
    timeout = isinstance(error, psycopg.errors.QueryCanceled)
    detail = "the query took too long" if timeout else "the database is unavailable"
    return JSONResponse({"detail": detail}, status_code=503)


Today = Annotated[date, Depends(get_today)]
Conn = Annotated[psycopg.Connection, Depends(get_conn)]
# PostgreSQL text cannot hold NUL
Text = Annotated[str, StringConstraints(max_length=100, pattern=r"^[^\x00]*$")]


def query(conn, sql, params=None):
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


@app.get("/health")
def health(conn: Conn, today: Today) -> Health:
    """How fresh the data behind the predictions is."""
    [row] = query(
        conn,
        """
        SELECT (SELECT max(service_date) FROM stop_calls) AS last_imported_date,
            p.created_at AS predictions_created_at, p.model_version,
            (SELECT min(service_date) FROM planned_calls) AS planned_from,
            (SELECT max(service_date) FROM planned_calls) AS planned_to,
            (SELECT max(service_date) FROM predictions) AS predicted_to
        FROM (SELECT) one
        LEFT JOIN (
            SELECT created_at, model_version FROM predictions
            ORDER BY created_at DESC LIMIT 1
        ) p ON true
        """,
    )
    last = row["last_imported_date"]
    created = row["predictions_created_at"]
    fresh = (
        last is not None
        and today - last <= STALE_AFTER
        and created is not None
        and datetime.now(OSLO) - created <= STALE_AFTER
    )
    return Health(status="ok" if fresh else "stale", **row)


@app.get("/stops")
def stops(
    conn: Conn,
    today: Today,
    q: Annotated[Text, Query(min_length=1, description="Part of the stop's name")],
) -> list[Stop]:
    """Up to 20 stops whose name contains the text, those with most departures first."""
    return query(
        conn,
        """
        WITH today AS MATERIALIZED (
            SELECT p.quay_id, coalesce(c.stop_headsign, c.trip_headsign) AS headsign
            FROM predictions p
            JOIN stops USING (quay_id)
            LEFT JOIN planned_calls c
                USING (service_date, service_journey_id, stop_sequence)
            WHERE service_date = %(today)s
                AND strpos(lower(stop_name), lower(%(q)s)) > 0
        ),
        found AS MATERIALIZED (
            SELECT quay_id, stop_name AS name, coalesce(n, 0) AS departures_today
            FROM stops
            LEFT JOIN (SELECT quay_id, count(*) AS n FROM today GROUP BY quay_id) t
                USING (quay_id)
            WHERE strpos(lower(stop_name), lower(%(q)s)) > 0
            ORDER BY departures_today DESC, name, quay_id
            LIMIT 20
        )
        SELECT quay_id, name, departures_today,
            ARRAY(
                SELECT headsign FROM today
                WHERE today.quay_id = found.quay_id AND headsign IS NOT NULL
                GROUP BY headsign ORDER BY count(*) DESC, headsign LIMIT 3
            ) AS towards
        FROM found
        ORDER BY departures_today DESC, name, quay_id
        """,
        {"q": q, "today": today},
    )


@app.get(
    "/departures",
    responses={404: {"description": "Unknown quay"}},
)
def departures(
    conn: Conn,
    today: Today,
    quay_id: Annotated[Text, Query(examples=["NSR:Quay:101501"])],
    service_date: Annotated[
        date, Query(alias="date", description="From today to today + 7")
    ],
) -> Departures:
    """Departures from one stop on one date, by planned time, with predicted delay."""
    last = today + timedelta(days=DAYS_AHEAD)
    if not today <= service_date <= last:
        raise HTTPException(422, f"date must be from {today} to {last}")
    stop = query(conn, "SELECT stop_name FROM stops WHERE quay_id = %s", (quay_id,))
    if not stop:
        raise HTTPException(404, f"unknown quay: {quay_id}")
    rows = query(
        conn,
        """
        SELECT coalesce(c.line_number, p.line_ref) AS line,
            coalesce(c.stop_headsign, c.trip_headsign) AS headsign,
            p.aimed_departure AS planned_departure, p.predicted_departure,
            p.predicted_delay_s, p.history_level
        FROM predictions p
        LEFT JOIN planned_calls c
            USING (service_date, service_journey_id, stop_sequence)
        WHERE service_date = %s AND p.quay_id = %s
        ORDER BY p.aimed_departure, line, service_journey_id
        """,
        (service_date, quay_id),
    )
    return Departures(
        quay_id=quay_id,
        name=stop[0]["stop_name"],
        service_date=service_date,
        departures=[
            Departure(history=HISTORY[row.pop("history_level")], **row) for row in rows
        ],
    )


class Platform(BaseModel):
    quay_id: str
    code: str | None = Field(description="Letter on the sign, if there is one")
    lat: float | None
    lon: float | None


class Place(BaseModel):
    place_id: str = Field(examples=["NSR:StopPlace:23776"])
    name: str
    label: str = Field(
        description="The name, with the municipality if several stops share it",
        examples=["Universitetet (Kristiansand)"],
    )
    platforms: list[Platform]


class NearbyPlace(Place):
    distance_m: int


class Trip(BaseModel):
    line: str
    headsign: str | None
    from_quay_id: str
    to_quay_id: str
    from_platform: str | None
    to_platform: str | None
    planned_departure: datetime
    departure_delay_s: int
    planned_arrival: datetime
    arrival_delay_s: int
    history: History


class Trips(BaseModel):
    from_name: str
    to_name: str
    trips: list[Trip]


class Ride(Trip):
    from_name: str
    to_name: str
    from_lat: float | None
    from_lon: float | None
    to_lat: float | None
    to_lon: float | None


class Connection(BaseModel):
    first: Ride
    second: Ride
    walk_m: int = Field(description="Walk between the buses; 0 at a shared stop")


class Arrival(BaseModel):
    line: str
    headsign: str | None
    planned: datetime
    predicted_delay_s: int
    call: Literal["starts here", "ends here", "passes"]
    history: History


class PlatformArrivals(Platform):
    arrivals: list[Arrival]


class Arrivals(BaseModel):
    name: str
    platforms: list[PlatformArrivals]


StopId = Annotated[
    Text, Query(description="A place_id for the whole stop, or a quay_id")
]
StartTime = Annotated[
    datetime,
    Query(alias="time", description="Local time, e.g. 2026-12-28T14:30"),
]

PLATFORMS = """
    SELECT s.quay_id, s.platform_code AS code, s.stop_name AS name,
        s.lat, s.lon,
        coalesce(s.parent_station, s.quay_id) AS place_id
    FROM stops s
"""


# For a query with a row "found" that has the name of a stop.
SAME_NAME = """(
            SELECT count(DISTINCT coalesce(parent_station, quay_id))
            FROM stops WHERE stop_name = found.name
        ) AS same_name"""


def start_of_search(time, today):
    """The time in Oslo; 422 outside the days that have predictions."""
    last = today + timedelta(days=DAYS_AHEAD)
    try:
        time = time.astimezone(OSLO) if time.tzinfo else time.replace(tzinfo=OSLO)
        valid = today <= time.date() <= last
    except OverflowError:
        valid = False
    if not valid:
        raise HTTPException(422, f"time must be from {today} to {last}")
    return time


def platforms_of(conn, stop_id):
    rows = query(
        conn,
        PLATFORMS
        + "WHERE s.quay_id = %(id)s OR s.parent_station = %(id)s"
        + " ORDER BY code NULLS LAST, s.quay_id",
        {"id": stop_id},
    )
    if not rows:
        raise HTTPException(404, f"unknown stop: {stop_id}")
    return rows


def two_stops(conn, origin, destination):
    from_rows, to_rows = platforms_of(conn, origin), platforms_of(conn, destination)
    if from_rows[0]["place_id"] == to_rows[0]["place_id"]:
        raise HTTPException(422, "from and to are the same stop")
    return from_rows, to_rows


def search_window(start):
    """Calls in the 24 hours from start; night trips belong to the date before."""
    return {
        "start": start,
        "end": start + timedelta(days=1),
        "first_date": start.date() - timedelta(days=1),
        "last_date": start.date() + timedelta(days=1),
    }


def place_label(row):
    """The name, with the municipality if other stops have the same name."""
    if row["same_name"] == 1 or not row["municipality"]:
        return row["name"]
    return f"{row['name']} ({row['municipality']})"


def group_places(rows, model):
    """One model per place_id, with its platforms, in the order of the rows."""
    result = {}
    for row in rows:
        if row["place_id"] not in result:
            result[row["place_id"]] = model(**row, label=place_label(row), platforms=[])
        result[row["place_id"]].platforms.append(Platform(**row))
    return list(result.values())


@app.get("/places")
def places(
    conn: Conn,
    today: Today,
    q: Annotated[Text, Query(min_length=1, description="Part of the stop's name")],
) -> list[Place]:
    """Up to 10 whole stops with their platforms: best name match, then busiest."""
    rows = query(
        conn,
        f"""
        WITH matching AS (
            SELECT coalesce(parent_station, quay_id) AS place_id, quay_id, stop_name,
                municipality
            FROM stops WHERE strpos(lower(stop_name), lower(%(q)s)) > 0
        ),
        found AS MATERIALIZED (
            SELECT place_id, min(stop_name) AS name, min(municipality) AS municipality,
                strpos(lower(min(stop_name)), lower(%(q)s)) > 1 AS inside,
                coalesce(sum(n), 0) AS departures
            FROM matching
            LEFT JOIN (
                SELECT quay_id, count(*) AS n FROM predictions
                WHERE service_date = %(today)s GROUP BY quay_id
            ) p USING (quay_id)
            GROUP BY place_id
            ORDER BY inside, departures DESC, name, place_id LIMIT 10
        )
        SELECT p.*, municipality, {SAME_NAME}
        FROM found
        JOIN ({PLATFORMS}) p USING (place_id)
        ORDER BY inside, departures DESC, found.name, place_id,
            code NULLS LAST, quay_id
        """,
        {"q": q, "today": today},
    )
    return group_places(rows, Place)


@app.get("/nearby")
def nearby(
    conn: Conn,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> list[NearbyPlace]:
    """The 5 nearest stops within 5 km, nearest first."""
    rows = query(
        conn,
        f"""
        WITH distances AS (
            SELECT coalesce(parent_station, quay_id) AS place_id, stop_name,
                municipality,
                -- Flat-earth distance, accurate enough over a few kilometres
                111320 * sqrt(
                    (lat - %(lat)s) ^ 2
                    + ((lon - %(lon)s) * cos(radians(%(lat)s))) ^ 2
                ) AS distance
            FROM stops WHERE lat IS NOT NULL AND lon IS NOT NULL
        ),
        found AS MATERIALIZED (
            SELECT place_id, min(stop_name) AS name, min(municipality) AS municipality,
                round(min(distance))::int AS distance_m
            FROM distances WHERE distance <= 5000
            GROUP BY place_id ORDER BY distance_m, place_id LIMIT 5
        )
        SELECT p.*, municipality, distance_m, {SAME_NAME}
        FROM found
        JOIN ({PLATFORMS}) p USING (place_id)
        ORDER BY distance_m, place_id, code NULLS LAST, quay_id
        """,
        {"lat": lat, "lon": lon},
    )
    return group_places(rows, NearbyPlace)


@app.get("/trips", responses={404: {"description": "Unknown stop"}})
def trips(
    conn: Conn,
    today: Today,
    origin: Annotated[StopId, Query(alias="from")],
    destination: Annotated[StopId, Query(alias="to")],
    time: StartTime,
) -> Trips:
    """Direct buses between two stops that leave in the 24 hours from the given time.

    With a whole stop, each bus is listed with the platforms it really uses.
    """
    start = start_of_search(time, today)
    from_rows, to_rows = two_stops(conn, origin, destination)
    rows = query(
        conn,
        """
        WITH calls AS (
            SELECT service_date, service_journey_id, stop_sequence,
                quay_id = ANY(%(from)s) AS is_from
            FROM planned_calls
            WHERE service_date BETWEEN %(first_date)s AND %(last_date)s
                AND ((quay_id = ANY(%(from)s) AND boarding IS NOT FALSE)
                    OR (quay_id = ANY(%(to)s) AND alighting IS NOT FALSE))
        ),
        -- The last platform to get on and the first to get off, also on loops
        pairs AS (
            SELECT *, lead(is_from) OVER trip AS next_is_from,
                lead(stop_sequence) OVER trip AS to_sequence
            FROM calls
            WINDOW trip AS (
                PARTITION BY service_date, service_journey_id ORDER BY stop_sequence)
        )
        SELECT coalesce(o.line_number, o.line_ref) AS line,
            coalesce(o.stop_headsign, o.trip_headsign) AS headsign,
            o.quay_id AS from_quay_id, d.quay_id AS to_quay_id,
            so.platform_code AS from_platform, sd.platform_code AS to_platform,
            o.aimed_departure AS planned_departure,
            po.predicted_delay_s AS departure_delay_s,
            d.aimed_arrival AS planned_arrival,
            coalesce(pd.predicted_delay_s, l.predicted_delay_s) AS arrival_delay_s,
            po.history_level
        FROM pairs
        JOIN planned_calls o USING (service_date, service_journey_id, stop_sequence)
        JOIN predictions po USING (service_date, service_journey_id, stop_sequence)
        JOIN planned_calls d ON d.service_date = pairs.service_date
            AND d.service_journey_id = pairs.service_journey_id
            AND d.stop_sequence = to_sequence
        LEFT JOIN predictions pd ON pd.service_date = d.service_date
            AND pd.service_journey_id = d.service_journey_id
            AND pd.stop_sequence = d.stop_sequence
        LEFT JOIN last_stop_predictions l ON l.service_date = d.service_date
            AND l.service_journey_id = d.service_journey_id
            AND l.stop_sequence = d.stop_sequence
        JOIN stops so ON so.quay_id = o.quay_id
        JOIN stops sd ON sd.quay_id = d.quay_id
        WHERE is_from AND NOT next_is_from
            AND o.aimed_departure >= %(start)s AND o.aimed_departure < %(end)s
            AND coalesce(pd.predicted_delay_s, l.predicted_delay_s) IS NOT NULL
        ORDER BY o.aimed_departure, d.aimed_arrival, line, pairs.service_journey_id
        """,
        search_window(start)
        | {
            "from": [r["quay_id"] for r in from_rows],
            "to": [r["quay_id"] for r in to_rows],
        },
    )
    return Trips(
        from_name=from_rows[0]["name"],
        to_name=to_rows[0]["name"],
        trips=[Trip(history=HISTORY[r.pop("history_level")], **r) for r in rows],
    )


@app.get("/connections", responses={404: {"description": "Unknown stop"}})
def connections(
    conn: Conn,
    today: Today,
    origin: Annotated[StopId, Query(alias="from")],
    destination: Annotated[StopId, Query(alias="to")],
    time: StartTime,
) -> list[Connection]:
    """Trips with one change that leave in the 24 hours from the given time.

    The change is at the first stop the buses share, or a walk of the shortest
    distance if they share none. Predicted times decide if a bus can be caught.
    """
    start = start_of_search(time, today)
    from_rows, to_rows = two_stops(conn, origin, destination)
    params = search_window(start) | {
        "from": [r["quay_id"] for r in from_rows],
        "to": [r["quay_id"] for r in to_rows],
        "second_end": start + timedelta(days=1) + 2 * MAX_WAIT,
    }
    first = query(conn, FIRST_RIDES, params)
    params["shared"] = list({r["to_place"] for r in first})
    found = with_shared_stop(first, query(conn, SECOND_RIDES + SHARED_STOPS, params))
    if first and not found:
        found = with_walk(first, query(conn, SECOND_RIDES, params))

    def ride(row):
        return Ride(history=HISTORY[row["history_level"]], **row)

    return [
        Connection(first=ride(first), second=ride(second), walk_m=walk)
        for first, second, walk in found
    ]


@app.get("/arrivals", responses={404: {"description": "Unknown stop"}})
def arrivals(conn: Conn, today: Today, stop: StopId, time: StartTime) -> Arrivals:
    """Buses at a stop in the 24 hours from the given time, per platform."""
    start = start_of_search(time, today)
    platforms = platforms_of(conn, stop)
    rows = query(
        conn,
        """
        SELECT c.quay_id, coalesce(c.line_number, c.line_ref) AS line,
            coalesce(c.stop_headsign, c.trip_headsign) AS headsign,
            coalesce(c.aimed_arrival, c.aimed_departure) AS planned,
            coalesce(p.predicted_delay_s, l.predicted_delay_s) AS predicted_delay_s,
            CASE WHEN l.stop_sequence IS NOT NULL THEN 'ends here'
                WHEN c.stop_sequence = 1 THEN 'starts here'
                ELSE 'passes' END AS call,
            coalesce(p.history_level, l.history_level) AS history_level
        FROM planned_calls c
        LEFT JOIN predictions p USING (service_date, service_journey_id, stop_sequence)
        LEFT JOIN last_stop_predictions l
            USING (service_date, service_journey_id, stop_sequence)
        WHERE service_date BETWEEN %(first_date)s AND %(last_date)s
            AND c.quay_id = ANY(%(quays)s)
            AND coalesce(c.aimed_arrival, c.aimed_departure) >= %(start)s
            AND coalesce(c.aimed_arrival, c.aimed_departure) < %(end)s
            AND coalesce(p.predicted_delay_s, l.predicted_delay_s) IS NOT NULL
        ORDER BY planned, line, service_journey_id
        """,
        search_window(start) | {"quays": [p["quay_id"] for p in platforms]},
    )
    by_quay = {p["quay_id"]: [] for p in platforms}
    for row in rows:
        by_quay[row.pop("quay_id")].append(
            Arrival(history=HISTORY[row.pop("history_level")], **row)
        )
    return Arrivals(
        name=platforms[0]["name"],
        platforms=[
            PlatformArrivals(arrivals=by_quay[p["quay_id"]], **p) for p in platforms
        ],
    )


class Page(StaticFiles):
    """Makes browsers check for a new version, so an update is visible at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Last, because "/" would otherwise hide the routes above.
app.mount("/", Page(directory=Path(__file__).parent / "static", html=True))
