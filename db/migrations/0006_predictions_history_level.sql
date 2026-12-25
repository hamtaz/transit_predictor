-- 1 = own trip history, 2 = line history only, 3 = no history
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS history_level smallint;
