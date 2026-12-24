-- B2: SELECT ... FOR UPDATE fixes B1. Open TWO mysql terminals.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);
START TRANSACTION;
SELECT avail_margin FROM lab_ledger WHERE run_id = 'cli' FOR UPDATE;

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;
START TRANSACTION;
SELECT avail_margin FROM lab_ledger WHERE run_id = 'cli' FOR UPDATE;   -- hangs until [3] commits

-- ======================= [3] SESSION 1 =======================
UPDATE lab_ledger SET avail_margin = avail_margin - 1800 WHERE run_id = 'cli';
COMMIT;                                               -- session 2 continues now

-- ======================= [4] SESSION 2 =======================
UPDATE lab_ledger SET avail_margin = avail_margin - 1250 WHERE run_id = 'cli';
COMMIT;

-- ======================= [5] either session =======================
SELECT avail_margin AS expected_496950 FROM lab_ledger WHERE run_id = 'cli';
