"""Market data and the simulated price feed."""

from app import db


def watchlist():
    return db.query("SELECT * FROM v_market ORDER BY symbol")


def tick():
    """One simulated market tick: prices drift."""
    db.call_proc("sp_tick_prices")
