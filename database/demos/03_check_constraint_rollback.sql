-- A3: a CHECK constraint refuses a negative balance whoever asks.
-- Run it statement by statement (or mysql --force): one error is expected.

USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);

UPDATE lab_ledger
SET avail_margin = avail_margin - 999999, margin_used = margin_used + 999999
WHERE run_id = 'cli';
-- ERROR 3819: Check constraint 'chk_lab_avail' is violated.

SELECT * FROM lab_ledger WHERE run_id = 'cli';        -- unchanged
