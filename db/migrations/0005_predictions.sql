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
    PRIMARY KEY (service_date, service_journey_id, stop_sequence)
);
