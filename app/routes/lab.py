import mysql.connector
from flask import Blueprint, flash, redirect, render_template, url_for

from app import db
from app.services import lab

bp = Blueprint("lab", __name__)


@bp.route("/lab")
def index():
    audit = db.query("""
        SELECT log_id, category, ref_id, status, message, created_at
        FROM audit_log
        WHERE category = 'LAB'
        ORDER BY log_id DESC
        LIMIT 15
    """)
    return render_template("lab.html",
                           demos=lab.demo_list(),
                           results=lab.last_results,
                           audit=audit)


@bp.route("/lab/run/<code>", methods=["POST"])
def run(code):
    code = code.upper()
    if lab.get_meta(code) is None:
        flash("Unknown demo.", "error")
        return redirect(url_for("lab.index"))
    try:
        lab.run(code)
    except mysql.connector.Error as exc:
        flash(f"Demo {code} failed: {exc.msg}", "error")
    return redirect(url_for("lab.index") + f"#demo-{code}")
