-- Baseline (0001) is the original db/schema.sql.
ALTER TABLE stop_calls ADD COLUMN IF NOT EXISTS estimated boolean;
