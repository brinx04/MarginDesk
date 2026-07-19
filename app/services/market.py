"""Market data and the simulated price feed."""

from app import db


def watchlist():
    return db.query("""
        SELECT stock_id, symbol, company_name, sector, current_price, prev_close,
               ROUND(current_price - prev_close, 2)                        AS day_move,
               ROUND((current_price - prev_close) / prev_close * 100, 2)   AS day_chg
        FROM stock
        ORDER BY symbol
    """)


def tick():
    """One simulated market tick: prices drift, positions get marked."""
    db.call_proc("sp_tick_prices")


def recent_ticks(limit=30):
    return db.query("""
        SELECT ph.captured_at, s.symbol, ph.price
        FROM price_history ph
        JOIN stock s ON s.stock_id = ph.stock_id
        ORDER BY ph.price_id DESC
        LIMIT %s
    """, (limit,))
