from datetime import UTC, date, datetime, time, timedelta

import pytest

from importer.timetable import window
from model.features import PLANNED_CALLS, build_history, temporary_history
from model.predict import predict
from model.tune import FEATURE_SETS, load_frame

TODAY = date(2027, 1, 4)  # a Monday
DAYS = window(TODAY, 7)
KNOWN = {"line_ref": ["L1"], "quay_id": ["Q1"]}


class TripMedian:
    """Stands in for the model: predicts the median, or 30.4 s without history."""

    def feature_name(self):
        return FEATURE_SETS["both"]

    def predict(self, rows):
        return rows["trip_median"].fillna(30.4).tolist()


@pytest.fixture
def plan(conn):
    def _plan(
        day, trip="T1", hour=8, table="planned_calls", delay=None, sequence=1, **changes
    ):
        aimed = datetime.combine(day, time(hour), UTC)
        row = {
            "service_date": day,
            "service_journey_id": trip,
            "stop_sequence": sequence,
            "line_ref": "L1",
            "quay_id": "Q1",
            "aimed_departure": aimed,
        } | changes
        if delay is not None:
            row["actual_departure"] = aimed + timedelta(seconds=delay)
        conn.execute(
            f"INSERT INTO {table} ({', '.join(row)})"
            f" VALUES ({', '.join(f'%({c})s' for c in row)})",
            row,
        )
        if table == "planned_calls":
            conn.execute(
                "INSERT INTO planned_calls VALUES (%s, %s, 99, 'Q9', 'L1', NULL, %s, %s)"
                " ON CONFLICT DO NOTHING",
                (day, trip, aimed, aimed),
            )

    return _plan


@pytest.fixture
def ran(plan):
    def _ran(day, delay, **changes):
        plan(day, table="stop_calls", delay=delay, **changes)

    return _ran


def stored(conn):
    return conn.execute(
        "SELECT service_date, service_journey_id, predicted_delay_s FROM predictions"
        " ORDER BY 1, 2"
    ).fetchall()


def test_history_is_the_28_days_ending_yesterday(conn, plan, ran):
    ran(TODAY - timedelta(31), 5000)
    ran(TODAY - timedelta(28), 100)
    ran(TODAY - timedelta(3), 300)
    ran(TODAY, 5000)  # today
    plan(TODAY)
    with temporary_history(conn, TODAY):
        row = load_frame(conn, TODAY, TODAY, TODAY, KNOWN, PLANNED_CALLS).iloc[0]
    assert (row["trip_median"], row["trip_count"]) == (200, 2)
    assert (row["weekday_median"], row["weekday_count"]) == (100, 1)
    assert row["trend"] == 100


def test_yesterday_is_included(conn, plan, ran):
    ran(TODAY, 120)
    plan(TODAY + timedelta(1))
    predict(conn, TripMedian(), KNOWN, window(TODAY + timedelta(1), 0))
    assert stored(conn) == [(TODAY + timedelta(1), "T1", 120)]


def test_planned_and_measured_calls_get_the_same_features(conn, plan, ran):
    for days, delay in ((28, 100), (14, 160), (7, 40), (5, 300)):
        ran(TODAY - timedelta(days), delay)
    for day in DAYS:
        plan(day)
        ran(day, 60)
    build_history(conn, TODAY)  # as in training
    features = FEATURE_SETS["both"]
    trained = load_frame(conn, TODAY, DAYS[0], DAYS[-1], KNOWN)
    with temporary_history(conn, TODAY):
        served = load_frame(conn, TODAY, DAYS[0], DAYS[-1], KNOWN, PLANNED_CALLS)
    trained, served = (
        f.sort_values("service_date", ignore_index=True)[features]
        for f in (trained, served)
    )
    assert len(served) == 8
    assert served["trend"].notna().any()
    assert served.equals(trained)


def test_predictions_are_replaced(conn, plan):
    earlier = TODAY - timedelta(1)
    plan(earlier)
    predict(conn, TripMedian(), KNOWN, [earlier])
    plan(TODAY)
    plan(TODAY, trip="removed")
    plan(DAYS[-1])
    assert predict(conn, TripMedian(), KNOWN, DAYS) == {TODAY: 2, DAYS[-1]: 1}
    conn.execute("DELETE FROM planned_calls WHERE service_journey_id = 'removed'")
    predict(conn, TripMedian(), KNOWN, DAYS)
    assert stored(conn) == [
        (earlier, "T1", 30),
        (TODAY, "T1", 30),
        (DAYS[-1], "T1", 30),
    ]


def test_predictions_are_kept_when_a_run_fails(conn, plan):
    plan(TODAY)
    predict(conn, TripMedian(), KNOWN, DAYS)
    before = stored(conn)
    conn.execute("DELETE FROM planned_calls")
    with pytest.raises(ValueError, match="no planned departures"):
        predict(conn, TripMedian(), KNOWN, DAYS)
    assert stored(conn) == before


