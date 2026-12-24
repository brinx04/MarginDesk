import mysql.connector
from flask import Blueprint, flash, redirect, render_template, url_for

from app import db
from app.errors import user_message
from app.services import clients, market, orders, risk

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    firm = db.query_one("""
        SELECT SUM(cash_bal)       AS total_cash,
               SUM(margin_used)    AS total_used,
               SUM(free_margin)    AS total_avail,
               COALESCE(SUM(realized_pnl), 0) AS total_realized
        FROM v_account_overview
    """)
    book = db.query_one("""
        SELECT COALESCE(SUM(market_value), 0)   AS market_value,
               COALESCE(SUM(unrealized_pnl), 0) AS unrealized_pnl,
               COUNT(*)                         AS open_positions
        FROM v_portfolio
    """)
    open_calls = db.query_one(
        "SELECT COUNT(*) AS c FROM v_open_margin_calls")["c"]

    return render_template(
        "dashboard.html",
        firm=firm,
        book=book,
        open_calls=open_calls,
        watchlist=market.watchlist(),
        holdings=db.query(
            "SELECT * FROM v_portfolio ORDER BY market_value DESC LIMIT 8"),
        recent_orders=orders.recent(8),
        ticket_accounts=clients.accounts_for_ticket(),
        exposure=risk.sector_exposure(),
    )


@bp.route("/market/tick", methods=["POST"])
def tick():
    try:
        market.tick()
        flash("Market tick applied — prices moved.", "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    return redirect(url_for("dashboard.index"))
