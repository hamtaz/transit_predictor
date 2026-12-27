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
    trip_headsign       text,
    stop_headsign       text, -- replaces trip_headsign at this stop when set
    line_number         text, -- shown to passengers, e.g. M1 for AKT:Line:1001
    boarding            boolean, -- false: passengers can't get on here
    alighting           boolean, -- false: passengers can't get off here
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

-- Written by `python -m model.predict`, read by the API.
CREATE TABLE IF NOT EXISTS predictions (
    service_date         date        NOT NULL,
    service_journey_id   text        NOT NULL,
    stop_sequence        integer     NOT NULL,
    quay_id              text,
    line_ref             text,
    aimed_departure      timestamptz NOT NULL,
    predicted_delay_s    integer     NOT NULL,
    predicted_departure  timestamptz NOT NULL,
    model_version        text        NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    history_level        smallint, -- 1 = own trip, 3+ days; 2 = less, or line only; 3 = none
    PRIMARY KEY (service_date, service_journey_id, stop_sequence)
);

-- Quays from GTFS stops.txt, replaced by every timetable import.
CREATE TABLE IF NOT EXISTS stops (
    quay_id         text              PRIMARY KEY,
    stop_name       text              NOT NULL,
    parent_station  text,
    lat             double precision,
    lon             double precision,
    platform_code   text, -- A, B, C; most stops have none
    municipality    text -- from the stop register, NULL outside Agder
);

-- Predicted arrival at the last stop of each trip, which predictions leaves out.
CREATE TABLE IF NOT EXISTS last_stop_predictions (
    service_date         date        NOT NULL,
    service_journey_id   text        NOT NULL,
    stop_sequence        integer     NOT NULL,
    predicted_delay_s    integer     NOT NULL,
    history_level        smallint,
    PRIMARY KEY (service_date, service_journey_id, stop_sequence)
);

CREATE INDEX IF NOT EXISTS predictions_quay ON predictions (quay_id, service_date);
CREATE INDEX IF NOT EXISTS predictions_created_at ON predictions (created_at);
CREATE INDEX IF NOT EXISTS planned_calls_quay ON planned_calls (quay_id, service_date);
