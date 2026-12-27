ALTER TABLE stops ADD COLUMN IF NOT EXISTS platform_code text;
ALTER TABLE planned_calls ADD COLUMN IF NOT EXISTS boarding boolean;
ALTER TABLE planned_calls ADD COLUMN IF NOT EXISTS alighting boolean;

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
CREATE INDEX IF NOT EXISTS planned_calls_quay ON planned_calls (quay_id, service_date);
