-- A1 · Atomicity, success path — CLI version of Transaction Lab demo A1
--
-- An order and its fill are inserted inside one transaction. COMMIT makes
-- both permanent together; the settlement trigger has already moved the
-- position and the ledger inside the same unit.
--
-- Single session. Safe to re-run (uses fixed demo ids and cleans up first).

USE margin_trading_db;

-- fresh start for the demo ids
DELETE FROM trade  WHERE order_id = 8801;
DELETE FROM orders WHERE order_id = 8801;

SELECT 'BEFORE' AS moment,
       (SELECT COUNT(*) FROM orders WHERE order_id = 8801) AS demo_order,
       avail_margin
FROM ledger_account WHERE account_id = 106;

START TRANSACTION;

    INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status)
    VALUES (8801, 106, 1, 'BUY', 5, 2850.00, 'PENDING');
    -- trg_order_validate has just checked: account ACTIVE, margin sufficient

    INSERT INTO trade (order_id, qty, price)
    VALUES (8801, 5, 2850.00);
    -- trg_trade_settle has just updated position + ledger

    UPDATE orders SET status = 'EXECUTED' WHERE order_id = 8801;

COMMIT;

-- both rows persist, and the ledger moved with them
SELECT 'AFTER COMMIT' AS moment,
       (SELECT status FROM orders WHERE order_id = 8801)          AS order_status,
       (SELECT COUNT(*) FROM trade WHERE order_id = 8801)         AS fills,
       (SELECT net_qty FROM position
         WHERE account_id = 106 AND stock_id = 1)                 AS reliance_qty,
       avail_margin
FROM ledger_account WHERE account_id = 106;

-- Optional: undo the demo (sell the 5 shares back at the market price)
-- CALL sp_place_order(106, 1, 'SELL', 5, @oid, @px);
