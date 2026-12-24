from datetime import UTC, date, datetime, time, timedelta

import pytest

from evaluation.baselines import DAY_TYPE, evaluate, report

HISTORY = date(2026, 11, 16)  # a Monday in the B1 history
TEST = date(2026, 11, 23)  # a Monday, first test day


@pytest.fixture
def add(conn):
    """Insert one departure with the given delay in seconds."""

    def _add(day, delay, trip="T1", quay="Q1", line="L1", hour=8, **changes):
        aimed = datetime.combine(day, time(hour), UTC)
        row = {
            "service_date": day,
            "service_journey_id": trip,
            "stop_sequence": conn.execute("SELECT count(*) FROM stop_calls").fetchone()[
                0
            ],
            "line_ref": line,
            "quay_id": quay,
            "aimed_departure": aimed,
            "actual_departure": aimed + timedelta(seconds=delay),
            "cancelled": False,
            "estimated": False,
        } | changes
        conn.execute(
            f"INSERT INTO stop_calls ({', '.join(row)})"
            f" VALUES ({', '.join(f'%({c})s' for c in row)})",
            row,
        )

    return _add


def levels(result):
    return tuple(result[f"level{n}_rows"] for n in (1, 2, 3))


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 11, 16), "weekday"),
        (date(2026, 11, 20), "weekday"),
        (date(2026, 11, 21), "saturday"),
        (date(2026, 11, 22), "sunday"),
        (date(2025, 12, 25), "weekday"),  # public holiday on a Thursday
    ],
)
def test_day_type(conn, day, expected):
    query = f"SELECT {DAY_TYPE} FROM (SELECT %s::date AS service_date) d"
    assert conn.execute(query, (day,)).fetchone()[0] == expected


def test_level_1_wins_over_level_2(conn, add):
    for delay in (60, 120, 600):
        add(HISTORY, delay)
    add(HISTORY, 1000, trip="T2")
    add(TEST, 120)
    result = evaluate(conn)
    assert levels(result) == (1, 0, 0)
    assert result["mae_b1"] == 0  # median of T1 only
    assert result["mae_b1_mean"] == 140  # mean of T1 is 260


def test_level_2_is_used_for_unknown_trips(conn, add):
    for delay in (60, 120, 600):
        add(HISTORY, delay)
    add(TEST, 120, trip="new")
    result = evaluate(conn)
    assert levels(result) == (0, 1, 0)
    assert (result["mae_b1"], result["mae_b1_mean"]) == (0, 140)


@pytest.mark.parametrize(
    "changes",
    [{"quay": "Q2"}, {"line": "L2"}, {"hour": 9}, {"day": date(2026, 11, 28)}],
)
def test_level_3_is_zero_when_no_level_matches(conn, add, changes):
    add(HISTORY, 60)
    add(**{"day": TEST, "delay": 90, "trip": "new"} | changes)
    result = evaluate(conn)
    assert levels(result) == (0, 0, 1)
    assert result["mae_b1"] == result["mae_b1_mean"] == 90


def test_history_is_the_last_28_days_of_training(conn, add):
    add(date(2026, 10, 23), 60, trip="old", quay="Q2")  # training, before the window
    add(date(2026, 10, 26), 60)
    add(date(2026, 11, 20), 60)
    add(TEST, 60)
    add(TEST, 60, trip="old", quay="Q2")
    result = evaluate(conn)
    assert (result["train_rows"], result["history_rows"]) == (3, 2)
    assert levels(result) == (1, 0, 1)


def test_test_data_is_never_history(conn, add):
    add(TEST, 60)
    add(TEST + timedelta(days=1), 60)
    result = evaluate(conn)
    assert (result["train_rows"], result["history_rows"]) == (0, 0)
    assert levels(result) == (0, 0, 2)


def test_period_edges(conn, add):
    for day in (date(2025, 11, 30), date(2025, 12, 1), date(2026, 11, 22)):
        add(day, 0)
    for day in (TEST, date(2026, 12, 20), date(2026, 12, 21)):
        add(day, 0)
    result = evaluate(conn)
    assert (result["train_rows"], result["test_rows"]) == (2, 2)


def test_only_measured_departures_count(conn, add):
    for day in (HISTORY, TEST):
        add(day, 7200)
        add(day, -7200, estimated=None, cancelled=None)
        add(day, 7201)
        add(day, -7201)
        add(day, 0, estimated=True)
        add(day, 0, cancelled=True)
        add(day, 0, aimed_departure=None)
        add(day, 0, actual_departure=None)
    result = evaluate(conn)
    counts = [result[f"{s}_rows"] for s in ("train", "history", "test")]
    assert counts == [2, 2, 2]


def test_mae(conn, add):
    add(HISTORY, 100)
    add(TEST, 130)
    add(TEST, -50)
    result = evaluate(conn)
    assert result["mae_b0"] == 90  # (130 + 50) / 2
    assert result["mae_b1"] == 90  # (30 + 150) / 2


def test_report_is_ascii_and_rejects_an_empty_test_set(conn, add):
    with pytest.raises(ValueError, match="no measured departures"):
        report(evaluate(conn), TEST)
    add(TEST, 60)
    text = report(evaluate(conn), TEST)
    assert text.isascii()
    assert "| B0 (schedule) | 60.0 |" in text
    assert "| 3: zero | 1 | 100.0% |" in text
