-- B1 · Lost update — TWO real sessions, no locking
--
-- Open TWO terminals, both: mysql -u root -p margin_trading_db
-- Run the steps in the numbered order, switching windows as marked.
-- (The web app's Transaction Lab automates exactly this interleaving.)
--
-- The bug: both sessions read the same value, then both write back an
-- ABSOLUTE value. The second write silently erases the first deduction.

-- ======================= [1] SESSION 1 =======================
USE margin_trading_db;
SET @base := (SELECT avail_margin FROM ledger_account WHERE account_id = 106);
SELECT @base AS s1_read;             -- e.g. 7,53,755

-- ======================= [2] SESSION 2 =======================
USE margin_trading_db;
SET @base := (SELECT avail_margin FROM ledger_account WHERE account_id = 106);
SELECT @base AS s2_read;             -- SAME value — stale copy, no lock taken

-- ======================= [3] SESSION 1 =======================
-- deduct 1,800 by writing an absolute value
UPDATE ledger_account
SET avail_margin = @base - 1800
WHERE account_id = 106;

-- ======================= [4] SESSION 2 =======================
-- deduct 1,250 from ITS OWN stale copy — this OVERWRITES session 1's write
UPDATE ledger_account
SET avail_margin = @base - 1250
WHERE account_id = 106;

-- ======================= [5] either session =======================
-- expected after both deductions: base - 3050. actual: base - 1250.
-- Session 1's 1,800 has vanished without any error.
SELECT avail_margin AS actual_value FROM ledger_account WHERE account_id = 106;

-- ---- repair the demo account when done ----
UPDATE ledger_account
SET avail_margin = cash_bal - margin_used
WHERE account_id = 106;
