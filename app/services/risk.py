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
    """Every account, closest to a margin call first."""
    return db.query("""
        SELECT account_id, client_name, status, equity, loan, market_value, maintenance_req,
               ROUND(market_value / NULLIF(GREATEST(equity, 0), 0), 2)            AS leverage,
               ROUND(maintenance_req / NULLIF(GREATEST(equity, 0), 0) * 100, 1)   AS used_pct
        FROM v_account_overview
        ORDER BY market_value = 0, equity <= 0 DESC, used_pct DESC, account_id
    """)


def shock(fall_pct):
    """What a fall of every price by fall_pct percent would do, before any selling."""
    return db.query("""
        SELECT account_id, client_name, equity_after, requirement_after,
               equity_after < requirement_after  AS called,
               GREATEST(-equity_after, 0)        AS firm_loss
        FROM (
            SELECT account_id, client_name,
                   ROUND(equity - market_value * %(fall)s / 100, 2)       AS equity_after,
                   ROUND(maintenance_req * (100 - %(fall)s) / 100, 2)     AS requirement_after
            FROM v_account_overview
            WHERE open_positions > 0
        ) t
        WHERE equity_after < requirement_after
        ORDER BY equity_after - requirement_after
    """, {"fall": fall_pct})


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
