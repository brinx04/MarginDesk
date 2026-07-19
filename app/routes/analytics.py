from flask import Blueprint, render_template, request

from app.services import analytics

bp = Blueprint("analytics", __name__)


@bp.route("/analytics")
def index():
    key = request.args.get("q")
    meta, rows = (None, [])
    if key:
        meta, rows = analytics.run(key)

    columns = list(rows[0].keys()) if rows else []
    return render_template("analytics.html",
                           queries=analytics.QUERIES,
                           active=meta,
                           columns=columns,
                           rows=rows)
