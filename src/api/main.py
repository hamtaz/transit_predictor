"""Read-only API for predicted departures (ADR-0010)."""

import os
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from importer.timetable import OSLO

DAYS_AHEAD = 7
STALE_AFTER = timedelta(days=2)
HISTORY = {1: "this trip's history", 2: "similar trips", 3: "no history"}

load_dotenv()
app = FastAPI(
    title="Transit Delay Predictor",
    description="Predicted delays for AKT buses in Agder, up to 7 days ahead.",
)


class Health(BaseModel):
    status: Literal["ok", "stale"] = Field(
        description="stale if the last import is more than 2 days old"
    )
    last_imported_date: date | None = Field(
        description="Newest service date in history"
    )
    predictions_created_at: datetime | None
    model_version: str | None
    planned_from: date | None = Field(description="First date in the planned timetable")
    planned_to: date | None = Field(description="Last date in the planned timetable")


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
    history: Literal["this trip's history", "similar trips", "no history"] = Field(
        description="What the prediction is based on"
    )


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
        options="-c default_transaction_read_only=on -c TimeZone=Europe/Oslo",
    ) as conn:
        yield conn


Today = Annotated[date, Depends(get_today)]
Conn = Annotated[psycopg.Connection, Depends(get_conn)]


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
            (SELECT max(service_date) FROM planned_calls) AS planned_to
        FROM (SELECT) one
        LEFT JOIN (
            SELECT created_at, model_version FROM predictions
            ORDER BY created_at DESC LIMIT 1
        ) p ON true
        """,
    )
    last = row["last_imported_date"]
    fresh = last is not None and today - last <= STALE_AFTER
    return Health(status="ok" if fresh else "stale", **row)


@app.get("/stops")
def stops(
    conn: Conn,
    today: Today,
    q: Annotated[str, Query(min_length=1, description="Part of the stop's name")],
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
    quay_id: Annotated[str, Query(examples=["NSR:Quay:101501"])],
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
