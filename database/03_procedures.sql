-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 03_procedures.sql  --  transactional operations exposed to the application
--
-- sp_place_order          atomic order placement + execution
-- sp_cancel_order         cancel a resting order
-- sp_open_client          onboard user / trading / demat / ledger in one txn
-- sp_cash_deposit         add funds, journal the movement
-- sp_cash_withdraw        remove funds (only from free margin)
-- sp_scan_margin_calls    raise calls where maintenance margin is breached
-- sp_resolve_margin_call  close a call (resolve, or sell enough to cover it)
-- sp_tick_prices          simulated market move
-- sp_get_login            one sign-in record, so the application never needs to
--                         read the table of password hashes
--
-- Every procedure that writes uses an EXIT HANDLER so a failure anywhere
-- rolls the whole unit back and re-raises the original error (RESIGNAL).
--
-- Locking rules, the same everywhere, so that no two operations can wait for
-- each other in a circle:
--   1. Lock the account's ledger row first, then order or call, then position.
--   2. Lock one account at a time, and stocks only in stock_id order.
--   3. Run at READ COMMITTED: it takes no gap locks, and every read after the
--      ledger lock sees what the previous lock holder committed.
-- ---------------------------------------------------------------------------

USE margin_trading_db;

DROP PROCEDURE IF EXISTS sp_place_order;
DROP PROCEDURE IF EXISTS sp_cancel_order;
DROP PROCEDURE IF EXISTS sp_open_client;
DROP PROCEDURE IF EXISTS sp_cash_deposit;
DROP PROCEDURE IF EXISTS sp_cash_withdraw;
DROP PROCEDURE IF EXISTS sp_scan_margin_calls;
DROP PROCEDURE IF EXISTS sp_resolve_margin_call;
DROP PROCEDURE IF EXISTS sp_tick_prices;
DROP PROCEDURE IF EXISTS sp_get_login;

DELIMITER $$

-- ---------------------------------------------------------------------------
-- Place and execute an order as one atomic unit:
--   lock ledger row -> read the live price -> insert order (validation trigger)
--   -> insert trade (settlement trigger) -> audit.
-- The fill price is always the live one, returned in p_price. p_limit (optional)
-- refuses the order if that price is worse than the caller accepts.
-- p_client_key (optional) makes a repeat harmless: the same key on the same
-- account returns the first order instead of trading again.
-- A refused order is rolled back and then recorded in audit_log.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_place_order (
    IN  p_account_id INT,
    IN  p_stock_id   INT,
    IN  p_side       VARCHAR(4),
    IN  p_qty        INT,
    IN  p_limit      DECIMAL(10,2),
    IN  p_client_key CHAR(36),
    OUT p_order_id   INT,
    OUT p_price      DECIMAL(10,2)
)
place: BEGIN
    DECLARE v_locked INT;
    DECLARE v_same   BOOL;
    DECLARE v_state  CHAR(5);
    DECLARE v_error  VARCHAR(400);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        GET DIAGNOSTICS CONDITION 1 v_state = RETURNED_SQLSTATE, v_error = MESSAGE_TEXT;
        ROLLBACK;
        IF v_state = '45000' THEN
            INSERT INTO audit_log (category, ref_id, status, message)
            VALUES ('ORDER', p_account_id, 'REJECTED',
                    CONCAT(p_side, ' ', p_qty, ' x stock #', p_stock_id,
                           ' for account ', p_account_id, ': ', v_error));
            COMMIT;
        END IF;
        RESIGNAL;
    END;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    -- Serialise on the account's ledger row.
    SELECT ledger_id INTO v_locked
    FROM ledger_account
    WHERE account_id = p_account_id
    FOR UPDATE;

    IF p_client_key IS NOT NULL THEN
        SELECT order_id, price, stock_id = p_stock_id AND side = p_side AND qty = p_qty
        INTO   p_order_id, p_price, v_same
        FROM   orders
        WHERE  account_id = p_account_id AND client_key = p_client_key;

        IF v_same THEN
            COMMIT;
            LEAVE place;
        ELSEIF p_order_id IS NOT NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Order rejected: this request id was used for another order';
        END IF;
    END IF;

    -- FOR SHARE, so a concurrent sp_tick_prices cannot move it mid-order.
    SELECT current_price INTO p_price
    FROM stock
    WHERE stock_id = p_stock_id
    FOR SHARE;

    IF p_price IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: unknown stock';
    END IF;

    IF (p_side = 'BUY' AND p_price > p_limit) OR (p_side = 'SELL' AND p_price < p_limit) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: the market price is worse than your limit';
    END IF;

    INSERT INTO orders (account_id, stock_id, side, qty, price, client_key)
    VALUES (p_account_id, p_stock_id, p_side, p_qty, p_price, p_client_key);

    SET p_order_id = LAST_INSERT_ID();

    INSERT INTO trade (order_id, qty, price)
    VALUES (p_order_id, p_qty, p_price);

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('ORDER', p_order_id, 'EXECUTED',
            CONCAT(p_side, ' ', p_qty, ' x stock #', p_stock_id,
                   ' @ ', p_price, ' for account ', p_account_id));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Cancel what is left of a resting order. Fills already made stay.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_cancel_order (
    IN p_order_id INT
)
BEGIN
    DECLARE v_account_id INT;
    DECLARE v_locked     INT;
    DECLARE v_status     VARCHAR(20);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    SELECT account_id INTO v_account_id FROM orders WHERE order_id = p_order_id;

    SELECT ledger_id INTO v_locked
    FROM ledger_account
    WHERE account_id = v_account_id
    FOR UPDATE;

    SELECT status INTO v_status FROM orders WHERE order_id = p_order_id FOR UPDATE;

    IF v_status IS NULL OR v_status <> 'PENDING' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Only a pending order can be cancelled';
    END IF;

    UPDATE orders SET status = 'CANCELLED' WHERE order_id = p_order_id;

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('ORDER', p_order_id, 'CANCELLED',
            CONCAT('Order ', p_order_id, ' cancelled for account ', v_account_id));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Client onboarding: user + trading account + demat account + ledger with
