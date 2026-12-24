import mysql.connector
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.errors import user_message
from app.money import parse_amount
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
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if qty < 1:
            raise ValueError("quantity must be at least 1")

        limit = request.form.get("limit_price")
        order_id, price = orders.place(
            account_id, stock_id, side, qty,
            limit_price=parse_amount(limit) if limit else None,
            client_key=request.form.get("client_key") or None)
        flash(f"Order #{order_id} executed — {side} {qty} @ {price:.2f}.", "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    except (KeyError, ValueError) as exc:
        flash(f"Invalid order input: {exc}", "error")

    # Only pages that show the ticket, never an address from the form.
    pages = {url_for("orders.blotter"), url_for("dashboard.index")}
    target = request.form.get("next")
    return redirect(target if target in pages else url_for("dashboard.index"))


@bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
def cancel(order_id):
    try:
        orders.cancel(order_id)
        flash(f"Order #{order_id} cancelled.", "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    return redirect(url_for("orders.blotter"))


@bp.route("/api/price/<int:stock_id>")
def price(stock_id):
    value = orders.stock_price(stock_id)
    if value is None:
        return {"error": "unknown stock"}, 404
    return {"price": float(value)}
