-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 02_triggers.sql  --  business rules that live inside the database
--
-- trg_order_validate      BEFORE INSERT ON orders   (pre-trade risk checks)
-- trg_trade_settle        AFTER  INSERT ON trade    (position + ledger settlement)
-- trg_stock_price_history AFTER  UPDATE ON stock    (price journal)
-- trg_lab_block_margin    AFTER  INSERT ON lab_trade (transaction lab only)
-- ---------------------------------------------------------------------------

USE margin_trading_db;

DROP TRIGGER IF EXISTS trg_order_validate;
DROP TRIGGER IF EXISTS trg_trade_settle;
DROP TRIGGER IF EXISTS trg_stock_price_history;
DROP TRIGGER IF EXISTS trg_lab_block_margin;

DELIMITER $$

-- ---------------------------------------------------------------------------
-- 1) Pre-trade validation. An order never reaches the book unless:
--    - the account exists and is ACTIVE
--    - BUY : order value fits inside available margin
--    - SELL: the account actually holds enough of the stock
-- Rejections are raised with SIGNAL so the calling transaction fails cleanly.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_order_validate
BEFORE INSERT ON orders
FOR EACH ROW
BEGIN
    DECLARE v_status   VARCHAR(20)   DEFAULT NULL;
    DECLARE v_avail    DECIMAL(15,2) DEFAULT 0.00;
    DECLARE v_held_qty INT           DEFAULT 0;

    SELECT status INTO v_status
    FROM trading_account
    WHERE account_id = NEW.account_id;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: unknown trading account';
    END IF;

    IF v_status <> 'ACTIVE' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order rejected: account is not active';
    END IF;

    IF NEW.side = 'BUY' THEN
        SELECT COALESCE(avail_margin, 0) INTO v_avail
        FROM ledger_account
        WHERE account_id = NEW.account_id;

        IF v_avail < (NEW.qty * NEW.price) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Order rejected: insufficient available margin';
        END IF;
    END IF;

    IF NEW.side = 'SELL' THEN
        SELECT COALESCE(SUM(net_qty), 0) INTO v_held_qty
        FROM position
        WHERE account_id = NEW.account_id
          AND stock_id   = NEW.stock_id;

        IF v_held_qty < NEW.qty THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Order rejected: insufficient holdings to sell';
        END IF;
    END IF;
END$$

-- ---------------------------------------------------------------------------
-- 2) Settlement. A trade (fill) is the financial event:
--    BUY : upsert the position with a weighted-average cost,
--          block margin in the ledger.
--    SELL: shrink the position (drop the row when flat),
--          release margin back to the ledger.
--
-- Ledger figures are read into locals first, then written once -- avoids
-- depending on MySQL's left-to-right evaluation of SET clauses.
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_trade_settle
AFTER INSERT ON trade
FOR EACH ROW
BEGIN
    DECLARE v_account_id INT;
    DECLARE v_stock_id   INT;
    DECLARE v_side       VARCHAR(4);
    DECLARE v_cash       DECIMAL(15,2);
    DECLARE v_used       DECIMAL(15,2);
    DECLARE v_trade_val  DECIMAL(15,2);
    DECLARE v_new_used   DECIMAL(15,2);

    SELECT o.account_id, o.stock_id, o.side
    INTO   v_account_id, v_stock_id, v_side
    FROM   orders o
    WHERE  o.order_id = NEW.order_id;

    SET v_trade_val = NEW.qty * NEW.price;

    SELECT cash_bal, margin_used
    INTO   v_cash, v_used
    FROM   ledger_account
    WHERE  account_id = v_account_id;

    IF v_side = 'BUY' THEN
        -- Weighted average cost. In ON DUPLICATE KEY UPDATE the assignments
        -- run left to right, so avg_price must be computed while net_qty
        -- still holds the OLD quantity.
        INSERT INTO position (account_id, stock_id, net_qty, avg_price, unrealized_pnl)
        VALUES (v_account_id, v_stock_id, NEW.qty, NEW.price, 0.00)
        ON DUPLICATE KEY UPDATE
            avg_price = ROUND(
                (avg_price * net_qty + NEW.price * NEW.qty) / (net_qty + NEW.qty), 2),
            net_qty   = net_qty + NEW.qty;

        SET v_new_used = v_used + v_trade_val;

        UPDATE ledger_account
        SET margin_used  = v_new_used,
            avail_margin = v_cash - v_new_used
        WHERE account_id = v_account_id;

    ELSEIF v_side = 'SELL' THEN
        UPDATE position
        SET net_qty = net_qty - NEW.qty
        WHERE account_id = v_account_id
          AND stock_id   = v_stock_id;

        -- A flat position is removed entirely; a lingering zero-qty row
        -- would let the SELL validation pass on thin air next time.
        DELETE FROM position
        WHERE account_id = v_account_id
          AND stock_id   = v_stock_id
          AND net_qty   <= 0;

        SET v_new_used = GREATEST(v_used - v_trade_val, 0);

        UPDATE ledger_account
        SET margin_used  = v_new_used,
            avail_margin = v_cash - v_new_used
        WHERE account_id = v_account_id;
    END IF;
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
-- 4) Lab only: a fill blocks margin on the run's own ledger, so demo A1 can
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