-- the opening deposit. Four tables touched -- either all exist afterwards
-- or none do.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_open_client (
    IN  p_name       VARCHAR(100),
    IN  p_email      VARCHAR(100),
    IN  p_phone      VARCHAR(15),
    IN  p_pan        CHAR(10),
    IN  p_risk       VARCHAR(10),
    IN  p_deposit    DECIMAL(15,2),
    OUT p_user_id    INT,
    OUT p_account_id INT
)
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_deposit < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Opening deposit cannot be negative';
    END IF;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    INSERT INTO user (name, email, phone, pan_no)
    VALUES (p_name, p_email, p_phone, UPPER(p_pan));
    SET p_user_id = LAST_INSERT_ID();

    INSERT INTO trading_account (user_id, status, risk_level)
    VALUES (p_user_id, 'ACTIVE', UPPER(p_risk));
    SET p_account_id = LAST_INSERT_ID();

    INSERT INTO demat_account (user_id, dp_id, bo_id)
    VALUES (p_user_id,
            CONCAT('IN30', LPAD(p_user_id, 4, '0')),
            CONCAT('BO',   LPAD(p_account_id, 6, '0')));

    INSERT INTO ledger_account (account_id, cash_bal)
    VALUES (p_account_id, p_deposit);

    IF p_deposit > 0 THEN
        INSERT INTO cash_transaction (account_id, txn_type, amount, balance_after, note)
        VALUES (p_account_id, 'DEPOSIT', p_deposit, p_deposit, 'Account opening deposit');
    END IF;

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('CLIENT', p_account_id, 'SUCCESS',
            CONCAT('Onboarded ', p_name, ' (account ', p_account_id,
                   ', opening deposit ', p_deposit, ')'));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Funds in. Always accepted, including from a client suspended over a debt;
