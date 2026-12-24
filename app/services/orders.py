"""Order placement and blotter queries."""

from app import db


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


def place(account_id, stock_id, side, qty):
    """Execute an order through sp_place_order at the live market price.

    The client never chooses the price: sp_place_order reads
    stock.current_price inside its transaction and returns what it filled at.
    All validation (active account, margin, holdings) lives in the database:
    trg_order_validate raises a SIGNAL that surfaces here as an error.
    Returns (order_id, executed_price).
    """
    result = db.call_proc("sp_place_order",
                          (account_id, stock_id, side, qty, 0, 0))
    return result[4], result[5]  # OUT p_order_id, OUT p_price


def cancel(order_id):
    db.call_proc("sp_cancel_order", (order_id,))


def stock_price(stock_id):
    row = db.query_one(
        "SELECT current_price FROM stock WHERE stock_id = %s", (stock_id,))
    return row["current_price"] if row else None
