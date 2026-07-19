import mysql.connector
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.services import clients, market, orders

bp = Blueprint("orders", __name__)


@bp.route("/orders")
def blotter():
    side = request.args.get("side")
    status = request.args.get("status")
    rows = orders.blotter(side=side, status=status)
    return render_template("orders.html",
                           rows=rows,
                           side=side or "",
                           status=status or "",
                           ticket_accounts=clients.accounts_for_ticket(),
                           watchlist=market.watchlist())


@bp.route("/orders/place", methods=["POST"])
def place():
    try:
        account_id = int(request.form["account_id"])
        stock_id = int(request.form["stock_id"])
        side = request.form["side"]
        qty = int(request.form["qty"])
        price = float(request.form["price"])
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")

        order_id = orders.place(account_id, stock_id, side, qty, price)
        flash(f"Order #{order_id} executed — {side} {qty} @ {price:.2f}.", "success")
    except mysql.connector.Error as exc:
        flash(exc.msg, "error")
    except (KeyError, ValueError) as exc:
        flash(f"Invalid order input: {exc}", "error")

    return redirect(request.form.get("next") or url_for("dashboard.index"))


@bp.route("/api/price/<int:stock_id>")
def price(stock_id):
    value = orders.stock_price(stock_id)
    if value is None:
        return {"error": "unknown stock"}, 404
    return {"price": float(value)}
