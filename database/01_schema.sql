-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 01_schema.sql  --  tables, keys, constraints, indexes
--
-- Target: MySQL 8.4 LTS (InnoDB, CHECK constraints enforced)
-- Run order: 01 -> 02 -> 03 -> 04 -> 05, or use scripts/init_db.py
-- ---------------------------------------------------------------------------

CREATE DATABASE IF NOT EXISTS margin_trading_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_0900_ai_ci;

USE margin_trading_db;

-- Drop in reverse dependency order so the script is rerunnable.
DROP TABLE IF EXISTS app_user;
DROP TABLE IF EXISTS lab_run;
DROP TABLE IF EXISTS lab_trade;
DROP TABLE IF EXISTS lab_order;
DROP TABLE IF EXISTS lab_ledger;
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS cash_transaction;
DROP TABLE IF EXISTS price_history;
DROP TABLE IF EXISTS margin_call;
DROP TABLE IF EXISTS position;
DROP TABLE IF EXISTS trade;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS stock;
DROP TABLE IF EXISTS ledger_account;
DROP TABLE IF EXISTS demat_account;
DROP TABLE IF EXISTS trading_account;
DROP TABLE IF EXISTS user;

-- ---------------------------------------------------------------------------
-- Clients
-- ---------------------------------------------------------------------------

CREATE TABLE user (
    user_id     INT          NOT NULL AUTO_INCREMENT,
    name        VARCHAR(100) NOT NULL,
    email       VARCHAR(100) NOT NULL,
    phone       VARCHAR(15)  NOT NULL,
    pan_no      CHAR(10)     NOT NULL,
    created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id),
    UNIQUE KEY uq_user_email (email),
    UNIQUE KEY uq_user_phone (phone),
    UNIQUE KEY uq_user_pan   (pan_no)
) ENGINE=InnoDB;

-- One trading account per client (1:1 in this system, enforced UNIQUE).
CREATE TABLE trading_account (
    account_id  INT      NOT NULL AUTO_INCREMENT,
    user_id     INT      NOT NULL,
    status      ENUM('ACTIVE','SUSPENDED','CLOSED') NOT NULL DEFAULT 'ACTIVE',
    risk_level  ENUM('LOW','MEDIUM','HIGH')         NOT NULL DEFAULT 'MEDIUM',
    opened_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (account_id),
    UNIQUE KEY uq_tacct_user (user_id),
    CONSTRAINT fk_tacct_user FOREIGN KEY (user_id) REFERENCES user (user_id)
) ENGINE=InnoDB AUTO_INCREMENT=101;

-- Demat account holds the securities; DP/BO ids mimic NSDL/CDSL identifiers.
CREATE TABLE demat_account (
    demat_id  INT         NOT NULL AUTO_INCREMENT,
    user_id   INT         NOT NULL,
    dp_id     VARCHAR(20) NOT NULL,
    bo_id     VARCHAR(20) NOT NULL,

    PRIMARY KEY (demat_id),
    UNIQUE KEY uq_demat_user (user_id),
    UNIQUE KEY uq_demat_bo   (dp_id, bo_id),
    CONSTRAINT fk_demat_user FOREIGN KEY (user_id) REFERENCES user (user_id)
) ENGINE=InnoDB AUTO_INCREMENT=201;

-- Funds ledger, one row per account. This row is also the account's lock:
-- everything that changes an account's money or positions locks it first.
--
--   cash_bal     = deposits - withdrawals + realised P&L. Negative means the
--                  client owes the firm (a loss larger than their free cash).
--   margin_used  = the client's own money blocked in open positions; the firm
--                  lends the rest of the cost
--   avail_margin = free margin. Generated, so it cannot disagree with the other
--                  two. It may be negative, which blocks buying and withdrawing.
CREATE TABLE ledger_account (
    ledger_id    INT           NOT NULL AUTO_INCREMENT,
    account_id   INT           NOT NULL,
    cash_bal     DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    margin_used  DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    realized_pnl DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    avail_margin DECIMAL(15,2) GENERATED ALWAYS AS (cash_bal - margin_used) STORED,

    PRIMARY KEY (ledger_id),
    UNIQUE KEY uq_ledger_account (account_id),
    CONSTRAINT fk_ledger_account FOREIGN KEY (account_id) REFERENCES trading_account (account_id),
    CONSTRAINT chk_ledger_used CHECK (margin_used >= 0)
) ENGINE=InnoDB AUTO_INCREMENT=301;

