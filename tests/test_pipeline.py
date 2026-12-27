from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from pipeline import daily
from pipeline.cleanup import cleanup

TODAY = date(2027, 1, 31)


@pytest.mark.parametrize(
    ("codes", "expected"),
    [([0, 0, 0, 0], 0), ([1, 0, 0, 0], 1), ([0, 2, 0, 0], 1), ([1, 1, 1, 1], 1)],
)
def test_all_steps_run_and_a_failure_is_reported(monkeypatch, codes, expected):
    calls = []

    def fake_run(command, check):
        calls.append(command[2])
        return SimpleNamespace(returncode=codes[len(calls) - 1])

    monkeypatch.setattr(daily.subprocess, "run", fake_run)
    assert daily.run(daily.STEPS) == expected
    assert calls == [
        "importer.backfill",
        "importer.timetable",
        "model.predict",
        "pipeline.cleanup",
    ]


def test_cleanup_keeps_30_days_and_all_history(conn):
    limit = TODAY - timedelta(30)
    extra = {
        "stop_calls": {},
        "planned_calls": {},
        "predictions": {
            "aimed_departure": TODAY,
            "predicted_delay_s": 0,
            "predicted_departure": TODAY,
            "model_version": "v2",
        },
        "last_stop_predictions": {"predicted_delay_s": 0},
    }
    for table, columns in extra.items():
        for day in (limit - timedelta(1), limit, TODAY):
            row = {
                "service_date": day,
                "service_journey_id": "T1",
                "stop_sequence": 1,
            } | columns
            conn.execute(
                f"INSERT INTO {table} ({', '.join(row)})"
                f" VALUES ({', '.join(f'%({c})s' for c in row)})",
                row,
            )

    def days(table):
        rows = conn.execute(f"SELECT service_date FROM {table} ORDER BY 1")
        return [day for (day,) in rows]

    deleted = cleanup(conn, TODAY)
    assert deleted == dict.fromkeys(
        ("planned_calls", "predictions", "last_stop_predictions"), 1
    )
    for table in deleted:
        assert days(table) == [limit, TODAY]
    assert days("stop_calls") == [limit - timedelta(1), limit, TODAY]