def test_stored_columns(conn, plan, ran):
    ran(TODAY - timedelta(7), -45)
    plan(TODAY, sequence=3)
    predict(conn, TripMedian(), KNOWN, DAYS)
    aimed = datetime.combine(TODAY, time(8), UTC)
    assert conn.execute(
        "SELECT stop_sequence, quay_id, line_ref, aimed_departure, predicted_delay_s,"
        " predicted_departure, model_version FROM predictions"
    ).fetchone() == (3, "Q1", "L1", aimed, -45, aimed - timedelta(seconds=45), "v2")


def test_the_stored_training_history_is_not_changed(conn, plan, ran):
    ran(TODAY - timedelta(7), 60)
    plan(TODAY)
    predict(conn, TripMedian(), KNOWN, DAYS)
    for table in ("hist_trip", "hist_line"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_the_last_stop_is_skipped_and_counted(conn, plan, caplog):
    caplog.set_level("INFO")
    plan(TODAY, sequence=1)
    plan(TODAY, sequence=2)
    plan(TODAY, trip="T2")
    assert predict(conn, TripMedian(), KNOWN, DAYS) == {TODAY: 3}
    rows = conn.execute(
        "SELECT service_journey_id, stop_sequence FROM predictions ORDER BY 1, 2"
    ).fetchall()
    assert rows == [("T1", 1), ("T1", 2), ("T2", 1)]
    assert "last stops=2 " in caplog.text


def test_the_last_stop_is_found_per_day_and_without_a_departure_time(conn, plan):
    plan(TODAY)
    plan(TODAY + timedelta(1), sequence=120)
    plan(TODAY + timedelta(1), sequence=130)
    conn.execute("UPDATE planned_calls SET aimed_departure = NULL WHERE quay_id = 'Q9'")
    counts = predict(conn, TripMedian(), KNOWN, DAYS)
    assert counts == {TODAY: 1, TODAY + timedelta(1): 1}


def test_history_level(conn, plan, ran):
    for days in (7, 6, 5):
        ran(TODAY - timedelta(days), 60)
    for days, sequence in ((4, 1), (4, 2), (3, 1)):
        ran(TODAY - timedelta(days), 60, trip="T0", sequence=sequence)
    plan(TODAY, trip="T0")  # 3 calls of its own, but only 2 days
    plan(TODAY + timedelta(5), trip="T1")  # Saturday: no history for the day type
    plan(TODAY, trip="T1")
    plan(TODAY, trip="T2")  # same line, quay and hour
    plan(TODAY, trip="T3", hour=12)
    predict(conn, TripMedian(), KNOWN, DAYS)
    assert conn.execute(
        "SELECT service_journey_id, history_level FROM predictions"
        " ORDER BY service_date, service_journey_id"
    ).fetchall() == [("T0", 2), ("T1", 1), ("T2", 2), ("T3", 3), ("T1", 3)]


def test_the_last_stop_gets_the_usual_change_on_the_final_stretch(conn, plan, ran):
    def finish(day, arrival, trip="T1", **changes):
        aimed = datetime.combine(day, time(8), UTC)
        actual = aimed + timedelta(seconds=arrival)
        row = {
            "aimed_departure": None,
            "aimed_arrival": aimed,
            "actual_arrival": actual,
        }
        plan(day, trip, table="stop_calls", sequence=2, quay_id="Q9", **row | changes)

    for days, before, arrival in ((3, 100, 10), (4, 100, 20), (5, 100, 60)):
        ran(TODAY - timedelta(days), before)
        finish(TODAY - timedelta(days), arrival)
    ran(TODAY - timedelta(6), 100)
    finish(TODAY - timedelta(6), 5000, estimated=True)
    ran(TODAY, 100)
    finish(TODAY, 5000)  # today is not history
    plan(TODAY)
    plan(TODAY, trip="T2", line_ref="L2")  # its last stop has line L1 too
    conn.execute(
        "UPDATE planned_calls SET line_ref = 'L2' WHERE service_journey_id = 'T2'"
    )
    predict(conn, TripMedian(), KNOWN, DAYS)
    rows = conn.execute(
        "SELECT service_journey_id, stop_sequence, predicted_delay_s"
        " FROM last_stop_predictions ORDER BY 1"
    ).fetchall()
    # T1: 100 - 80 (median change). T2: 30 without history for its line.
    assert rows == [("T1", 99, 20), ("T2", 99, 30)]


def test_last_stops_are_replaced(conn, plan):
    plan(TODAY)
    plan(TODAY, trip="removed")
    predict(conn, TripMedian(), KNOWN, DAYS)
    conn.execute("DELETE FROM planned_calls WHERE service_journey_id = 'removed'")
    predict(conn, TripMedian(), KNOWN, DAYS)
    count = "SELECT count(*) FROM last_stop_predictions"
    assert conn.execute(count).fetchone()[0] == 1
