-- C1: savepoints. One session. Leg 3 fails, legs 1 and 2 are kept.
-- Run it statement by statement (or mysql --force): one error is expected.

USE margin_trading_db;
DELETE FROM lab_ledger WHERE run_id = 'cli';          -- clears the last run
INSERT INTO lab_ledger VALUES ('cli', 500000, 0, 500000);

START TRANSACTION;
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'RELIANCE', 3, 2850.00);
SAVEPOINT leg1_done;
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'TCS', 2, 4120.00);
SAVEPOINT leg2_done;
INSERT INTO lab_order (run_id, symbol, qty, price) VALUES ('cli', 'INFY', 2, 0.00);
-- ERROR 3819: Check constraint 'chk_lab_price' is violated.
ROLLBACK TO SAVEPOINT leg2_done;
COMMIT;

SELECT symbol, qty, price FROM lab_order WHERE run_id = 'cli';   -- legs 1 and 2 only
