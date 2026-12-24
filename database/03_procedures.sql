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
-- sp_resolve_margin_call  close a call (resolve or liquidate)
-- sp_tick_prices          simulated market move
--
-- Every procedure that writes uses an EXIT HANDLER so a failure anywhere
-- rolls the whole unit back and re-raises the original error (RESIGNAL).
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

DELIMITER $$

-- ---------------------------------------------------------------------------
-- Place and execute an order as one atomic unit:
--   lock ledger row -> read the live price -> insert order (validation trigger)
--   -> insert trade (settlement trigger) -> audit.
-- The caller never supplies a price; the fill price is returned in p_price.
-- A refused order is rolled back and then recorded in audit_log.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_place_order (
    IN  p_account_id INT,
    IN  p_stock_id   INT,
    IN  p_side       VARCHAR(4),
    IN  p_qty        INT,
    OUT p_order_id   INT,
    OUT p_price      DECIMAL(10,2)
)
BEGIN
    DECLARE v_locked INT;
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

    START TRANSACTION;

    -- Serialise on the account's ledger row.
    SELECT ledger_id INTO v_locked
    FROM ledger_account
    WHERE account_id = p_account_id
    FOR UPDATE;

    -- FOR SHARE, so a concurrent sp_tick_prices cannot move it mid-order.
    SELECT current_price INTO p_price
    FROM stock
    WHERE stock_id = p_stock_id
    FOR SHARE;

    IF p_price IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: unknown stock';
    END IF;

    INSERT INTO orders (account_id, stock_id, side, qty, price)
    VALUES (p_account_id, p_stock_id, p_side, p_qty, p_price);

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
-- Funds in. Always accepted, including from a suspended client who owes money.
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

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('CASH', p_account_id, 'SUCCESS',
            CONCAT('Deposit of ', p_amount, ' into account ', p_account_id));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Funds out. Only free (unblocked) margin of an active account can leave.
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

    IF v_avail < p_amount THEN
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
-- Maintenance-margin sweep. Rule: free margin must stay above 25% of the
-- current market value of open long positions. Accounts in breach (and
-- without an existing OPEN call) get a margin call for the shortfall,
-- with a T+3 deadline.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_scan_margin_calls (
    OUT p_calls_created INT
)
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    INSERT INTO margin_call (account_id, amount, deadline, status)
    SELECT l.account_id,
           ROUND(req.maintenance - l.avail_margin, 2),
           DATE_ADD(CURDATE(), INTERVAL 3 DAY),
           'OPEN'
    FROM ledger_account l
    JOIN (
        SELECT p.account_id,
               SUM(p.net_qty * s.current_price) * 0.25 AS maintenance
        FROM position p
        JOIN stock s ON s.stock_id = p.stock_id
        WHERE p.net_qty > 0
        GROUP BY p.account_id
    ) req ON req.account_id = l.account_id
    LEFT JOIN margin_call mc
           ON mc.account_id = l.account_id AND mc.status = 'OPEN'
    WHERE mc.call_id IS NULL
      AND l.avail_margin < req.maintenance;

    SET p_calls_created = ROW_COUNT();

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('RISK', NULL, 'SUCCESS',
            CONCAT('Maintenance margin sweep: ', p_calls_created, ' call(s) raised'));

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- Close a margin call.
--   RESOLVE   -> client topped up; call only closes if the shortfall is gone.
--   LIQUIDATE -> broker steps in; call marked LIQUIDATED and the trading
--                account suspended. (Force-selling the book is left as a
--                documented simplification.)
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_resolve_margin_call (
    IN p_call_id INT,
    IN p_action  VARCHAR(10)
)
BEGIN
    DECLARE v_account_id INT;
    DECLARE v_status     VARCHAR(20);
    DECLARE v_avail      DECIMAL(15,2);
    DECLARE v_maint      DECIMAL(15,2);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT account_id, status INTO v_account_id, v_status
    FROM margin_call
    WHERE call_id = p_call_id
    FOR UPDATE;

    IF v_account_id IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Unknown margin call';
    END IF;

    IF v_status <> 'OPEN' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Margin call is already closed';
    END IF;

    IF UPPER(p_action) = 'RESOLVE' THEN
        SELECT l.avail_margin,
               COALESCE(SUM(p.net_qty * s.current_price), 0) * 0.25
        INTO v_avail, v_maint
        FROM ledger_account l
        LEFT JOIN position p ON p.account_id = l.account_id AND p.net_qty > 0
        LEFT JOIN stock s    ON s.stock_id = p.stock_id
        WHERE l.account_id = v_account_id
        GROUP BY l.avail_margin;

        IF v_avail < v_maint THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Cannot resolve: account still below maintenance margin';
        END IF;

        UPDATE margin_call SET status = 'RESOLVED' WHERE call_id = p_call_id;

        INSERT INTO audit_log (category, ref_id, status, message)
        VALUES ('RISK', p_call_id, 'SUCCESS',
                CONCAT('Margin call ', p_call_id, ' resolved for account ', v_account_id));

    ELSEIF UPPER(p_action) = 'LIQUIDATE' THEN
        UPDATE margin_call SET status = 'LIQUIDATED' WHERE call_id = p_call_id;

        UPDATE trading_account SET status = 'SUSPENDED' WHERE account_id = v_account_id;

        INSERT INTO audit_log (category, ref_id, status, message)
        VALUES ('RISK', p_call_id, 'SUCCESS',
                CONCAT('Margin call ', p_call_id, ' liquidated; account ',
                       v_account_id, ' suspended'));
    ELSE
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Action must be RESOLVE or LIQUIDATE';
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

    START TRANSACTION;

    UPDATE stock
    SET current_price = GREATEST(
            ROUND(current_price * (1 + (RAND() * 0.03 - 0.015)), 2), 1.00);

    INSERT INTO audit_log (category, ref_id, status, message)
    VALUES ('MARKET', NULL, 'SUCCESS', 'Price tick applied');

    COMMIT;
END$$

DELIMITER ;
