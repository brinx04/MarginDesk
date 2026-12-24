"""Order placement and blotter queries."""

import time

from app import db, metrics


def blotter(side=None, status=None, limit=200):
    sql = "SELECT * FROM v_order_blotter"
    conditions, params = [], []
    if side in ("BUY", "SELL"):
        conditions.append("side = %s")
        params.append(side)
    if status in ("PENDING", "EXECUTED", "CANCELLED", "REJECTED"):
        conditions.append("status = %s")
        params.append(status)
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY placed_at DESC, order_id DESC LIMIT %s"
    params.append(limit)
    return db.query(sql, params)


def recent(limit=8):
    return db.query(
        "SELECT * FROM v_order_blotter ORDER BY placed_at DESC, order_id DESC LIMIT %s",
        (limit,))


def place(account_id, stock_id, side, qty, limit_price=None, client_key=None):
    """Execute an order through sp_place_order at the live market price.

    All validation (active account, margin, holdings, limit) lives in the
    database and surfaces here as an error. Repeating a client_key returns the
    first order instead of trading twice. Returns (order_id, executed_price).
    """
    begun = time.perf_counter()
    result = db.call_proc("sp_place_order", (
        account_id, stock_id, side, qty, limit_price, client_key, 0, 0))
    metrics.order_took((time.perf_counter() - begun) * 1000)
    return result[6], result[7]  # OUT p_order_id, OUT p_price


def cancel(order_id):
    db.call_proc("sp_cancel_order", (order_id,))


def stock_price(stock_id):
    row = db.query_one(
        "SELECT current_price FROM v_market WHERE stock_id = %s", (stock_id,))
    return row["current_price"] if row else None
