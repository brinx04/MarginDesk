"""Curated analytical queries, runnable from the Analytics page.

Each entry is a named, read-only query. The route only ever executes SQL
from this registry (never user input), so the page is injection-safe.
database/analytics.sql is the same set for the mysql CLI; a test keeps them equal.
"""

from app import db

QUERIES = [
    {
        "key": "margin-utilisation",
        "title": "Margin utilisation above 50%",
        "blurb": "Accounts with more than half their cash blocked against positions.",
        "sql": """
            SELECT account_id, client_name, cash_bal, margin_used,
                   ROUND(margin_used / cash_bal * 100, 1) AS utilisation_pct
            FROM v_account_overview
            WHERE cash_bal > 0 AND margin_used > cash_bal * 0.5
            ORDER BY utilisation_pct DESC
        """,
    },
    {
        "key": "sector-exposure",
        "title": "Sector-wise exposure of the client book",
        "blurb": "Where client money is concentrated.",
        "sql": """
            SELECT * FROM v_sector_exposure ORDER BY market_value DESC
        """,
    },
    {
        "key": "open-margin-calls",
        "title": "Clients with open margin calls",
        "blurb": "The risk desk worklist.",
        "sql": """
            SELECT * FROM v_open_margin_calls ORDER BY deadline
        """,
    },
    {
        "key": "dormant-accounts",
        "title": "Dormant accounts",
        "blurb": "Trading accounts that have never placed an order (anti-join).",
        "sql": """
            SELECT a.account_id, a.client_name, a.opened_at
            FROM v_client_register a
            WHERE NOT EXISTS (SELECT 1 FROM v_order_blotter o
                              WHERE o.account_id = a.account_id)
        """,
    },
    {
        "key": "unfilled-orders",
        "title": "Orders without a fill",
        "blurb": "Resting or cancelled orders: everything with no trade against it.",
        "sql": """
            SELECT order_id, client_name, symbol, side, qty, price, status, placed_at
            FROM v_order_blotter
            WHERE filled_qty = 0
            ORDER BY placed_at DESC
            LIMIT 200
        """,
    },
    {
        "key": "diversification",
        "title": "Diversified accounts",
        "blurb": "Accounts holding more than one stock.",
        "sql": """
            SELECT account_id, client_name,
                   COUNT(*) AS distinct_stocks, SUM(market_value) AS book_value
            FROM v_portfolio
            GROUP BY account_id, client_name
            HAVING COUNT(*) > 1
            ORDER BY distinct_stocks DESC, book_value DESC
        """,
    },
    {
        "key": "vwap",
        "title": "Volume-weighted average trade price per account",
        "blurb": "SUM(qty x price) / SUM(qty) across every fill.",
        "sql": """
            SELECT account_id, client_name, SUM(qty) AS shares_traded,
                   ROUND(SUM(value) / SUM(qty), 2) AS vwap
            FROM v_trade_journal
            GROUP BY account_id, client_name
            ORDER BY shares_traded DESC
        """,
    },
    {
        "key": "trade-journal",
        "title": "Latest trades",
        "blurb": "The 40 most recent fills, a five-table join.",
        "sql": """
            SELECT trade_id, client_name, symbol, side, qty, price, value, executed_at
            FROM v_trade_journal
            ORDER BY trade_id DESC
            LIMIT 40
        """,
    },
    {
        "key": "turnover",
        "title": "Turnover per account",
        "blurb": "Trade count and gross traded value, most active first.",
        "sql": """
            SELECT account_id, client_name, COUNT(*) AS fills, SUM(value) AS gross_turnover
            FROM v_trade_journal
            GROUP BY account_id, client_name
            ORDER BY gross_turnover DESC
        """,
    },
    {
        "key": "above-average",
        "title": "Stocks priced above the market average",
        "blurb": "A scalar subquery.",
        "sql": """
            SELECT symbol, company_name, sector, current_price,
                   ROUND((SELECT AVG(current_price) FROM v_market), 2) AS market_avg
            FROM v_market
            WHERE current_price > (SELECT AVG(current_price) FROM v_market)
            ORDER BY current_price DESC
        """,
    },
    {
        "key": "day-movers",
        "title": "Today's movers",
        "blurb": "Current price against the previous close.",
        "sql": """
            SELECT symbol, company_name, prev_close, current_price, day_move, day_chg
            FROM v_market
            ORDER BY day_chg DESC
        """,
    },
    {
        "key": "cash-flow",
        "title": "Cash flow per account",
        "blurb": "Money in and out, and what trading added (conditional aggregation).",
        "sql": """
            SELECT account_id, client_name,
                   SUM(IF(txn_type = 'DEPOSIT',    amount, 0)) AS deposits,
                   SUM(IF(txn_type = 'WITHDRAWAL', amount, 0)) AS withdrawals,
                   SUM(CASE txn_type WHEN 'REALISED_PROFIT' THEN amount
                                     WHEN 'REALISED_LOSS'   THEN -amount
                                     ELSE 0 END)               AS realised_pnl
            FROM v_cash_journal
            GROUP BY account_id, client_name
            ORDER BY account_id
        """,
    },
    {
        "key": "biggest-positions",
        "title": "Largest positions on the book",
        "blurb": "Top ten by market value.",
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
        "blurb": "The journal kept by trg_stock_price_history.",
        "sql": """
            SELECT captured_at, symbol, price
            FROM v_price_ticks
            ORDER BY price_id DESC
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