-- repaying it in full makes the account active again.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_cash_deposit (
    IN p_account_id INT,
    IN p_amount     DECIMAL(15,2)
)
BEGIN
    DECLARE v_cash DECIMAL(15,2);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_amount <= 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Deposit amount must be positive';
    END IF;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    SELECT cash_bal INTO v_cash
    FROM ledger_account
    WHERE account_id = p_account_id
    FOR UPDATE;

    IF v_cash IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'No ledger found for this account';
    END IF;

    UPDATE ledger_account
    SET cash_bal = cash_bal + p_amount
    WHERE account_id = p_account_id;

    INSERT INTO cash_transaction (account_id, txn_type, amount, balance_after, note)
    VALUES (p_account_id, 'DEPOSIT', p_amount, v_cash + p_amount, 'Client deposit');

    IF v_cash < 0 AND v_cash + p_amount >= 0 THEN
        UPDATE trading_account SET status = 'ACTIVE'
        WHERE account_id = p_account_id AND status = 'SUSPENDED';
    END IF;

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('CASH', p_account_id, 'SUCCESS',
            CONCAT('Deposit of ', p_amount, ' into account ', p_account_id));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Funds out. Only free margin, less any paper loss, of an active account.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_cash_withdraw (
    IN p_account_id INT,
    IN p_amount     DECIMAL(15,2)
)
BEGIN
    DECLARE v_cash   DECIMAL(15,2);
    DECLARE v_avail  DECIMAL(15,2);
    DECLARE v_status VARCHAR(20);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_amount <= 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Withdrawal amount must be positive';
    END IF;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    SELECT cash_bal, avail_margin INTO v_cash, v_avail
    FROM ledger_account
    WHERE account_id = p_account_id
    FOR UPDATE;

    IF v_cash IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'No ledger found for this account';
    END IF;

    SELECT status INTO v_status
    FROM trading_account
    WHERE account_id = p_account_id;

    IF v_status <> 'ACTIVE' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Withdrawal rejected: account is not active';
    END IF;

    IF v_avail + fn_unrealized_loss(p_account_id) < p_amount THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Withdrawal rejected: amount exceeds free margin';
    END IF;

    UPDATE ledger_account
    SET cash_bal = cash_bal - p_amount
    WHERE account_id = p_account_id;

    INSERT INTO cash_transaction (account_id, txn_type, amount, balance_after, note)
    VALUES (p_account_id, 'WITHDRAWAL', p_amount, v_cash - p_amount, 'Client withdrawal');

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('CASH', p_account_id, 'SUCCESS',
            CONCAT('Withdrawal of ', p_amount, ' from account ', p_account_id));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Maintenance-margin sweep. An account gets a call when its equity is below the
-- maintenance requirement of its positions (see v_account_overview), for the
-- shortfall, due in 3 days, unless it already has an open call.
--
-- Candidates are found with a plain read that locks nothing. Each one is then
-- locked, checked again and committed on its own, so the sweep never holds more
-- than one account.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_scan_margin_calls (
    OUT p_calls_created INT
)
BEGIN
    DECLARE v_done       BOOL DEFAULT FALSE;
    DECLARE v_account_id INT;
    DECLARE v_locked     INT;
    DECLARE v_shortfall  DECIMAL(15,2);

    DECLARE candidates CURSOR FOR
        SELECT a.account_id
        FROM v_account_overview a
        LEFT JOIN margin_call mc ON mc.open_account = a.account_id
        WHERE a.equity < a.maintenance_req
          AND a.open_positions > 0        -- a debt with nothing left to sell is not a call
          AND mc.call_id IS NULL
        ORDER BY a.account_id;

    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = TRUE;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET p_calls_created = 0;

    OPEN candidates;
    sweep: LOOP
        FETCH candidates INTO v_account_id;
        IF v_done THEN
            LEAVE sweep;
        END IF;

        SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
        START TRANSACTION;

        SELECT ledger_id INTO v_locked
        FROM ledger_account
        WHERE account_id = v_account_id
        FOR UPDATE;

        SELECT IF(open_positions > 0, maintenance_req - equity, 0) INTO v_shortfall
        FROM v_account_overview
        WHERE account_id = v_account_id;

        IF v_shortfall > 0 AND NOT EXISTS
            (SELECT 1 FROM margin_call WHERE open_account = v_account_id) THEN
            INSERT INTO margin_call (account_id, amount, deadline)
            VALUES (v_account_id, v_shortfall, DATE_ADD(CURDATE(), INTERVAL 3 DAY));
            SET p_calls_created = p_calls_created + 1;
        END IF;

        COMMIT;
    END LOOP;
    CLOSE candidates;

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('RISK', NULL, 'SUCCESS',
            CONCAT('Maintenance margin sweep: ', p_calls_created, ' call(s) raised'));
    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Close a margin call.
