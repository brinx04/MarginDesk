import mysql.connector
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.errors import user_message
from app.services import risk

bp = Blueprint("risk", __name__)


@bp.route("/risk")
def desk():
    fall = min(max(request.args.get("fall", 20, type=int), 1), 99)
    return render_template("risk.html",
                           open_calls=risk.open_calls(),
                           history=risk.call_history(),
                           fall=fall,
                           shocked=risk.shock(fall),
                           leverage=risk.leverage_table(),
                           exposure=risk.sector_exposure())


@bp.route("/reconciliation")
def reconciliation():
    return render_template("reconciliation.html", rows=risk.reconciliation())


@bp.route("/risk/scan", methods=["POST"])
def scan():
    try:
        raised = risk.scan()
        if raised:
            flash(f"Maintenance sweep complete — {raised} new margin call(s) raised.",
                  "success")
        else:
            flash("Maintenance sweep complete — no account is below requirement.",
                  "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    return redirect(url_for("risk.desk"))


@bp.route("/risk/calls/<int:call_id>/<action>", methods=["POST"])
def close_call(call_id, action):
    if action.upper() not in ("RESOLVE", "LIQUIDATE"):
        flash("Unknown action.", "error")
        return redirect(url_for("risk.desk"))
    try:
        risk.close_call(call_id, action.upper())
        flash(f"Margin call #{call_id}: {action.lower()} applied.", "success")
    except mysql.connector.Error as exc:
        flash(user_message(exc), "error")
    return redirect(url_for("risk.desk"))
