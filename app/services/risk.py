"""Risk desk: margin calls, leverage and exposure."""

from app import db


def open_calls():
    return db.query("SELECT * FROM v_open_margin_calls ORDER BY deadline")


def call_history(limit=20):
    return db.query("""
        SELECT mc.call_id, mc.account_id, u.name AS client_name,
               mc.amount, mc.deadline, mc.status, mc.created_at
        FROM margin_call mc
        JOIN trading_account ta ON ta.account_id = mc.account_id
        JOIN user u             ON u.user_id = ta.user_id
        WHERE mc.status <> 'OPEN'
        ORDER BY mc.created_at DESC
        LIMIT %s
    """, (limit,))


def leverage_table():
    """Margin utilisation per account, worst first."""
    return db.query("""
        SELECT account_id, client_name, risk_level, status,
               cash_bal, margin_used, avail_margin, market_value,
               ROUND(margin_used / NULLIF(cash_bal, 0) * 100, 1) AS utilisation_pct,
               ROUND(market_value * 0.25, 2)                     AS maintenance_req
        FROM v_account_overview
        ORDER BY utilisation_pct DESC
    """)


def sector_exposure():
    return db.query("SELECT * FROM v_sector_exposure ORDER BY market_value DESC")


def reconciliation():
    """Ledger figures beside the same figures rebuilt; differences must be 0."""
    return db.query("SELECT * FROM v_reconciliation ORDER BY account_id")


def scan():
    """Run the maintenance sweep; returns the number of new calls raised."""
    result = db.call_proc("sp_scan_margin_calls", (0,))
    return result[0]


def close_call(call_id, action):
    db.call_proc("sp_resolve_margin_call", (call_id, action))