--   RESOLVE   -> only if equity is back above the maintenance requirement.
--   LIQUIDATE -> only if it is still below. Sells the largest position first,
--                and only as many shares as it takes for equity to cover the
--                INITIAL requirement of what is left; stopping at maintenance
--                would mean another call on the next price tick. If the client
--                still owes money when everything is sold, the account is
--                suspended until the debt is repaid.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_resolve_margin_call (
    IN p_call_id INT,
    IN p_action  VARCHAR(10)
)
BEGIN
    DECLARE v_account_id INT;
    DECLARE v_locked     INT;
    DECLARE v_status     VARCHAR(20);
    DECLARE v_equity     DECIMAL(15,2);
    DECLARE v_maint      DECIMAL(15,2);
    DECLARE v_initial    DECIMAL(15,2);
    DECLARE v_cash       DECIMAL(15,2);
    DECLARE v_stock_id   INT;
    DECLARE v_held       INT;
    DECLARE v_price      DECIMAL(10,2);
    DECLARE v_rate       DECIMAL(5,4);
    DECLARE v_qty        INT;
    DECLARE v_sold       INT DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF UPPER(p_action) NOT IN ('RESOLVE', 'LIQUIDATE') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Action must be RESOLVE or LIQUIDATE';
    END IF;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    SELECT account_id INTO v_account_id FROM margin_call WHERE call_id = p_call_id;

    IF v_account_id IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Unknown margin call';
    END IF;

    SELECT ledger_id INTO v_locked
    FROM ledger_account
    WHERE account_id = v_account_id
    FOR UPDATE;

    SELECT status INTO v_status FROM margin_call WHERE call_id = p_call_id FOR UPDATE;

    IF v_status <> 'OPEN' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Margin call is already closed';
    END IF;

    -- Hold the prices still while they decide what happens.
    SELECT STRAIGHT_JOIN COUNT(*) INTO v_locked
    FROM position p
    JOIN stock s ON s.stock_id = p.stock_id
    WHERE p.account_id = v_account_id
    FOR SHARE OF s;

    SELECT equity, maintenance_req, initial_req INTO v_equity, v_maint, v_initial
    FROM v_account_overview
    WHERE account_id = v_account_id;

    IF UPPER(p_action) = 'RESOLVE' THEN
        IF v_equity < v_maint THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Cannot resolve: account still below maintenance margin';
        END IF;

        UPDATE margin_call SET status = 'RESOLVED' WHERE call_id = p_call_id;

        INSERT INTO audit_log (category, ref_id, status, message)
        VALUES ('RISK', p_call_id, 'SUCCESS',
                CONCAT('Margin call ', p_call_id, ' resolved for account ', v_account_id));
    ELSE
        IF v_equity >= v_maint THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Cannot liquidate: account is back above maintenance margin';
        END IF;

        -- initial_req is 0 once everything is sold, perhaps by the client before this call.
        WHILE v_initial > 0 AND v_equity < v_initial DO
            SELECT p.stock_id, p.net_qty, s.current_price, s.initial_margin_rate
            INTO   v_stock_id, v_held, v_price, v_rate
            FROM position p
            JOIN stock s ON s.stock_id = p.stock_id
            WHERE p.account_id = v_account_id
            ORDER BY p.net_qty * s.current_price DESC, p.stock_id
            LIMIT 1;

            -- Selling at the market price leaves equity as it is and lowers the
            -- requirement by price x rate for each share.
            SET v_qty = LEAST(v_held, CEIL((v_initial - v_equity) / (v_price * v_rate)));

            INSERT INTO orders (account_id, stock_id, side, qty, price, source)
            VALUES (v_account_id, v_stock_id, 'SELL', v_qty, v_price, 'LIQUIDATION');
            INSERT INTO trade (order_id, qty, price)
            VALUES (LAST_INSERT_ID(), v_qty, v_price);
            SET v_sold = v_sold + v_qty;

            SELECT equity, initial_req INTO v_equity, v_initial
            FROM v_account_overview
            WHERE account_id = v_account_id;
        END WHILE;

        UPDATE margin_call SET status = 'LIQUIDATED' WHERE call_id = p_call_id;

        SELECT cash_bal INTO v_cash FROM ledger_account WHERE account_id = v_account_id;
        IF v_initial = 0 AND v_cash < 0 THEN
            UPDATE trading_account SET status = 'SUSPENDED' WHERE account_id = v_account_id;
        END IF;

        INSERT INTO audit_log (category, ref_id, status, message)
        VALUES ('RISK', p_call_id, 'SUCCESS',
                CONCAT('Margin call ', p_call_id, ' liquidated: sold ', v_sold,
                       ' share(s) for account ', v_account_id,
                       IF(v_initial = 0 AND v_cash < 0,
                          CONCAT('; client owes ', -v_cash, ', account suspended'), '')));
    END IF;

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Simulated market tick: every stock drifts within +/-1.5% and the price
-- journal fills up via trigger. Unrealised P&L is not stored: the views work it
-- out from the current price, so a tick never touches a client's rows.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_tick_prices ()
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;

    UPDATE stock
    SET current_price = GREATEST(
            ROUND(current_price * (1 + (RAND() * 0.03 - 0.015)), 2), 1.00);

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('MARKET', NULL, 'SUCCESS', 'Price tick applied');

    COMMIT;
END$$

CREATE PROCEDURE sp_get_login (
    IN  p_username      VARCHAR(50),
    OUT p_password_hash VARCHAR(255),
    OUT p_role          VARCHAR(10)
)
BEGIN
    SELECT password_hash, role INTO p_password_hash, p_role
    FROM app_user
    WHERE username = p_username;
END$$

DELIMITER ;
