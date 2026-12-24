-- B1: lost update. Open TWO mysql terminals and follow the numbers.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);
SELECT avail_margin INTO @base FROM lab_ledger WHERE run_id = 'cli';

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;
SELECT avail_margin INTO @base FROM lab_ledger WHERE run_id = 'cli';   -- same value, no lock

-- ======================= [3] SESSION 1 =======================
UPDATE lab_ledger SET avail_margin = @base - 1800 WHERE run_id = 'cli';

-- ======================= [4] SESSION 2 =======================
UPDATE lab_ledger SET avail_margin = @base - 1250 WHERE run_id = 'cli';  -- overwrites [3]

-- ======================= [5] either session =======================
SELECT avail_margin AS expected_496950_but_is FROM lab_ledger WHERE run_id = 'cli';
