-- C1 · Savepoints — partial rollback in a three-leg basket order
--
-- Legs 1 and 2 succeed and are checkpointed. Leg 3 violates the CHECK
-- constraint on price. ROLLBACK TO SAVEPOINT throws away only leg 3;
-- COMMIT then makes legs 1 and 2 permanent.
--
-- Single session. Safe to re-run.

USE margin_trading_db;

DELETE FROM trade  WHERE order_id IN (8901, 8902);
DELETE FROM orders WHERE order_id IN (8901, 8902, 8903);

START TRANSACTION;

    -- Leg 1: BUY 3 RELIANCE
    INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status)
    VALUES (8901, 106, 1, 'BUY', 3, 2850.00, 'EXECUTED');
    INSERT INTO trade (order_id, qty, price) VALUES (8901, 3, 2850.00);

    SAVEPOINT leg1_done;

    -- Leg 2: BUY 2 TCS
    INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status)
    VALUES (8902, 106, 2, 'BUY', 2, 4120.00, 'EXECUTED');
    INSERT INTO trade (order_id, qty, price) VALUES (8902, 2, 4120.00);

    SAVEPOINT leg2_done;

    -- Leg 3: price 0.00 — FAILS on chk_orders_price (price > 0)
    INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status)
    VALUES (8903, 106, 3, 'BUY', 2, 0.00, 'PENDING');
    -- ERROR 3819: Check constraint 'chk_orders_price' is violated.

    -- rewind ONLY past the failed leg; legs 1 and 2 stay intact
    ROLLBACK TO SAVEPOINT leg2_done;

COMMIT;

SELECT order_id,
       CASE order_id
            WHEN 8901 THEN 'leg 1 — must EXIST'
            WHEN 8902 THEN 'leg 2 — must EXIST'
       END AS expectation,
       status
FROM orders WHERE order_id IN (8901, 8902, 8903);

SELECT COUNT(*) AS leg3_count_expected_0 FROM orders WHERE order_id = 8903;

-- Optional: undo the demo trades (execute at the current market price)
-- CALL sp_place_order(106, 1, 'SELL', 3, @o1, @p1);
-- CALL sp_place_order(106, 2, 'SELL', 2, @o2, @p2);
