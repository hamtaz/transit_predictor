import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

DB = Path(__file__).parent.parent / "db"

load_dotenv()


@pytest.fixture
def conn():
    """Connection to the test database with empty tables; rolled back afterwards."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        assert not os.environ.get("CI"), "TEST_DATABASE_URL must be set in CI"
        pytest.skip("TEST_DATABASE_URL not set")
    with psycopg.connect(url) as conn:
        assert conn.info.dbname.endswith("_test"), (
            "refusing to run against a non-test database"
        )
        try:
            for script in [
                DB / "schema.sql",
                *sorted((DB / "migrations").glob("*.sql")),
            ]:
                conn.execute(script.read_text(encoding="utf-8"))
            conn.execute(
                "TRUNCATE stop_calls, planned_calls, hist_trip, hist_line, predictions,"
                " stops, last_stop_predictions"
            )
            yield conn
        finally:
            conn.rollback()
