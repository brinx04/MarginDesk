import re

import mysql.connector
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from app.errors import user_message
from app.money import parse_amount
from app.services import clients

bp = Blueprint("clients", __name__)


def valid(pattern, text, message):
    text = text.strip()
    if not re.fullmatch(pattern, text):
        raise ValueError(message)
    return text


@bp.route("/clients")
def index():
    return render_template("clients.html",
                           accounts=clients.overview(),
                           journal=clients.cash_journal())


@bp.route("/clients/<int:account_id>")
def statement(account_id):
    account = clients.statement(account_id)
    if account is None:
        abort(404)
    return render_template("statement.html", a=account,
                           positions=clients.positions(account_id))


@bp.route("/clients/open", methods=["POST"])
def open_client():
    if current_app.config["DEMO_LOGIN"]:
        # Every visitor would see whatever name and email another one typed.
        abort(403, "Adding clients is off in the public demo.")
    try:
        user_id, account_id = clients.open_client(
            name=request.form["name"].strip(),
            email=request.form["email"].strip().lower(),
            phone=valid(r"[0-9]{10}", request.form["phone"], "phone must be 10 digits"),
            pan=valid(r"[A-Z]{5}[0-9]{4}[A-Z]", request.form["pan"].upper(),
                      "PAN must look like ABCDE1234F"),
            risk=request.form.get("risk", "MEDIUM"),
            deposit=parse_amount(request.form.get("deposit") or "0"),
        )
        flash(f"Client onboarded — account {account_id} opened with demat and ledger.",
              "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    except (KeyError, ValueError) as exc:
        flash(f"Invalid client details: {exc}", "error")
    return redirect(url_for("clients.index"))


@bp.route("/clients/funds", methods=["POST"])
def funds():
    try:
        account_id = int(request.form["account_id"])
        amount = parse_amount(request.form["amount"])
        direction = request.form["direction"]
        if direction == "DEPOSIT":
            clients.deposit(account_id, amount)
            flash(f"Deposited {amount:,.2f} into account {account_id}.", "success")
        else:
            clients.withdraw(account_id, amount)
            flash(f"Withdrew {amount:,.2f} from account {account_id}.", "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    except (KeyError, ValueError) as exc:
        flash(f"Invalid funds request: {exc}", "error")
    return redirect(url_for("clients.index"))
