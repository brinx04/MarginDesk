"""Application configuration, sourced from the .env file at the project root."""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def flag(name):
    return os.getenv(name, "0") == "1"


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "")
    DEBUG = flag("FLASK_DEBUG")

    DB = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "margindesk_app"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": os.getenv("DB_NAME", "margin_trading_db"),
    }

    POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "5"))

    DEMO_LOGIN = flag("DEMO_LOGIN")
    TRUST_PROXY = flag("TRUST_PROXY")
    # Header in which a CDN passes on the visitor's address. Empty means: not behind one.
    CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "")

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = flag("COOKIE_SECURE")
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    MAX_CONTENT_LENGTH = 64 * 1024
