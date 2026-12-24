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
