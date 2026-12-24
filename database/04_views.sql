-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 04_views.sql  --  reporting layer consumed by the web app and analytics
-- ---------------------------------------------------------------------------

USE margin_trading_db;

DROP VIEW IF EXISTS v_account_overview;
DROP VIEW IF EXISTS v_portfolio;
DROP VIEW IF EXISTS v_order_blotter;
DROP VIEW IF EXISTS v_sector_exposure;
DROP VIEW IF EXISTS v_open_margin_calls;
DROP VIEW IF EXISTS v_reconciliation;
DROP VIEW IF EXISTS v_client_register;
DROP VIEW IF EXISTS v_market;
DROP VIEW IF EXISTS v_trade_journal;
DROP VIEW IF EXISTS v_account_turnover;
DROP VIEW IF EXISTS v_cash_journal;
DROP VIEW IF EXISTS v_margin_calls;
DROP VIEW IF EXISTS v_price_ticks;

-- One row per trading account with its owner, ledger and margin position.
--
--   equity          what the client would have if everything were sold now
--                   = cash_bal + unrealised P&L = market value - loan + spare cash
--   loan            the part of the cost that the client's cash does not cover
--   free_margin     what the client may spend or withdraw
--   maintenance_req equity below this raises a margin call
CREATE VIEW v_account_overview AS
SELECT ta.account_id,
       u.user_id,
       u.name                                        AS client_name,
       ta.status,
       ta.risk_level,
       l.cash_bal,
       l.margin_used,
       l.avail_margin,
       l.realized_pnl,
       COALESCE(b.market_value, 0)                   AS market_value,
       COALESCE(b.unrealized_pnl, 0)                 AS unrealized_pnl,
       COALESCE(b.open_positions, 0)                 AS open_positions,
       l.cash_bal + COALESCE(b.unrealized_pnl, 0)    AS equity,
       GREATEST(COALESCE(b.cost_basis, 0) - l.cash_bal, 0)       AS loan,
       l.avail_margin + LEAST(COALESCE(b.unrealized_pnl, 0), 0)  AS free_margin,
       COALESCE(b.initial_req, 0)                    AS initial_req,
       COALESCE(b.maintenance_req, 0)                AS maintenance_req
FROM trading_account ta
JOIN user u            ON u.user_id = ta.user_id
JOIN ledger_account l  ON l.account_id = ta.account_id
LEFT JOIN (
    SELECT p.account_id,
           SUM(p.cost_basis)                                    AS cost_basis,
           SUM(p.net_qty * s.current_price)                     AS market_value,
           SUM(p.net_qty * s.current_price - p.cost_basis)      AS unrealized_pnl,
           SUM(ROUND(p.net_qty * s.current_price * s.initial_margin_rate, 2))
                                                                AS initial_req,
           SUM(ROUND(p.net_qty * s.current_price * s.maintenance_margin_rate, 2))
                                                                AS maintenance_req,
           COUNT(*)                                             AS open_positions
    FROM position p
    JOIN stock s ON s.stock_id = p.stock_id
    GROUP BY p.account_id
) b ON b.account_id = ta.account_id;

-- Live positions with mark-to-market P&L.
CREATE VIEW v_portfolio AS
SELECT p.position_id,
       p.account_id,
       u.name                                              AS client_name,
       s.stock_id,
       s.symbol,
       s.company_name,
       s.sector,
       p.net_qty,
       ROUND(p.cost_basis / p.net_qty, 2)                  AS avg_price,
       s.current_price,
       p.cost_basis                                        AS invested_value,
       ROUND(p.net_qty * s.current_price, 2)               AS market_value,
       p.net_qty * s.current_price - p.cost_basis          AS unrealized_pnl,
       ROUND((p.net_qty * s.current_price - p.cost_basis)
             / NULLIF(p.cost_basis, 0) * 100, 2)           AS pnl_pct
FROM position p
JOIN stock s           ON s.stock_id = p.stock_id
JOIN trading_account ta ON ta.account_id = p.account_id
JOIN user u            ON u.user_id = ta.user_id
WHERE p.net_qty > 0;

-- The order blotter: every order with its fill summary. STRAIGHT_JOIN
-- keeps orders first, so the newest come from idx_orders_placed. Without it a change
-- in table statistics can make MySQL start from the accounts and sort every order.
CREATE VIEW v_order_blotter AS
SELECT o.order_id,
       o.account_id,
       u.name                                   AS client_name,
       s.symbol,
       s.company_name,
       o.side,
       o.qty,
       o.price,
       ROUND(o.qty * o.price, 2)                AS order_value,
       o.status,
       o.placed_at,
       o.filled_qty,
       o.last_fill_at
FROM orders o
STRAIGHT_JOIN stock s            ON s.stock_id = o.stock_id
STRAIGHT_JOIN trading_account ta ON ta.account_id = o.account_id
STRAIGHT_JOIN user u             ON u.user_id = ta.user_id;

-- Where the firm's client money is concentrated, by sector.
CREATE VIEW v_sector_exposure AS
SELECT s.sector,
       COUNT(DISTINCT s.stock_id)                    AS stocks_held,
       SUM(p.net_qty)                                AS total_qty,
       ROUND(SUM(p.net_qty * s.current_price), 2)    AS market_value,
       ROUND(100 * SUM(p.net_qty * s.current_price)
                 / SUM(SUM(p.net_qty * s.current_price)) OVER (), 1) AS pct_of_book
FROM position p
JOIN stock s ON s.stock_id = p.stock_id
WHERE p.net_qty > 0
GROUP BY s.sector;

