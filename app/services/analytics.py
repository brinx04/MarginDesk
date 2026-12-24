"""Curated analytical queries, runnable from the Analytics page.

Each entry is a named, read-only query. The route only ever executes SQL
from this registry (never user input), so the page is injection-safe.
The same set ships as database/analytics.sql for CLI use.
"""

from app import db

QUERIES = [
    {
        "key": "margin-utilisation",
        "title": "Margin utilisation above 50%",
        "blurb": "Accounts with more than half their capital blocked against positions.",
        "sql": """
            SELECT l.account_id, u.name AS client,
                   l.cash_bal, l.margin_used,
                   ROUND(l.margin_used / l.cash_bal * 100, 1) AS utilisation_pct
            FROM ledger_account l
            JOIN trading_account ta ON ta.account_id = l.account_id
            JOIN user u             ON u.user_id = ta.user_id
            WHERE l.margin_used > l.cash_bal * 0.5
            ORDER BY utilisation_pct DESC
        """,
    },
    {
        "key": "sector-exposure",
        "title": "Sector-wise exposure of the client book",
        "blurb": "Where client money is concentrated, via the v_sector_exposure view.",
        "sql": "SELECT * FROM v_sector_exposure ORDER BY market_value DESC",
    },
    {
        "key": "open-margin-calls",
        "title": "Clients with open margin calls",
        "blurb": "The risk desk worklist, joined across four tables.",
        "sql": "SELECT * FROM v_open_margin_calls ORDER BY deadline",
    },
    {
        "key": "dormant-accounts",
        "title": "Dormant accounts",
        "blurb": "Trading accounts that have never placed an order (anti-join).",
        "sql": """
            SELECT ta.account_id, u.name AS client, ta.opened_at
            FROM trading_account ta
            JOIN user u ON u.user_id = ta.user_id
            LEFT JOIN orders o ON o.account_id = ta.account_id
            WHERE o.order_id IS NULL
        """,
    },
    {
        "key": "unfilled-orders",
        "title": "Orders without a fill",
        "blurb": "Resting or cancelled orders -- everything with no trade against it.",
        "sql": """
            SELECT o.order_id, u.name AS client, s.symbol, o.side, o.qty,
                   o.price, o.status, o.placed_at
            FROM orders o
            JOIN stock s            ON s.stock_id = o.stock_id
            JOIN trading_account ta ON ta.account_id = o.account_id
            JOIN user u             ON u.user_id = ta.user_id
            WHERE o.order_id NOT IN (SELECT order_id FROM trade)
            ORDER BY o.placed_at DESC
        """,
    },
    {
        "key": "diversification",
        "title": "Diversified accounts",
        "blurb": "Accounts holding more than one stock, with position counts.",
        "sql": """
            SELECT p.account_id, u.name AS client,
                   COUNT(DISTINCT p.stock_id) AS distinct_stocks,
                   ROUND(SUM(p.net_qty * s.current_price), 2) AS book_value
            FROM position p
            JOIN stock s            ON s.stock_id = p.stock_id
            JOIN trading_account ta ON ta.account_id = p.account_id
            JOIN user u             ON u.user_id = ta.user_id
            GROUP BY p.account_id, u.name
            HAVING COUNT(DISTINCT p.stock_id) > 1
            ORDER BY distinct_stocks DESC
        """,
    },
    {
        "key": "vwap",
        "title": "Volume-weighted average trade price per account",
        "blurb": "Classic aggregate: SUM(qty x price) / SUM(qty) across every fill.",
        "sql": """
            SELECT o.account_id, u.name AS client,
                   SUM(t.qty)                                   AS shares_traded,
                   ROUND(SUM(t.qty * t.price) / SUM(t.qty), 2)  AS vwap
            FROM trade t
            JOIN orders o           ON o.order_id = t.order_id
            JOIN trading_account ta ON ta.account_id = o.account_id
            JOIN user u             ON u.user_id = ta.user_id
            GROUP BY o.account_id, u.name
            ORDER BY shares_traded DESC
        """,
    },
    {
        "key": "trade-journal",
        "title": "Full trade journal",
        "blurb": "Every fill with client, stock and value -- a five-table join.",
        "sql": """
            SELECT t.trade_id, u.name AS client, s.symbol, o.side,
                   t.qty, t.price, ROUND(t.qty * t.price, 2) AS value,
                   t.executed_at
            FROM trade t
            JOIN orders o           ON o.order_id = t.order_id
            JOIN trading_account ta ON ta.account_id = o.account_id
            JOIN user u             ON u.user_id = ta.user_id
            JOIN stock s            ON s.stock_id = o.stock_id
            ORDER BY t.executed_at DESC
            LIMIT 40
        """,
    },
    {
        "key": "turnover",
        "title": "Turnover per account",
        "blurb": "Trade count and gross traded value, most active first.",
        "sql": """
            SELECT o.account_id, u.name AS client,
                   COUNT(t.trade_id)                 AS fills,
                   ROUND(SUM(t.qty * t.price), 2)    AS gross_turnover
            FROM trade t
            JOIN orders o           ON o.order_id = t.order_id
            JOIN trading_account ta ON ta.account_id = o.account_id
            JOIN user u             ON u.user_id = ta.user_id
            GROUP BY o.account_id, u.name
            ORDER BY gross_turnover DESC
        """,
    },
    {
        "key": "above-average",
        "title": "Stocks priced above the market average",
        "blurb": "Scalar subquery in the WHERE clause.",
        "sql": """
            SELECT symbol, company_name, sector, current_price,
                   ROUND((SELECT AVG(current_price) FROM stock), 2) AS market_avg
            FROM stock
            WHERE current_price > (SELECT AVG(current_price) FROM stock)
            ORDER BY current_price DESC
        """,
    },
    {
        "key": "day-movers",
        "title": "Today's movers",
        "blurb": "Percent change against previous close, best to worst.",
        "sql": """
            SELECT symbol, company_name, prev_close, current_price,
                   ROUND(current_price - prev_close, 2)                      AS move,
                   ROUND((current_price - prev_close) / prev_close * 100, 2) AS pct_chg
            FROM stock
            ORDER BY pct_chg DESC
        """,
    },
    {
        "key": "cash-flow",
        "title": "Cash flow per account",
        "blurb": "Deposits vs withdrawals with a conditional-aggregation pivot.",
        "sql": """
            SELECT ct.account_id, u.name AS client,
                   SUM(CASE WHEN ct.txn_type = 'DEPOSIT'    THEN ct.amount ELSE 0 END) AS deposits,
                   SUM(CASE WHEN ct.txn_type = 'WITHDRAWAL' THEN ct.amount ELSE 0 END)
                       AS withdrawals,
                   SUM(CASE WHEN ct.txn_type = 'DEPOSIT'    THEN ct.amount
                            ELSE -ct.amount END)                                       AS net_flow
            FROM cash_transaction ct
            JOIN trading_account ta ON ta.account_id = ct.account_id
            JOIN user u             ON u.user_id = ta.user_id
            GROUP BY ct.account_id, u.name
            ORDER BY net_flow DESC
        """,
    },
    {
        "key": "biggest-positions",
        "title": "Largest positions on the book",
        "blurb": "Top 10 by market value from the v_portfolio view.",
        "sql": """
            SELECT account_id, client_name, symbol, net_qty, avg_price,
                   current_price, market_value, unrealized_pnl, pnl_pct
            FROM v_portfolio
            ORDER BY market_value DESC
            LIMIT 10
        """,
    },
    {
        "key": "price-path",
        "title": "Recent price ticks",
        "blurb": "Latest rows from the trigger-maintained price_history journal.",
        "sql": """
            SELECT ph.captured_at, s.symbol, ph.price
            FROM price_history ph
            JOIN stock s ON s.stock_id = ph.stock_id
            ORDER BY ph.price_id DESC
            LIMIT 36
        """,
    },
]

_BY_KEY = {q["key"]: q for q in QUERIES}


def get(key):
    return _BY_KEY.get(key)


def run(key):
    """Execute a registry query; returns (query_meta, rows)."""
    meta = _BY_KEY.get(key)
    if meta is None:
        return None, []
    return meta, db.query(meta["sql"])
