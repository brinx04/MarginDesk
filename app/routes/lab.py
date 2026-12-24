import mysql.connector
from flask import Blueprint, flash, redirect, render_template, session, url_for

from app.errors import user_message
from app.security import limiter
from app.services import lab

bp = Blueprint("lab", __name__)


@bp.route("/lab")
def index():
    # The cookie holds only run ids; the results themselves are in lab_run.
    return render_template("lab.html",
                           demos=lab.demo_list(),
                           results=lab.results(list(session.get("lab_runs", {}).values())),
                           recent=lab.recent_runs())


@bp.route("/lab/run/<code>", methods=["POST"])
@limiter.limit("20 per minute")
def run(code):
    code = code.upper()
    if lab.get_meta(code) is None:
        flash("Unknown demo.", "error")
        return redirect(url_for("lab.index"))
    try:
        result = lab.run(code)
        session["lab_runs"] = {**session.get("lab_runs", {}), code: result["run_id"]}
    except mysql.connector.Error as exc:
        flash(f"Demo {code} failed: {user_message(exc)}", "error")
    return redirect(url_for("lab.index") + f"#demo-{code}")
