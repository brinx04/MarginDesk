-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 02_triggers.sql  --  business rules that live inside the database
--
-- trg_order_validate      BEFORE INSERT ON orders   (pre-trade risk checks)
-- trg_trade_settle        AFTER  INSERT ON trade    (position + ledger settlement)
-- trg_stock_price_history AFTER  UPDATE ON stock    (price journal)
-- trg_*_no_update/_delete BEFORE UPDATE/DELETE on trade, cash_transaction and
--                         audit_log (append-only: correct with a new row)
-- trg_lab_block_margin    AFTER  INSERT ON lab_trade (transaction lab only)
-- ---------------------------------------------------------------------------

USE margin_trading_db;

DROP TRIGGER IF EXISTS trg_order_validate;
DROP TRIGGER IF EXISTS trg_trade_settle;
DROP TRIGGER IF EXISTS trg_stock_price_history;
DROP TRIGGER IF EXISTS trg_lab_block_margin;
DROP TRIGGER IF EXISTS trg_trade_no_update;
DROP TRIGGER IF EXISTS trg_trade_no_delete;
DROP TRIGGER IF EXISTS trg_cash_transaction_no_update;
DROP TRIGGER IF EXISTS trg_cash_transaction_no_delete;
DROP TRIGGER IF EXISTS trg_audit_log_no_update;
DROP TRIGGER IF EXISTS trg_audit_log_no_delete;

DELIMITER $$

-- ---------------------------------------------------------------------------
-- 1) Pre-trade validation. An order never reaches the book unless:
--    - the account exists and is ACTIVE
--    - BUY : order value fits inside free margin
--    - SELL: the account actually holds enough of the stock
--
-- The account's ledger row is locked first, whoever inserts the order, so the
-- answer cannot change before the caller's transaction ends.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_order_validate
BEFORE INSERT ON orders
FOR EACH ROW
BEGIN
    DECLARE v_status   VARCHAR(20)   DEFAULT NULL;
    DECLARE v_avail    DECIMAL(15,2) DEFAULT 0.00;
    DECLARE v_held_qty INT           DEFAULT 0;

    SELECT avail_margin INTO v_avail
    FROM ledger_account
    WHERE account_id = NEW.account_id
    FOR UPDATE;

    SELECT status INTO v_status
    FROM trading_account
    WHERE account_id = NEW.account_id
    FOR SHARE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: unknown trading account';
    END IF;

    IF v_status <> 'ACTIVE' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: account is not active';
    END IF;

    IF NEW.side = 'BUY' AND v_avail < NEW.qty * NEW.price THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: insufficient available margin';
    END IF;

    IF NEW.side = 'SELL' THEN
        SELECT net_qty INTO v_held_qty
        FROM position
        WHERE account_id = NEW.account_id
          AND stock_id   = NEW.stock_id
        FOR UPDATE;

        IF v_held_qty < NEW.qty THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Order rejected: insufficient holdings to sell';
        END IF;
    END IF;
END$$