-- ---------------------------------------------------------------------------
-- Market
-- ---------------------------------------------------------------------------

CREATE TABLE stock (
    stock_id      INT           NOT NULL AUTO_INCREMENT,
    symbol        VARCHAR(12)   NOT NULL,
    company_name  VARCHAR(100)  NOT NULL,
    sector        VARCHAR(50)   NULL,
    current_price DECIMAL(10,2) NOT NULL,
    prev_close    DECIMAL(10,2) NULL,
    -- House margin rates. A buyer puts up the initial rate; the account's equity
    -- must then stay above the maintenance rate of the market value.
    initial_margin_rate     DECIMAL(5,4) NOT NULL DEFAULT 0.5000,
    maintenance_margin_rate DECIMAL(5,4) NOT NULL DEFAULT 0.2500,

    PRIMARY KEY (stock_id),
    UNIQUE KEY uq_stock_symbol (symbol),
    CONSTRAINT chk_stock_price CHECK (current_price > 0),
    CONSTRAINT chk_stock_rates CHECK (maintenance_margin_rate > 0
        AND maintenance_margin_rate <= initial_margin_rate AND initial_margin_rate <= 1)
) ENGINE=InnoDB;

-- Every price change is journaled here by trg_stock_price_history,
-- so intraday movement can be charted / audited.
CREATE TABLE price_history (
    price_id    BIGINT        NOT NULL AUTO_INCREMENT,
    stock_id    INT           NOT NULL,
    price       DECIMAL(10,2) NOT NULL,
    captured_at DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (price_id),
    KEY idx_pricehist_stock (stock_id, captured_at),
    CONSTRAINT fk_pricehist_stock FOREIGN KEY (stock_id) REFERENCES stock (stock_id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Trading
-- ---------------------------------------------------------------------------

-- Named `orders` (plural) on purpose: ORDER is a reserved word in SQL and a
-- table called `order` needs backticks in every single query.
CREATE TABLE orders (
    order_id   INT           NOT NULL AUTO_INCREMENT,
    account_id INT           NOT NULL,
    stock_id   INT           NOT NULL,
    side       ENUM('BUY','SELL') NOT NULL,
    qty        INT           NOT NULL,
    price      DECIMAL(10,2) NOT NULL,
    status     ENUM('PENDING','EXECUTED','CANCELLED','REJECTED') NOT NULL DEFAULT 'PENDING',
    placed_at  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    margin_rate  DECIMAL(5,4) NOT NULL DEFAULT 1,  -- initial rate when placed, set by trigger
    source       ENUM('CLIENT','LIQUIDATION') NOT NULL DEFAULT 'CLIENT',
    filled_qty   INT         NOT NULL DEFAULT 0,   -- kept by trg_trade_settle
    last_fill_at DATETIME    NULL,
    client_key   CHAR(36)    NULL,     -- the caller's id for this request, so a repeat is harmless

    PRIMARY KEY (order_id),
    UNIQUE KEY uq_orders_client_key (account_id, client_key),   -- also serves account_id lookups
    KEY idx_orders_stock   (stock_id),
    KEY idx_orders_status  (status),
    KEY idx_orders_placed  (placed_at),   -- newest first, for the blotter
    CONSTRAINT fk_orders_account FOREIGN KEY (account_id) REFERENCES trading_account (account_id),
    CONSTRAINT fk_orders_stock   FOREIGN KEY (stock_id)   REFERENCES stock (stock_id),
    CONSTRAINT chk_orders_qty   CHECK (qty > 0),
    CONSTRAINT chk_orders_price CHECK (price > 0),
    CONSTRAINT chk_orders_filled CHECK (filled_qty BETWEEN 0 AND qty)
) ENGINE=InnoDB AUTO_INCREMENT=5001;

-- A trade is an execution (fill) of an order. Inserting a trade is what
-- moves the position and the ledger -- see trg_trade_settle.
CREATE TABLE trade (
    trade_id    INT           NOT NULL AUTO_INCREMENT,
    order_id    INT           NOT NULL,
    qty         INT           NOT NULL,
    price       DECIMAL(10,2) NOT NULL,
    executed_at DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (trade_id),
    KEY idx_trade_order (order_id),
    CONSTRAINT fk_trade_order FOREIGN KEY (order_id) REFERENCES orders (order_id),
    CONSTRAINT chk_trade_qty   CHECK (qty > 0),
    CONSTRAINT chk_trade_price CHECK (price > 0)
) ENGINE=InnoDB AUTO_INCREMENT=9001;

-- One row per (account, stock). Maintained exclusively by trg_trade_settle;
-- the application never writes this table directly. A closed position is
-- deleted. The exact cost is stored, not a rounded average: the average is
-- cost_basis / net_qty, worked out only for display.
CREATE TABLE position (
    position_id    INT           NOT NULL AUTO_INCREMENT,
    account_id     INT           NOT NULL,
    stock_id       INT           NOT NULL,
    net_qty        INT           NOT NULL,
    cost_basis     DECIMAL(15,2) NOT NULL,
    margin_blocked DECIMAL(15,2) NOT NULL,   -- the client's own money in cost_basis

    PRIMARY KEY (position_id),
    UNIQUE KEY uq_position_acct_stock (account_id, stock_id),
    KEY idx_position_stock (stock_id),
    CONSTRAINT fk_position_account FOREIGN KEY (account_id) REFERENCES trading_account (account_id),
    CONSTRAINT fk_position_stock   FOREIGN KEY (stock_id)   REFERENCES stock (stock_id),
    CONSTRAINT chk_position_qty  CHECK (net_qty > 0),
    CONSTRAINT chk_position_cost CHECK (margin_blocked BETWEEN 0 AND cost_basis)
) ENGINE=InnoDB AUTO_INCREMENT=601;

-- ---------------------------------------------------------------------------
-- Risk & funds movement
-- ---------------------------------------------------------------------------

CREATE TABLE margin_call (
    call_id    INT           NOT NULL AUTO_INCREMENT,
    account_id INT           NOT NULL,
    amount     DECIMAL(15,2) NOT NULL,
    deadline   DATE          NOT NULL,
    status     ENUM('OPEN','RESOLVED','LIQUIDATED') NOT NULL DEFAULT 'OPEN',
    created_at DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    open_account INT GENERATED ALWAYS AS (IF(status = 'OPEN', account_id, NULL)) STORED,

    PRIMARY KEY (call_id),
    UNIQUE KEY uq_mcall_one_open (open_account),   -- one open call per account
    KEY idx_mcall_account (account_id),
    KEY idx_mcall_status  (status),
    CONSTRAINT fk_mcall_account FOREIGN KEY (account_id) REFERENCES trading_account (account_id),
    CONSTRAINT chk_mcall_amount CHECK (amount > 0)
) ENGINE=InnoDB AUTO_INCREMENT=701;

-- Append-only money journal (triggers refuse UPDATE and DELETE). Every change
-- to cash_bal has a row here, so the ledger can be rebuilt from it.
CREATE TABLE cash_transaction (
    txn_id     INT           NOT NULL AUTO_INCREMENT,
    account_id INT           NOT NULL,
    txn_type   ENUM('DEPOSIT','WITHDRAWAL','REALISED_PROFIT','REALISED_LOSS') NOT NULL,
    amount     DECIMAL(15,2) NOT NULL,
    balance_after DECIMAL(15,2) NOT NULL,
    trade_id   INT           NULL,       -- the sale that produced a profit or loss
    note       VARCHAR(200)  NULL,
    created_at DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (txn_id),
    KEY idx_cashtxn_account (account_id),
    CONSTRAINT fk_cashtxn_account FOREIGN KEY (account_id) REFERENCES trading_account (account_id),
    UNIQUE KEY uq_cashtxn_trade (trade_id),
    CONSTRAINT fk_cashtxn_trade FOREIGN KEY (trade_id) REFERENCES trade (trade_id),
    CONSTRAINT chk_cashtxn_amount CHECK (amount > 0),
    CONSTRAINT chk_cashtxn_trade
        CHECK ((trade_id IS NOT NULL) = (txn_type IN ('REALISED_PROFIT','REALISED_LOSS')))
) ENGINE=InnoDB;

-- Append-only record of operations, written by the stored procedures.
CREATE TABLE audit_log (
    log_id     INT          NOT NULL AUTO_INCREMENT,
    category   VARCHAR(20)  NOT NULL,   -- ORDER / CASH / RISK / MARKET / CLIENT
    ref_id     VARCHAR(40)  NULL,       -- id of the row the event refers to
    status     VARCHAR(20)  NOT NULL,   -- EXECUTED / CANCELLED / REJECTED / SUCCESS
    message    VARCHAR(500) NOT NULL,
    created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (log_id),
    KEY idx_audit_category (category),
    KEY idx_audit_time     (created_at)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Transaction lab
--
-- The demos break ledgers on purpose, so they get their own. Each run inserts
-- one lab_ledger row, works on it, and deletes it (orders and trades cascade).
-- Nothing outside the lab reads these tables.
-- ---------------------------------------------------------------------------

CREATE TABLE lab_ledger (
    run_id       CHAR(32)      NOT NULL,
    cash_bal     DECIMAL(15,2) NOT NULL,
    margin_used  DECIMAL(15,2) NOT NULL,
    avail_margin DECIMAL(15,2) NOT NULL,

    PRIMARY KEY (run_id),
    CONSTRAINT chk_lab_avail CHECK (avail_margin >= 0)
) ENGINE=InnoDB;

CREATE TABLE lab_order (
    order_id INT           NOT NULL AUTO_INCREMENT,
    run_id   CHAR(32)      NOT NULL,
    symbol   VARCHAR(12)   NOT NULL,
    qty      INT           NOT NULL,
    price    DECIMAL(10,2) NOT NULL,

    PRIMARY KEY (order_id),
    KEY idx_laborder_run (run_id),
    CONSTRAINT fk_laborder_run FOREIGN KEY (run_id) REFERENCES lab_ledger (run_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_lab_qty   CHECK (qty > 0),
    CONSTRAINT chk_lab_price CHECK (price > 0)
) ENGINE=InnoDB;

CREATE TABLE lab_trade (
    trade_id INT           NOT NULL AUTO_INCREMENT,
    order_id INT           NOT NULL,
    qty      INT           NOT NULL,
    price    DECIMAL(10,2) NOT NULL,

    PRIMARY KEY (trade_id),
    KEY idx_labtrade_order (order_id),
    CONSTRAINT fk_labtrade_order FOREIGN KEY (order_id) REFERENCES lab_order (order_id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- Finished runs. A visitor's cookie holds the run_id of their own results.
CREATE TABLE lab_run (
    run_id     CHAR(32)     NOT NULL,
    code       CHAR(2)      NOT NULL,
    status     VARCHAR(20)  NOT NULL,
    headline   VARCHAR(300) NOT NULL,
    result     JSON         NOT NULL,
    created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (run_id),
    KEY idx_labrun_time (created_at)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- People who may sign in. Added with scripts/add_user.py; none are seeded.
-- ---------------------------------------------------------------------------
CREATE TABLE app_user (
    username      VARCHAR(50)  NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          ENUM('VIEWER','OPERATOR') NOT NULL DEFAULT 'VIEWER',
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (username)
) ENGINE=InnoDB;
