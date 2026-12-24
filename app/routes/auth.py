from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.security import limiter

bp = Blueprint("auth", __name__)

# Checked when the name is unknown, so both cases take the same time.
_NOBODY = generate_password_hash("no such user")


def sign_in(username, role):
    session.clear()  # nothing from before sign-in is trusted afterwards
    session.permanent = True
    session.update(username=username, role=role)
    return redirect(url_for("dashboard.index"))


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()[:50]
        _, password_hash, role = db.call_proc("sp_get_login", (username, None, None))
        valid = check_password_hash(password_hash or _NOBODY, request.form.get("password", ""))
        if password_hash and valid:
            return sign_in(username, role)
        flash("Wrong username or password.", "error")
    return render_template("login.html", demo=current_app.config["DEMO_LOGIN"])


@bp.route("/login/demo", methods=["POST"])
@limiter.limit("10 per minute")
def demo():
    if not current_app.config["DEMO_LOGIN"]:
        abort(404)
    return sign_in("demo", "OPERATOR")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