-- Risk desk worklist: open calls with context to act on them.
CREATE VIEW v_open_margin_calls AS
SELECT mc.call_id,
       mc.account_id,
       u.name                                  AS client_name,
       ta.risk_level,
       mc.amount,
       mc.deadline,
       DATEDIFF(mc.deadline, CURDATE())        AS days_left,
       a.equity,
       a.maintenance_req,
       a.maintenance_req - a.equity            AS shortfall_now,
       mc.created_at
FROM margin_call mc
JOIN trading_account ta ON ta.account_id = mc.account_id
JOIN user u             ON u.user_id = ta.user_id
JOIN v_account_overview a ON a.account_id = mc.account_id
WHERE mc.status = 'OPEN';

-- Each ledger figure next to the same figure rebuilt from other tables. Every
-- difference must be zero. scripts/check_accounts.py goes further and replays
-- the trades themselves.
CREATE VIEW v_reconciliation AS
SELECT l.account_id,
       u.name                                        AS client_name,
       l.cash_bal,
       COALESCE(j.cash, 0)                           AS journal_cash,
       l.cash_bal - COALESCE(j.cash, 0)              AS cash_diff,
       l.realized_pnl,
       COALESCE(j.pnl, 0)                            AS journal_pnl,
       l.realized_pnl - COALESCE(j.pnl, 0)           AS pnl_diff,
       l.margin_used,
       COALESCE(p.blocked, 0)                        AS position_margin,
       l.margin_used - COALESCE(p.blocked, 0)        AS margin_diff
FROM ledger_account l
JOIN trading_account ta ON ta.account_id = l.account_id
JOIN user u             ON u.user_id = ta.user_id
LEFT JOIN (
    SELECT account_id,
           SUM(IF(txn_type IN ('DEPOSIT','REALISED_PROFIT'), amount, -amount)) AS cash,
           SUM(CASE txn_type WHEN 'REALISED_PROFIT' THEN amount
                             WHEN 'REALISED_LOSS'   THEN -amount ELSE 0 END)   AS pnl
    FROM cash_transaction
    GROUP BY account_id
) j ON j.account_id = l.account_id
LEFT JOIN (
    SELECT account_id, SUM(margin_blocked) AS blocked
    FROM position
    GROUP BY account_id
) p ON p.account_id = l.account_id;

-- ---------------------------------------------------------------------------
-- The application's database user can read views and nothing else, so each
-- table a page needs has a view that exposes only the columns it shows.
-- ---------------------------------------------------------------------------

CREATE VIEW v_client_register AS
SELECT a.*, u.email, u.phone, u.pan_no, d.dp_id, d.bo_id, ta.opened_at
FROM v_account_overview a
JOIN trading_account ta   ON ta.account_id = a.account_id
JOIN user u               ON u.user_id = a.user_id
LEFT JOIN demat_account d ON d.user_id = a.user_id;

CREATE VIEW v_market AS
SELECT stock_id, symbol, company_name, sector, current_price, prev_close,
       initial_margin_rate, maintenance_margin_rate,
       ROUND(current_price - prev_close, 2)                      AS day_move,
       ROUND((current_price - prev_close) / prev_close * 100, 2) AS day_chg
FROM stock;

-- STRAIGHT_JOIN starts from trade. Left alone, the optimizer starts from the
-- accounts and joins every trade ever made to show the latest 40.
CREATE VIEW v_trade_journal AS
SELECT t.trade_id, o.order_id, o.account_id, u.name AS client_name, s.symbol, o.side,
       t.qty, t.price, t.qty * t.price AS value, t.executed_at
FROM trade t
STRAIGHT_JOIN orders o           ON o.order_id = t.order_id
STRAIGHT_JOIN trading_account ta ON ta.account_id = o.account_id
STRAIGHT_JOIN user u             ON u.user_id = ta.user_id
STRAIGHT_JOIN stock s            ON s.stock_id = o.stock_id;

-- Adds up the trades first, so names are looked up once per account, not per trade.
CREATE VIEW v_account_turnover AS
SELECT x.account_id, u.name AS client_name, x.fills, x.shares_traded, x.gross_turnover
FROM (
    SELECT o.account_id, COUNT(*) AS fills, SUM(t.qty) AS shares_traded,
           SUM(t.qty * t.price) AS gross_turnover
    FROM trade t
    STRAIGHT_JOIN orders o ON o.order_id = t.order_id
    GROUP BY o.account_id
) x
JOIN trading_account ta ON ta.account_id = x.account_id
JOIN user u             ON u.user_id = ta.user_id;

CREATE VIEW v_cash_journal AS
SELECT ct.txn_id, ct.account_id, u.name AS client_name, ct.txn_type, ct.amount,
       ct.balance_after, ct.note, ct.created_at
FROM cash_transaction ct
JOIN trading_account ta ON ta.account_id = ct.account_id
JOIN user u             ON u.user_id = ta.user_id;

CREATE VIEW v_margin_calls AS
SELECT mc.call_id, mc.account_id, u.name AS client_name, mc.amount, mc.deadline,
       mc.status, mc.created_at
FROM margin_call mc
JOIN trading_account ta ON ta.account_id = mc.account_id
JOIN user u             ON u.user_id = ta.user_id;

CREATE VIEW v_price_ticks AS
SELECT ph.price_id, ph.captured_at, s.symbol, ph.price
FROM price_history ph
JOIN stock s ON s.stock_id = ph.stock_id;
