"""Measure QA4 against a running API: /arrivals, /trips and /connections."""

import argparse
import os
import statistics
import time

import httpx
import psycopg
from dotenv import load_dotenv

from api.main import get_today

SEARCHES = 20
ROUNDS = 50
TARGET_MS = 500


def busiest_stops(conn, day):
    """Whole stops with departures on a date, those with most departures first."""
    return [
        stop
        for (stop,) in conn.execute(
            "SELECT coalesce(parent_station, quay_id)"
            " FROM predictions JOIN stops USING (quay_id) WHERE service_date = %s"
            " GROUP BY 1 ORDER BY count(*) DESC, 1",
            (day,),
        )
    ]


def pairs(client, stops, at):
    """For each of the busiest stops, the busiest stop with and without a direct bus."""
    direct, indirect = [], []
    for origin in stops[:SEARCHES]:
        found = {}
        for destination in stops:
            if destination != origin:
                params = {"from": origin, "to": destination, "time": at}
                response = client.get("/trips", params=params).raise_for_status()
                found.setdefault(bool(response.json()["trips"]), params)
            if len(found) == 2:
                break
        direct.append(found[True])
        indirect.append(found[False])
    return direct, indirect


def measure(client, path, searches):
    times = []
    results = 0
    for n in range(ROUNDS):
        for params in searches:
            started = time.perf_counter()
            response = client.get(path, params=params)
            times.append((time.perf_counter() - started) * 1000)
            response.raise_for_status()
            if n == 0:
                results += bool(response.json())
    p95 = statistics.quantiles(times, n=100)[94]
    print(
        f"{path}: requests={len(times)} searches with results={results}/{len(searches)}"
        f" p50={statistics.median(times):.0f} ms p95={p95:.0f} ms"
        f" max={max(times):.0f} ms,"
        f" QA4 (p95 < {TARGET_MS} ms) {'met' if p95 < TARGET_MS else 'not met'}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(prog="api.benchmark")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        day = conn.execute(
            "SELECT service_date FROM predictions WHERE service_date >= %s"
            " GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1",
            (get_today(),),
        ).fetchone()[0]
        stops = busiest_stops(conn, day)
    at = f"{day}T00:00"
    print(f"date={day}")
    with httpx.Client(base_url=args.url, timeout=30) as client:
        direct, indirect = pairs(client, stops, at)
        arrivals = [{"stop": stop, "time": at} for stop in stops[:SEARCHES]]
        measure(client, "/arrivals", arrivals)
        measure(client, "/trips", direct)
        measure(client, "/connections", indirect)


if __name__ == "__main__":
    main()
