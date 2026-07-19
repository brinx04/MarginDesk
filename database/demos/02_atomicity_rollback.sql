-- A2 · Atomicity, failure path — CLI version of Transaction Lab demo A2
--
-- The order inserts cleanly; the trade insert then fails on a duplicate
-- primary key. ROLLBACK undoes BOTH statements — the order that succeeded
-- is removed too. The database never shows a half-executed order.
--
-- Single session. Requires at least one existing trade (any seeded book).

USE margin_trading_db;

DELETE FROM orders WHERE order_id = 8802;

-- pick an existing trade id to collide with
SELECT MIN(trade_id) AS existing_trade_id_to_duplicate FROM trade;

START TRANSACTION;

    INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status)
    VALUES (8802, 106, 1, 'BUY', 5, 100.00, 'PENDING');
    -- succeeds

    -- this FAILS: duplicate primary key (run it, read the error, continue)
    INSERT INTO trade (trade_id, order_id, qty, price)
    SELECT MIN(trade_id), 8802, 5, 100.00 FROM trade;
    -- ERROR 1062: Duplicate entry ... for key 'trade.PRIMARY'

ROLLBACK;

-- the order that "succeeded" is gone as well: count must be 0
SELECT 'AFTER ROLLBACK' AS moment,
       COUNT(*) AS order_8802_count_expected_0
FROM orders WHERE order_id = 8802;
