"""Market data and the simulated price feed."""

from app import db


def watchlist():
    return db.query("""
        SELECT stock_id, symbol, company_name, sector, current_price, prev_close,
               initial_margin_rate, maintenance_margin_rate,
               ROUND(current_price - prev_close, 2)                        AS day_move,
               ROUND((current_price - prev_close) / prev_close * 100, 2)   AS day_chg
        FROM stock
        ORDER BY symbol
    """)


def tick():
    """One simulated market tick: prices drift."""
    db.call_proc("sp_tick_prices")
