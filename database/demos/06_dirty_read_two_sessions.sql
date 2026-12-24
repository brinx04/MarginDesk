-- B3: dirty read. Open TWO mysql terminals.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);
START TRANSACTION;
UPDATE lab_ledger SET avail_margin = avail_margin - 50000 WHERE run_id = 'cli';
-- do NOT commit

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;
SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
SELECT avail_margin AS dirty_450000 FROM lab_ledger WHERE run_id = 'cli';
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
SELECT avail_margin AS clean_500000 FROM lab_ledger WHERE run_id = 'cli';

-- ======================= [3] SESSION 1 =======================
ROLLBACK;                                             -- the 450,000 never existed
