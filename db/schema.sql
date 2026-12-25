CREATE TABLE IF NOT EXISTS stop_calls (
    service_date        date        NOT NULL,
    service_journey_id  text        NOT NULL,
    stop_sequence       integer     NOT NULL,
    line_ref            text,
    quay_id             text,
    aimed_arrival       timestamptz,
    actual_arrival      timestamptz,
    aimed_departure     timestamptz,
    actual_departure    timestamptz,
    cancelled           boolean,
    last_updated        timestamptz NOT NULL DEFAULT now(),
    estimated           boolean,
    PRIMARY KEY (service_date, service_journey_id, stop_sequence)
);

CREATE TABLE IF NOT EXISTS planned_calls (
    service_date        date        NOT NULL,
    service_journey_id  text        NOT NULL,
    stop_sequence       integer     NOT NULL,
    quay_id             text,
    line_ref            text,
    direction_id        smallint,
    aimed_arrival       timestamptz,
    aimed_departure     timestamptz,
    PRIMARY KEY (service_date, service_journey_id, stop_sequence)
);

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