-- ---------------------------------------------------------------------------
-- 2) Settlement. A trade (fill) is the financial event:
--    BUY : the cost joins the position and the same amount of cash is blocked.
--    SELL: the sold shares leave at average cost, that much margin is released,
--          and proceeds minus cost is posted to cash as realised profit or loss.
--
-- Always true afterwards: margin_used = SUM(cost_basis) of the account.
--
-- Locks are taken in the order ledger -> order -> position, here and in every
-- procedure. Each read below is a locking read, so it sees the latest committed
-- row even if the caller's transaction started long ago.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_trade_settle
AFTER INSERT ON trade
FOR EACH ROW
BEGIN
    DECLARE v_account_id INT;
    DECLARE v_stock_id   INT;
    DECLARE v_side       VARCHAR(4);
    DECLARE v_status     VARCHAR(20);
    DECLARE v_unfilled   INT;
    DECLARE v_limit      DECIMAL(10,2);
    DECLARE v_cash       DECIMAL(15,2);
    DECLARE v_avail      DECIMAL(15,2);
    DECLARE v_held       INT           DEFAULT 0;
    DECLARE v_cost       DECIMAL(15,2) DEFAULT 0.00;
    DECLARE v_value      DECIMAL(15,2);
    DECLARE v_relieved   DECIMAL(15,2);
    DECLARE v_pnl        DECIMAL(15,2);

    SET v_value = NEW.qty * NEW.price;

    SELECT account_id INTO v_account_id
    FROM orders
    WHERE order_id = NEW.order_id;

    SELECT cash_bal, avail_margin INTO v_cash, v_avail
    FROM ledger_account
    WHERE account_id = v_account_id
    FOR UPDATE;

    SELECT stock_id, side, status, qty - filled_qty, price
    INTO   v_stock_id, v_side, v_status, v_unfilled, v_limit
    FROM   orders
    WHERE  order_id = NEW.order_id
    FOR UPDATE;

    IF v_status <> 'PENDING' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Fill rejected: order is not open';
    END IF;

    IF NEW.qty > v_unfilled THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Fill rejected: more than the order has left';
    END IF;

    IF (v_side = 'BUY' AND NEW.price > v_limit) OR (v_side = 'SELL' AND NEW.price < v_limit) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Fill rejected: price is worse than the order allows';
    END IF;

    IF v_side = 'BUY' THEN
        -- Checked again here: a resting order may fill long after validation.
        IF v_avail < v_value THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Fill rejected: insufficient available margin';
        END IF;

        INSERT INTO position (account_id, stock_id, net_qty, cost_basis)
        VALUES (v_account_id, v_stock_id, NEW.qty, v_value)
        ON DUPLICATE KEY UPDATE
            net_qty    = net_qty    + NEW.qty,
            cost_basis = cost_basis + v_value;

        UPDATE ledger_account
        SET margin_used = margin_used + v_value
        WHERE account_id = v_account_id;
    ELSE
        SELECT net_qty, cost_basis INTO v_held, v_cost
        FROM position
        WHERE account_id = v_account_id
          AND stock_id   = v_stock_id
        FOR UPDATE;

        IF v_held < NEW.qty THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Fill rejected: insufficient holdings to sell';
        END IF;

        IF v_held = NEW.qty THEN
            SET v_relieved = v_cost;             -- nothing left behind
            DELETE FROM position
            WHERE account_id = v_account_id AND stock_id = v_stock_id;
        ELSE
            -- Average cost, rounded half-up once. The cast keeps 16 decimal
            -- places in the division, so no rounding happens before ROUND.
            SET v_relieved = ROUND(CAST(v_cost AS DECIMAL(27,12)) * NEW.qty / v_held, 2);
            UPDATE position
            SET net_qty    = net_qty    - NEW.qty,
                cost_basis = cost_basis - v_relieved
            WHERE account_id = v_account_id AND stock_id = v_stock_id;
        END IF;

        SET v_pnl = v_value - v_relieved;

        UPDATE ledger_account
        SET margin_used  = margin_used  - v_relieved,
            cash_bal     = cash_bal     + v_pnl,
            realized_pnl = realized_pnl + v_pnl
        WHERE account_id = v_account_id;

        IF v_pnl <> 0 THEN
            INSERT INTO cash_transaction
                (account_id, txn_type, amount, balance_after, trade_id, note, created_at)
            VALUES (v_account_id, IF(v_pnl > 0, 'REALISED_PROFIT', 'REALISED_LOSS'),
                    ABS(v_pnl), v_cash + v_pnl, NEW.trade_id,
                    CONCAT('Sold ', NEW.qty, ' of order ', NEW.order_id), NEW.executed_at);
        END IF;
    END IF;

    UPDATE orders
    SET status       = IF(filled_qty + NEW.qty = qty, 'EXECUTED', status),
        filled_qty   = filled_qty + NEW.qty,
        last_fill_at = NEW.executed_at
    WHERE order_id = NEW.order_id;
END$$

-- ---------------------------------------------------------------------------
-- 3) Price journal. Any price movement on stock is captured, giving the
--    analytics page an intraday history without the app doing extra work.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_stock_price_history
AFTER UPDATE ON stock
FOR EACH ROW
BEGIN
    IF NEW.current_price <> OLD.current_price THEN
        INSERT INTO price_history (stock_id, price)
        VALUES (NEW.stock_id, NEW.current_price);
    END IF;
END$$

-- ---------------------------------------------------------------------------
-- 4) Append-only records. History is corrected with a new row, never edited.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_trade_no_update BEFORE UPDATE ON trade FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trade is append-only'$$

CREATE TRIGGER trg_trade_no_delete BEFORE DELETE ON trade FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trade is append-only'$$

CREATE TRIGGER trg_cash_transaction_no_update BEFORE UPDATE ON cash_transaction FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'cash_transaction is append-only'$$

CREATE TRIGGER trg_cash_transaction_no_delete BEFORE DELETE ON cash_transaction FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'cash_transaction is append-only'$$

CREATE TRIGGER trg_audit_log_no_update BEFORE UPDATE ON audit_log FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_log is append-only'$$

CREATE TRIGGER trg_audit_log_no_delete BEFORE DELETE ON audit_log FOR EACH ROW
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_log is append-only'$$

-- ---------------------------------------------------------------------------
-- 5) Lab only: a fill blocks margin on the run's own ledger, so demo A1 can
--    show a trigger committing with the transaction that fired it.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_lab_block_margin
AFTER INSERT ON lab_trade
FOR EACH ROW
    UPDATE lab_ledger l
    JOIN lab_order o ON o.run_id = l.run_id
    SET l.margin_used  = l.margin_used  + NEW.qty * NEW.price,
        l.avail_margin = l.avail_margin - NEW.qty * NEW.price
    WHERE o.order_id = NEW.order_id$$

DELIMITER ;
