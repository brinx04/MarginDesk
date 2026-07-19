"""MarginDesk -- Flask application factory."""

from datetime import date

from flask import Flask

from app import db, filters
from app.config import Config


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_pool(Config.DB, Config.POOL_SIZE)
    filters.register(app)

    from app.routes import blueprints
    for bp in blueprints:
        app.register_blueprint(bp)

    @app.context_processor
    def inject_globals():
        try:
            ticker = db.query("""
                SELECT symbol, current_price, prev_close,
                       ROUND((current_price - prev_close) / prev_close * 100, 2) AS day_chg
                FROM stock ORDER BY symbol
            """)
        except Exception:
            ticker = []
        return {
            "ticker": ticker,
            "session_date": date.today().strftime("%a %d %b %Y"),
        }

    @app.errorhandler(500)
    def server_error(exc):
        return (
            "<h1>Something broke</h1>"
            "<p>Check that MySQL is running and the database is initialised "
            "(<code>python scripts/init_db.py</code>).</p>",
            500,
        )

    return app
