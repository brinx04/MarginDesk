"""MarginDesk -- Flask application factory."""

from datetime import date
from uuid import uuid4

import mysql.connector
from flask import Flask, g, render_template
from flask_wtf.csrf import CSRFError

from app import db, filters, metrics, security
from app.config import Config


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_pool(Config.DB, Config.POOL_SIZE)
    filters.register(app)
    security.register(app)

    from app.routes import blueprints
    for bp in blueprints:
        app.register_blueprint(bp)

    @app.context_processor
    def inject_globals():
        try:
            ticker = db.query("SELECT symbol, current_price, day_chg FROM v_market "
                              "ORDER BY symbol") if g.get("role") else []
        except Exception:
            ticker = []
        return {
            "ticker": ticker,
            "new_request_id": lambda: str(uuid4()),
            "demo": app.config["DEMO_LOGIN"],
            "repo_url": "https://github.com/brinx04/MarginDesk",
            "session_date": date.today().strftime("%a %d %b %Y"),
        }

    @app.route("/health")
    def health():
        try:
            # A real view, so that missing or empty tables count as down too.
            ready = db.query_one("SELECT 1 AS ok FROM v_market LIMIT 1")
        except Exception:
            ready = None
        if not ready:
            return {"database": "unavailable", **metrics.snapshot()}, 503
        return {"database": "ok", **metrics.snapshot()}

    @app.errorhandler(db.DatabaseBusy)
    def busy(exc):
        metrics.count("server_errors")
        return render_template("error.html", title="Busy",
                               message="Too many visitors at once. Please try again."), 503

    @app.errorhandler(mysql.connector.Error)
    def database_unavailable(exc):
        # Restarting, or the demo data is being rebuilt.
        metrics.count("server_errors")
        app.logger.error("database error %s: %s", exc.errno, exc.msg)
        return render_template("error.html", title="Back in a moment",
                               message="The database is not available right now. "
                                       "Please reload in a few seconds."), 503

    @app.errorhandler(CSRFError)
    def stale_form(exc):
        return render_template("error.html", title="That form has expired",
                               message="Nothing was changed. Reload the page and try again."), 400

    @app.errorhandler(403)
    def forbidden(exc):
        if g.get("role") == "OPERATOR":
            return render_template("error.html", title="Not available",
                                   message=exc.description), 403
        return render_template("error.html", title="Read-only access",
                               message="Your account can look but not change anything."), 403

    @app.errorhandler(404)
    def not_found(exc):
        return render_template("error.html", title="Not found",
                               message="There is no such page."), 404

    @app.errorhandler(429)
    def slow_down(exc):
        return render_template("error.html", title="Slow down",
                               message="Too many requests. Wait a minute and try again."), 429

    @app.errorhandler(500)
    def server_error(exc):
        metrics.count("server_errors")
        return render_template("error.html", title="Something broke",
                               message="The error has been logged."), 500

    return app
