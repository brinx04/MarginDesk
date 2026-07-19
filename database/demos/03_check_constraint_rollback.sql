-- A3 · CHECK constraint as the last line of defence — Lab demo A3
--
-- Account 110 is nearly fully leveraged. Trying to block another 9,99,999
-- would push avail_margin negative; chk_ledger_avail rejects the UPDATE
-- itself, and ROLLBACK guarantees nothing partial remains.
--
-- Single session.

USE margin_trading_db;

SELECT 'BEFORE' AS moment, cash_bal, margin_used, avail_margin
FROM ledger_account WHERE account_id = 110;

START TRANSACTION;

    SELECT avail_margin FROM ledger_account
    WHERE account_id = 110 FOR UPDATE;

    -- this statement FAILS on chk_ledger_avail (avail_margin >= 0):
    UPDATE ledger_account
    SET avail_margin = avail_margin - 999999.00,
        margin_used  = margin_used  + 999999.00
    WHERE account_id = 110;
    -- ERROR 3819: Check constraint 'chk_ledger_avail' is violated.

ROLLBACK;

-- byte-for-byte identical to BEFORE
SELECT 'AFTER ROLLBACK' AS moment, cash_bal, margin_used, avail_margin
FROM ledger_account WHERE account_id = 110;
