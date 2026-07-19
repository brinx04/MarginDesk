-- B3 · Dirty read under READ UNCOMMITTED — two real sessions
--
-- Session 1 changes the ledger but never commits. Session 2, reading at
-- READ UNCOMMITTED, sees that phantom value; the same query at
-- READ COMMITTED does not. Session 1 then rolls back — the money session 2
-- saw never existed.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
START TRANSACTION;
UPDATE ledger_account
SET avail_margin = avail_margin - 50000
WHERE account_id = 106;
-- do NOT commit. Leave this session sitting here.

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;

SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
SELECT avail_margin AS dirty_read      -- sees the uncommitted −50,000
FROM ledger_account WHERE account_id = 106;

SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
SELECT avail_margin AS clean_read      -- dirty value invisible again
FROM ledger_account WHERE account_id = 106;

-- ======================= [3] SESSION 1 =======================
ROLLBACK;                              -- the deduction never happened

-- ======================= [4] SESSION 2 =======================
SELECT avail_margin AS final_truth     -- back to the original value
FROM ledger_account WHERE account_id = 106;

-- restore default isolation for this session
SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;

-- A margin decision made on dirty_read (approving an order, say) would have
-- been based on money that never existed. InnoDB's default REPEATABLE READ
-- rules this class of bug out entirely.
