-- Quays from GTFS stops.txt, replaced by every timetable import.
CREATE TABLE IF NOT EXISTS stops (
    quay_id         text              PRIMARY KEY,
    stop_name       text              NOT NULL,
    parent_station  text,
    lat             double precision,
    lon             double precision
);

ALTER TABLE planned_calls ADD COLUMN IF NOT EXISTS trip_headsign text;
ALTER TABLE planned_calls ADD COLUMN IF NOT EXISTS stop_headsign text;
ALTER TABLE planned_calls ADD COLUMN IF NOT EXISTS line_number text;
