"""Delete old timetable and prediction rows. The history in stop_calls is kept."""

import logging
import os
from datetime import datetime, timedelta

import psycopg
from dotenv import load_dotenv

from importer.timetable import OSLO

KEEP_DAYS = 30
TABLES = ["planned_calls", "predictions", "last_stop_predictions"]

log = logging.getLogger("pipeline.cleanup")


def cleanup(conn, today):
    """Delete rows with a service date more than KEEP_DAYS ago; return rows per table."""
    oldest = today - timedelta(days=KEEP_DAYS)
    with conn.transaction():
        return {
            table: conn.execute(
                f"DELETE FROM {table} WHERE service_date < %s", (oldest,)
            ).rowcount
            for table in TABLES
        }


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        for table, rows in cleanup(conn, datetime.now(OSLO).date()).items():
            log.info("table=%s deleted=%d", table, rows)


if __name__ == "__main__":
    main()
