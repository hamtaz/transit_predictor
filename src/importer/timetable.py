import argparse
import csv
import io
import logging
import os
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import requests
from dotenv import load_dotenv

FILE = "rb_akt-aggregated-gtfs.zip"
URL = f"https://storage.googleapis.com/marduk-production/outbound/gtfs/{FILE}"
STOPS_URL = (
    "https://storage.googleapis.com/marduk-production/tiamat/42_Agder_latest.zip"
)
NETEX = "{http://www.netex.org.uk/netex}"
OSLO = ZoneInfo("Europe/Oslo")
WEEKDAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]
COLUMNS = [
    "service_date",
    "service_journey_id",
    "stop_sequence",
    "quay_id",
    "line_ref",
    "direction_id",
    "aimed_arrival",
    "aimed_departure",
    "trip_headsign",
    "stop_headsign",
    "line_number",
    "boarding",
    "alighting",
]

log = logging.getLogger("importer.timetable")


def download(raw_dir, today, url=URL):
    """Fetch today's file unless it exists: Entur asks for at most one download per 24 h."""
    path = raw_dir / "gtfs" / today.isoformat() / url.rsplit("/", 1)[1]
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    part = path.with_name(path.name + ".part")
    part.write_bytes(response.content)
    part.replace(path)
    return path


def to_timestamp(day, value):
    """GTFS times count from noon minus 12 h, which is not midnight when the clocks change."""
    if not value:
        return None
    hours, minutes, seconds = map(int, value.split(":"))
    noon = datetime.combine(day, time(12), OSLO).astimezone(UTC)
    return noon + timedelta(hours=hours - 12, minutes=minutes, seconds=seconds)


def read_table(feed, name):
    with feed.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig", newline=""))


def service_dates(feed, days):
    """Map each service_id to the days it runs."""
    services = defaultdict(set)
    by_key = {f"{d:%Y%m%d}": d for d in days}
    if "calendar.txt" in feed.namelist():
        for row in read_table(feed, "calendar.txt"):
            services[row["service_id"]] = {
                d
                for key, d in by_key.items()
                if row["start_date"] <= key <= row["end_date"]
                and row[WEEKDAYS[d.weekday()]] == "1"
            }
    for row in read_table(feed, "calendar_dates.txt"):
        if day := by_key.get(row["date"]):
            if row["exception_type"] == "1":
                services[row["service_id"]].add(day)
            elif row["exception_type"] == "2":
                services[row["service_id"]].discard(day)
    return services


def planned_rows(feed, days):
    """Yield one row per day, trip and stop, in COLUMNS order."""
    services = service_dates(feed, days)
    trips = {
        row["trip_id"]: row
        for row in read_table(feed, "trips.txt")
        if services.get(row["service_id"])
    }
    line_numbers = {
        row["route_id"]: row["route_short_name"]
        for row in read_table(feed, "routes.txt")
    }
    for call in read_table(feed, "stop_times.txt"):
        if trip := trips.get(call["trip_id"]):
            for day in services[trip["service_id"]]:
                yield (
                    day,
                    call["trip_id"],
                    int(call["stop_sequence"]),
                    call["stop_id"] or None,
                    trip["route_id"] or None,
                    trip.get("direction_id") or None,
                    to_timestamp(day, call["arrival_time"]),
                    to_timestamp(day, call["departure_time"]),
                    trip.get("trip_headsign") or None,
                    call.get("stop_headsign") or None,
                    line_numbers.get(trip["route_id"]) or None,
                    call.get("pickup_type") != "1",
                    call.get("drop_off_type") != "1",
                )


def municipalities(path):
    """Map each stop place in Entur's stop register to the name of its municipality."""
    names, places = {}, {}
    with zipfile.ZipFile(path) as register, register.open(register.namelist()[0]) as f:
        for _, item in ET.iterparse(f):
            if item.tag == NETEX + "TopographicPlace":
                names[item.get("id")] = item.findtext(f"{NETEX}Descriptor/{NETEX}Name")
            elif item.tag == NETEX + "StopPlace":
                ref = item.find(NETEX + "TopographicPlaceRef")
                if ref is not None:
                    places[item.get("id")] = ref.get("ref")
            else:
                continue
            item.clear()
    return {place: names[ref] for place, ref in places.items() if names.get(ref)}


def quays(feed, towns):
    """Yield the quays of stops.txt, without the stop places they belong to."""
    for row in read_table(feed, "stops.txt"):
        if row.get("location_type") in (None, "", "0"):
            yield (
                row["stop_id"],
                row["stop_name"],
                row.get("parent_station") or None,
                row["stop_lat"] or None,
                row["stop_lon"] or None,
                row.get("platform_code") or None,
                towns.get(row.get("parent_station")),
            )


def import_timetable(conn, path, days, towns=None):
    """Replace stops, and planned_calls for the given days, all or nothing.

    Stops keep the municipality they had if towns does not have them.
    Return planned_calls rows per day.
    """
    counts = Counter()
    with zipfile.ZipFile(path) as feed, conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM planned_calls WHERE service_date = ANY(%s)", (days,))
        with cur.copy(f"COPY planned_calls ({', '.join(COLUMNS)}) FROM STDIN") as copy:
            for row in planned_rows(feed, days):
                copy.write_row(row)
                counts[row[0]] += 1
        known = cur.execute(
            "SELECT DISTINCT parent_station, municipality FROM stops"
            " WHERE municipality IS NOT NULL"
        ).fetchall()
        cur.execute("DELETE FROM stops")
        with cur.copy("COPY stops FROM STDIN") as copy:
            for row in quays(feed, dict(known) | (towns or {})):
                copy.write_row(row)
        if not counts:
            raise ValueError(f"{path} has no trips for {days[0]}..{days[-1]}")
    return counts


def window(today, n):
    """today..today+n, both inclusive."""
    return [today + timedelta(days=i) for i in range(n + 1)]


def main():
    parser = argparse.ArgumentParser(prog="importer.timetable")
    parser.add_argument("--days", type=int, default=7, help="days ahead of today")
    args = parser.parse_args()
    if args.days < 0:
        parser.error("--days must not be negative")
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    today = datetime.now(OSLO).date()
    days = window(today, args.days)
    raw_dir = Path(os.environ.get("RAW_DIR", "data/raw"))
    path = download(raw_dir, today)
    try:
        towns = municipalities(download(raw_dir, today, STOPS_URL))
    except (requests.RequestException, zipfile.BadZipFile, ET.ParseError) as e:
        # Only names on the page depend on this, so the timetable is still imported.
        log.warning("municipalities not updated: %s: %s", type(e).__name__, e)
        towns = {}
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        counts = import_timetable(conn, path, days, towns)
    for day in days:
        log.info("service_date=%s rows=%d", day, counts[day])


if __name__ == "__main__":
    main()
