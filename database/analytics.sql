-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- analytics.sql — the query library behind the Analytics page
-- (same set as app/services/analytics.py, in CLI form)
-- ---------------------------------------------------------------------------

USE margin_trading_db;

-- 1. Margin utilisation above 50% -------------------------------------------
SELECT l.account_id, u.name AS client,
       l.cash_bal, l.margin_used,
       ROUND(l.margin_used / l.cash_bal * 100, 1) AS utilisation_pct
FROM ledger_account l
JOIN trading_account ta ON ta.account_id = l.account_id
JOIN user u             ON u.user_id = ta.user_id
WHERE l.margin_used > l.cash_bal * 0.5
ORDER BY utilisation_pct DESC;

-- 2. Sector-wise exposure of the client book --------------------------------
SELECT * FROM v_sector_exposure ORDER BY market_value DESC;

-- 3. Clients with open margin calls -----------------------------------------
SELECT * FROM v_open_margin_calls ORDER BY deadline;

-- 4. Dormant accounts (never placed an order — anti-join) -------------------
SELECT ta.account_id, u.name AS client, ta.opened_at
FROM trading_account ta
JOIN user u ON u.user_id = ta.user_id
LEFT JOIN orders o ON o.account_id = ta.account_id
WHERE o.order_id IS NULL;

-- 5. Orders without a fill --------------------------------------------------
SELECT o.order_id, u.name AS client, s.symbol, o.side, o.qty,
       o.price, o.status, o.placed_at
FROM orders o
JOIN stock s            ON s.stock_id = o.stock_id
JOIN trading_account ta ON ta.account_id = o.account_id
JOIN user u             ON u.user_id = ta.user_id
WHERE o.order_id NOT IN (SELECT order_id FROM trade)
ORDER BY o.placed_at DESC;

-- 6. Diversified accounts (more than one stock held) ------------------------
SELECT p.account_id, u.name AS client,
       COUNT(DISTINCT p.stock_id) AS distinct_stocks,
       ROUND(SUM(p.net_qty * s.current_price), 2) AS book_value
FROM position p
JOIN stock s            ON s.stock_id = p.stock_id
JOIN trading_account ta ON ta.account_id = p.account_id
JOIN user u             ON u.user_id = ta.user_id
GROUP BY p.account_id, u.name
HAVING COUNT(DISTINCT p.stock_id) > 1
ORDER BY distinct_stocks DESC;

-- 7. Volume-weighted average trade price per account ------------------------
SELECT o.account_id, u.name AS client,
       SUM(t.qty)                                  AS shares_traded,
       ROUND(SUM(t.qty * t.price) / SUM(t.qty), 2) AS vwap
FROM trade t
JOIN orders o           ON o.order_id = t.order_id
JOIN trading_account ta ON ta.account_id = o.account_id
JOIN user u             ON u.user_id = ta.user_id
GROUP BY o.account_id, u.name
ORDER BY shares_traded DESC;

-- 8. Full trade journal (five-table join) -----------------------------------
SELECT t.trade_id, u.name AS client, s.symbol, o.side,
       t.qty, t.price, ROUND(t.qty * t.price, 2) AS value, t.executed_at
FROM trade t
JOIN orders o           ON o.order_id = t.order_id
JOIN trading_account ta ON ta.account_id = o.account_id
JOIN user u             ON u.user_id = ta.user_id
JOIN stock s            ON s.stock_id = o.stock_id
ORDER BY t.executed_at DESC
LIMIT 40;

-- 9. Turnover per account ---------------------------------------------------
SELECT o.account_id, u.name AS client,
       COUNT(t.trade_id)              AS fills,
       ROUND(SUM(t.qty * t.price), 2) AS gross_turnover
FROM trade t
JOIN orders o           ON o.order_id = t.order_id
JOIN trading_account ta ON ta.account_id = o.account_id
JOIN user u             ON u.user_id = ta.user_id
GROUP BY o.account_id, u.name
ORDER BY gross_turnover DESC;

-- 10. Stocks priced above the market average (scalar subquery) --------------
SELECT symbol, company_name, sector, current_price,
       ROUND((SELECT AVG(current_price) FROM stock), 2) AS market_avg
FROM stock
WHERE current_price > (SELECT AVG(current_price) FROM stock)
ORDER BY current_price DESC;

-- 11. Today's movers vs previous close --------------------------------------
SELECT symbol, company_name, prev_close, current_price,
       ROUND(current_price - prev_close, 2)                      AS move,
       ROUND((current_price - prev_close) / prev_close * 100, 2) AS pct_chg
FROM stock
ORDER BY pct_chg DESC;

-- 12. Cash flow per account (conditional aggregation) -----------------------
SELECT ct.account_id, u.name AS client,
       SUM(CASE WHEN ct.txn_type = 'DEPOSIT'    THEN ct.amount ELSE 0 END) AS deposits,
       SUM(CASE WHEN ct.txn_type = 'WITHDRAWAL' THEN ct.amount ELSE 0 END) AS withdrawals,
       SUM(CASE WHEN ct.txn_type = 'DEPOSIT'    THEN ct.amount
                ELSE -ct.amount END)                                       AS net_flow
FROM cash_transaction ct
JOIN trading_account ta ON ta.account_id = ct.account_id
JOIN user u             ON u.user_id = ta.user_id
GROUP BY ct.account_id, u.name
ORDER BY net_flow DESC;

-- 13. Largest positions on the book -----------------------------------------
SELECT account_id, client_name, symbol, net_qty, avg_price,
       current_price, market_value, unrealized_pnl, pnl_pct
FROM v_portfolio
ORDER BY market_value DESC
LIMIT 10;

-- 14. Recent price ticks (trigger-maintained journal) -----------------------
SELECT ph.captured_at, s.symbol, ph.price
FROM price_history ph
JOIN stock s ON s.stock_id = ph.stock_id
ORDER BY ph.price_id DESC
LIMIT 36;
