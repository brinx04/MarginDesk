from itertools import groupby

from flask import Blueprint, render_template

from app import db

bp = Blueprint("portfolio", __name__)


@bp.route("/portfolio")
def positions():
    rows = db.query("SELECT * FROM v_portfolio ORDER BY account_id, symbol")
    accounts = db.query("SELECT * FROM v_account_overview ORDER BY account_id")

    grouped = []
    for account_id, group in groupby(rows, key=lambda r: r["account_id"]):
        grouped.append((account_id, list(group)))

    totals = db.query_one("""
        SELECT COALESCE(SUM(invested_value), 0) AS invested,
               COALESCE(SUM(market_value), 0)   AS market_value,
               COALESCE(SUM(unrealized_pnl), 0) AS pnl,
               COUNT(*)                          AS positions
        FROM v_portfolio
    """)

    account_meta = {a["account_id"]: a for a in accounts}
    return render_template("portfolio.html",
                           grouped=grouped,
                           account_meta=account_meta,
                           totals=totals)
