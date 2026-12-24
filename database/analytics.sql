-- The query library behind the Analytics page (app/services/analytics.py), for
-- the mysql CLI. tests/test_web.py checks that the two sets are the same.

USE margin_trading_db;

-- 1. Margin utilisation above 50%
SELECT account_id, client_name, cash_bal, margin_used,
       ROUND(margin_used / cash_bal * 100, 1) AS utilisation_pct
FROM v_account_overview
WHERE cash_bal > 0 AND margin_used > cash_bal * 0.5
ORDER BY utilisation_pct DESC;

-- 2. Sector-wise exposure of the client book
SELECT * FROM v_sector_exposure ORDER BY market_value DESC;

-- 3. Clients with open margin calls
SELECT * FROM v_open_margin_calls ORDER BY deadline;

-- 4. Dormant accounts
SELECT a.account_id, a.client_name, a.opened_at
FROM v_client_register a
WHERE NOT EXISTS (SELECT 1 FROM v_order_blotter o
                  WHERE o.account_id = a.account_id);

-- 5. Orders without a fill
SELECT order_id, client_name, symbol, side, qty, price, status, placed_at
FROM v_order_blotter
WHERE filled_qty = 0
ORDER BY placed_at DESC
LIMIT 200;

-- 6. Diversified accounts
SELECT account_id, client_name,
       COUNT(*) AS distinct_stocks, SUM(market_value) AS book_value
FROM v_portfolio
GROUP BY account_id, client_name
HAVING COUNT(*) > 1
ORDER BY distinct_stocks DESC, book_value DESC;

-- 7. Volume-weighted average trade price per account
SELECT account_id, client_name, SUM(qty) AS shares_traded,
       ROUND(SUM(value) / SUM(qty), 2) AS vwap
FROM v_trade_journal
GROUP BY account_id, client_name
ORDER BY shares_traded DESC;

-- 8. Latest trades
SELECT trade_id, client_name, symbol, side, qty, price, value, executed_at
FROM v_trade_journal
ORDER BY trade_id DESC
LIMIT 40;

-- 9. Turnover per account
SELECT account_id, client_name, COUNT(*) AS fills, SUM(value) AS gross_turnover
FROM v_trade_journal
GROUP BY account_id, client_name
ORDER BY gross_turnover DESC;

-- 10. Stocks priced above the market average
SELECT symbol, company_name, sector, current_price,
       ROUND((SELECT AVG(current_price) FROM v_market), 2) AS market_avg
FROM v_market
WHERE current_price > (SELECT AVG(current_price) FROM v_market)
ORDER BY current_price DESC;

-- 11. Today's movers
SELECT symbol, company_name, prev_close, current_price, day_move, day_chg
FROM v_market
ORDER BY day_chg DESC;

-- 12. Cash flow per account
SELECT account_id, client_name,
       SUM(IF(txn_type = 'DEPOSIT',    amount, 0)) AS deposits,
       SUM(IF(txn_type = 'WITHDRAWAL', amount, 0)) AS withdrawals,
       SUM(CASE txn_type WHEN 'REALISED_PROFIT' THEN amount
                         WHEN 'REALISED_LOSS'   THEN -amount
                         ELSE 0 END)               AS realised_pnl
FROM v_cash_journal
GROUP BY account_id, client_name
ORDER BY account_id;

-- 13. Largest positions on the book
SELECT account_id, client_name, symbol, net_qty, avg_price,
       current_price, market_value, unrealized_pnl, pnl_pct
FROM v_portfolio
ORDER BY market_value DESC
LIMIT 10;

-- 14. Recent price ticks
SELECT captured_at, symbol, price
FROM v_price_ticks
ORDER BY price_id DESC
LIMIT 36;
