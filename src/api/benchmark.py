"""Measure QA4 against a running API: /departures for the 20 busiest quays."""

import argparse
import os
import statistics
import time

import httpx
import psycopg
from dotenv import load_dotenv

from api.main import get_today

QUAYS = 20
ROUNDS = 50
TARGET_MS = 500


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
        quays = conn.execute(
            "SELECT quay_id, count(*) FROM predictions WHERE service_date = %s"
            " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT %s",
            (day, QUAYS),
        ).fetchall()
    times = []
    with httpx.Client(base_url=args.url, timeout=30) as client:
        for _ in range(ROUNDS):
            for quay_id, _ in quays:
                started = time.perf_counter()
                response = client.get(
                    "/departures", params={"quay_id": quay_id, "date": str(day)}
                )
                times.append((time.perf_counter() - started) * 1000)
                response.raise_for_status()
    p95 = statistics.quantiles(times, n=100)[94]
    print(
        f"date={day} quays={len(quays)} departures per quay={quays[-1][1]}..{quays[0][1]}"
    )
    print(
        f"requests={len(times)} p50={statistics.median(times):.0f} ms p95={p95:.0f} ms"
    )
    print(f"QA4 (p95 < {TARGET_MS} ms): {'met' if p95 < TARGET_MS else 'not met'}")


if __name__ == "__main__":
    main()
