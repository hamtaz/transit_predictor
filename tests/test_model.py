from datetime import UTC, date, datetime, time, timedelta

import pytest
from dateutil.easter import easter

from model.features import (
    FEATURES,
    SPLIT,
    build_history,
    categories,
    clear_history,
    history_window,
    load_rows,
    missing_history,
    training_weeks,
)
from model.holidays import HOLIDAYS

WEEK = date(2026, 6, 1)  # a Monday


@pytest.fixture
def add(conn):
    """Insert one departure with the given delay in seconds."""

    def _add(day, delay, trip="T1", hour=8, **changes):
        aimed = datetime.combine(day, time(hour), UTC)
        row = {
            "service_date": day,
            "service_journey_id": trip,
            "stop_sequence": conn.execute("SELECT count(*) FROM stop_calls").fetchone()[
                0
            ],
            "line_ref": "L1",
            "quay_id": "Q1",
            "aimed_departure": aimed,
            "actual_departure": aimed + timedelta(seconds=delay),
        } | changes
        conn.execute(
            f"INSERT INTO stop_calls ({', '.join(row)})"
            f" VALUES ({', '.join(f'%({c})s' for c in row)})",
            row,
        )

    return _add


def load(conn, percent=100):
    return load_rows(conn, WEEK, WEEK + timedelta(6), categories(conn), percent)


def test_weeks_are_mondays_before_the_split():
    weeks = training_weeks()
    assert (weeks[0], weeks[-1]) == (date(2026, 1, 5), date(2026, 11, 16))
    assert all(w.weekday() == 0 for w in [*weeks, SPLIT])


def test_history_windows_end_before_their_own_week():
    for as_of in [*training_weeks(), SPLIT]:
        first, last = history_window(as_of)
        assert last < as_of
        assert (last - first).days == 27
        assert first >= date(2025, 12, 1)
    assert history_window(SPLIT) == (date(2026, 10, 26), date(2026, 11, 22))  # as B1


def test_history_uses_only_the_28_days_before_the_week(conn, add):
    add(WEEK - timedelta(31), 5000)  # weekday just outside the window
    add(WEEK - timedelta(28), 100)
    add(WEEK - timedelta(3), 200)
    for days in (0, 1, 7):
        add(WEEK + timedelta(days), 5000)
    build_history(conn, WEEK)
    rows = load(conn)
    assert len(rows) == 2
    assert set(rows["trip_count"]) == set(rows["line_count"]) == {2}
    assert set(rows["trip_median"]) == set(rows["line_median"]) == {150}
    assert set(rows["trip_p10"]) == {110}
    assert set(rows["trip_p90"]) == {190}


def test_features_do_not_depend_on_the_own_week_or_later(conn, add):
    add(WEEK - timedelta(3), 100)
    add(WEEK, 60)
    build_history(conn, WEEK)
    before = load(conn)[FEATURES]
    clear_history(conn)
    conn.execute(
        "UPDATE stop_calls SET actual_departure = actual_departure + interval '1 hour'"
        " WHERE service_date >= %s",
        (WEEK,),
    )
    build_history(conn, WEEK)
    after = load(conn)
    assert after["delay"].tolist() == [3660]
    assert after[FEATURES].equals(before)


def test_no_feature_is_a_date_or_an_actual_time():
    assert not [f for f in FEATURES if "date" in f or "actual" in f or f == "delay"]


def test_history_as_of_another_week_is_not_used(conn, add):
    add(WEEK + timedelta(1), 100)
    add(WEEK, 60)
    build_history(conn, WEEK + timedelta(7))
    assert load(conn)["trip_count"].isna().all()


def test_unknown_trip_falls_back_to_the_line(conn, add):
    add(WEEK - timedelta(3), 100)
    add(WEEK, 60, trip="new")
    add(WEEK + timedelta(5), 60)  # Saturday, no history
    build_history(conn, WEEK)
    rows = load(conn).sort_values("weekday")
    assert rows["trip_median"].isna().all()
    assert rows["line_median"].iloc[0] == 100
    assert rows["line_median"].isna().iloc[1]


def test_a_line_or_quay_without_history_is_null(conn, add):
    add(WEEK - timedelta(3), 100)
    add(WEEK, 60, quay_id="new")
    build_history(conn, WEEK)
    row = load(conn).iloc[0]
    assert row["line_ref"] == "L1"
    assert row.isna()["quay_id"]


def test_calendar_features_use_local_time(conn, add):
    aimed = datetime(2026, 6, 1, 22, 30, tzinfo=UTC)  # 00:30 in Oslo
    add(WEEK, 0, aimed_departure=aimed, actual_departure=aimed)
    build_history(conn, WEEK)
    row = load(conn).iloc[0]
    assert (row["hour"], row["minute_of_day"], row["weekday"]) == (0, 30, 0)
    assert row["holiday"] == 0


def test_holiday_flag(conn, add):
    monday = date(2026, 5, 25)
    add(monday, 0)
    add(monday + timedelta(1), 0)
    rows = load_rows(conn, monday, monday + timedelta(6), categories(conn))
    assert sorted(rows["holiday"]) == [0, 1]


def test_only_measured_departures_are_loaded(conn, add):
    add(WEEK, 60)
    add(WEEK, 60, estimated=True)
    add(WEEK, 60, cancelled=True)
    add(WEEK, 7201)
    assert len(load(conn)) == 1


def test_sample_is_repeatable(conn, add):
    for _ in range(200):
        add(WEEK, 60)
    first, second = load(conn, 20), load(conn, 20)
    assert 15 <= len(first) <= 70
    assert sorted(first["stop_sequence"]) == sorted(second["stop_sequence"])


def test_missing_history_is_what_is_not_built(conn, add):
    assert missing_history(conn) == [*training_weeks(), SPLIT]
    add(WEEK - timedelta(3), 100)
    build_history(conn, WEEK)
    assert WEEK not in missing_history(conn)
    clear_history(conn)
    assert WEEK in missing_history(conn)


def test_holidays():
    assert HOLIDAYS == sorted(set(HOLIDAYS))
    assert date(2025, 12, 1) <= HOLIDAYS[0] and HOLIDAYS[-1] <= date(2027, 5, 31)
    expected = {date(2025, 12, 25), date(2025, 12, 26)}
    expected |= {date(2026, 12, 25), date(2026, 12, 26)}
    for year in (2026, 2027):
        expected |= {date(year, 1, 1), date(year, 5, 1), date(year, 5, 17)}
        expected |= {easter(year) + timedelta(n) for n in (-3, -2, 0, 1, 39, 49, 50)}
    assert set(HOLIDAYS) == expected
