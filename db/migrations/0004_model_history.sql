-- Derived tables: rebuilt from stop_calls by `python -m model --rebuild-history`.
CREATE TABLE IF NOT EXISTS hist_trip (
    as_of               date    NOT NULL,
    service_journey_id  text    NOT NULL,
    quay_id             text,
    day_type            text    NOT NULL,
    trip_median         real    NOT NULL,
    trip_p10            real    NOT NULL,
    trip_p90            real    NOT NULL,
    trip_count          integer NOT NULL
);
CREATE INDEX IF NOT EXISTS hist_trip_as_of ON hist_trip (as_of);
CREATE TABLE IF NOT EXISTS hist_line (
    as_of               date    NOT NULL,
    line_ref            text,
    quay_id             text,
    hour                integer NOT NULL,
    day_type            text    NOT NULL,
    line_median         real    NOT NULL,
    line_count          integer NOT NULL
);
CREATE INDEX IF NOT EXISTS hist_line_as_of ON hist_line (as_of);
