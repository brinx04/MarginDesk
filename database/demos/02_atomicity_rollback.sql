-- A2: the order succeeds, its fill fails, and ROLLBACK removes both.
-- Run it statement by statement (or mysql --force): one error is expected.

USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'TCS', 1, 4100.00);
INSERT INTO lab_trade (order_id, qty, price) VALUES (LAST_INSERT_ID(), 1, 4100.00);
SET @taken := LAST_INSERT_ID();

START TRANSACTION;
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'RELIANCE', 5, 2850.00);
SET @order := LAST_INSERT_ID();
INSERT INTO lab_trade (trade_id, order_id, qty, price) VALUES (@taken, @order, 5, 2850.00);
-- ERROR 1062: Duplicate entry
ROLLBACK;

SELECT COUNT(*) AS order_expected_0 FROM lab_order WHERE order_id = @order;
