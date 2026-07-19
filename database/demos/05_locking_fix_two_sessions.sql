-- B2 · SELECT ... FOR UPDATE — the pessimistic fix for B1
--
-- Same two-terminal setup as 04. This time session 1 takes a row lock,
-- so session 2 physically BLOCKS at step [3] until session 1 commits.
-- Watch session 2's prompt hang — that pause is the lock wait.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
START TRANSACTION;
SELECT avail_margin FROM ledger_account
WHERE account_id = 106
FOR UPDATE;                          -- row lock acquired

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;
START TRANSACTION;
SELECT avail_margin FROM ledger_account
WHERE account_id = 106
FOR UPDATE;                          -- ⏳ BLOCKS here until session 1 commits

-- ======================= [3] SESSION 1 =======================
-- relative update (not an absolute write), then release the lock
UPDATE ledger_account
SET avail_margin = avail_margin - 1800,
    margin_used  = margin_used  + 1800
WHERE account_id = 106;
COMMIT;                              -- session 2 unblocks NOW, reads fresh value

-- ======================= [4] SESSION 2 (just unblocked) =======================
UPDATE ledger_account
SET avail_margin = avail_margin - 1250,
    margin_used  = margin_used  + 1250
WHERE account_id = 106;
COMMIT;

-- ======================= [5] either session =======================
-- both deductions survived: value is base - 3050. Nothing lost.
SELECT avail_margin FROM ledger_account WHERE account_id = 106;

-- ---- repair the demo account when done ----
UPDATE ledger_account
SET margin_used  = margin_used - 3050,
    avail_margin = cash_bal - (margin_used - 3050)
WHERE account_id = 106;
