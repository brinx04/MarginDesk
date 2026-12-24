-- A1: an order and its fill commit as one unit. One session, safe to re-run.
-- All the demos work on private lab_* tables, never on a client's account.

USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);

START TRANSACTION;
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'RELIANCE', 5, 2850.00);
INSERT INTO lab_trade (order_id, qty, price) VALUES (LAST_INSERT_ID(), 5, 2850.00);
-- trg_lab_block_margin has just blocked 14,250 in this same transaction
COMMIT;

SELECT o.order_id, t.trade_id, l.margin_used AS margin_used_expected_14250
FROM lab_ledger l JOIN lab_order o USING (run_id) JOIN lab_trade t USING (order_id)
WHERE l.run_id = 'cli';
