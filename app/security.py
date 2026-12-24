"""Sign-in rules, CSRF protection, rate limits and response headers."""

from flask import abort, current_app, g, redirect, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

csrf = CSRFProtect()
# Counts live in this process, which is enough for the single-process deployment.
limiter = Limiter(get_remote_address, default_limits=["300 per minute"],
                  storage_uri="memory://")

PUBLIC = {"auth.login", "auth.demo", "static", "health"}

# No inline scripts anywhere, so injected markup cannot run code. Inline style
# attributes are used by the templates, hence the exception for styles.
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def require_login():
    """Everything needs a signed-in user; every change needs an operator."""
    g.role = session.get("role")
    if request.endpoint in PUBLIC:
        return None
    if g.role is None:
        return redirect(url_for("auth.login"))
    if request.method not in ("GET", "HEAD", "OPTIONS") \
            and g.role != "OPERATOR" and request.endpoint != "auth.logout":
        abort(403)
    return None


def add_headers(response):
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    if current_app.config["SESSION_COOKIE_SECURE"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


def register(app):
    if not app.config["SECRET_KEY"] or app.config["SECRET_KEY"] == "CHANGE-ME":
        raise RuntimeError("Set SECRET_KEY in .env (see .env.example)")
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.before_request(require_login)
    csrf.init_app(app)
    limiter.init_app(app)
    app.after_request(add_headers)
