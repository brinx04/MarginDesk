from app.routes.analytics import bp as analytics_bp
from app.routes.auth import bp as auth_bp
from app.routes.clients import bp as clients_bp
from app.routes.dashboard import bp as dashboard_bp
from app.routes.lab import bp as lab_bp
from app.routes.orders import bp as orders_bp
from app.routes.portfolio import bp as portfolio_bp
from app.routes.risk import bp as risk_bp

blueprints = [
    auth_bp,
    dashboard_bp,
    orders_bp,
    portfolio_bp,
    clients_bp,
    risk_bp,
    analytics_bp,
    lab_bp,
]
