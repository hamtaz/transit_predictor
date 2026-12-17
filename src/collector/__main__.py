import gzip
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import requests
from dotenv import load_dotenv

from collector.db import upsert
from collector.siri import parse

URL = "https://api.entur.io/realtime/v1/rest/et?datasetId=AKT"
ARCHIVE_DAYS = 7

log = logging.getLogger("collector")


def archive(archive_dir, content, now):
    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / f"et_{now:%Y%m%dT%H%M%SZ}.xml.gz").write_bytes(gzip.compress(content))
    cutoff = time.time() - ARCHIVE_DAYS * 86400
    for f in archive_dir.glob("et_*.xml.gz"):
        if f.stat().st_mtime < cutoff:
            f.unlink()


def poll(client_name, database_url, archive_dir):
    start = time.monotonic()
    journeys = rows = 0
    errors = []
    try:
        resp = requests.get(URL, headers={"ET-Client-Name": client_name}, timeout=30)
        resp.raise_for_status()
        try:
            archive(archive_dir, resp.content, datetime.now(UTC))
        except Exception as e:  # noqa: BLE001 - a failed poll must not stop the collector
            errors.append(f"archive {type(e).__name__}: {e}")
        journeys, parsed = parse(resp.content)
        with psycopg.connect(database_url) as conn:
            rows = upsert(conn, parsed)
    except Exception as e:  # noqa: BLE001 - a failed poll must not stop the collector
        errors.append(f"{type(e).__name__}: {e}")
    log.info("journeys=%d rows=%d duration=%.2fs errors=%s",
             journeys, rows, time.monotonic() - start, errors or None)


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    client_name = os.environ["ET_CLIENT_NAME"]
    database_url = os.environ["DATABASE_URL"]
    interval = int(os.environ.get("POLL_INTERVAL_SECONDS", "120"))
    archive_dir = Path(os.environ.get("ARCHIVE_DIR", "data/archive"))
    while True:
        started = time.monotonic()
        poll(client_name, database_url, archive_dir)
        time.sleep(max(0, interval - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
