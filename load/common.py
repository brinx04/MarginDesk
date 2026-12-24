"""Shared setup for the load scripts: a private database and result files."""

import json
import os
import platform
import subprocess
import sys
from datetime import date
from pathlib import Path

import mysql.connector

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

DB_NAME = "margindesk_load"
SERVER = {
    "host": os.getenv("TEST_DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("LOAD_DB_PORT", "3318")),
    "user": os.getenv("TEST_DB_USER", "root"),
    "password": os.getenv("TEST_DB_PASSWORD", "margindesk-test"),
}
# Read by app.config in this process and in every worker process.
os.environ.update(
    DB_HOST=SERVER["host"], DB_PORT=str(SERVER["port"]), DB_USER="margindesk_load",
    DB_PASSWORD="app-under-load", DB_NAME=DB_NAME, SECRET_KEY="load", FLASK_DEBUG="0")


def connect(**extra):
    return mysql.connector.connect(**SERVER, autocommit=True, **extra)


def rebuild():
    """Fresh, seeded margindesk_load; returns an open session on it."""
    import init_db
    conn = connect()
    init_db.build(conn, DB_NAME, drop=True, log=lambda *_: None)
    init_db.create_app_user(conn, DB_NAME, os.environ["DB_USER"], os.environ["DB_PASSWORD"])
    conn.close()
    return connect(database=DB_NAME)


def value(conn, sql):
    cur = conn.cursor()
    cur.execute(sql)
    row = cur.fetchone()
    cur.close()
    return row[0] if row else None


def percentile(ordered, p):
    """Nearest-rank percentile of an already sorted list."""
    return ordered[max(0, -(-len(ordered) * p // 100) - 1)] if ordered else None


def describe_checkout():
    """The commit under test. LOAD_COMMIT is set when there is no git, as in the container."""
    if os.getenv("LOAD_COMMIT"):
        return os.environ["LOAD_COMMIT"]
    git = ["git", "-C", str(ROOT)]
    commit = subprocess.check_output([*git, "rev-parse", "--short", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(
        [*git, "status", "--porcelain", "app", "database", "load", "scripts"], text=True)
    return commit + (" + uncommitted changes" if dirty else "")


def save(label, name, conn, data):
    out = {
        "date": date.today().isoformat(),
        "commit": describe_checkout(),
        "machine": os.getenv("LOAD_MACHINE") or f"{platform.processor()}, {os.cpu_count()} "
                   f"logical CPUs, {platform.system()} {platform.release()}",
        "mysql": value(conn, "SELECT VERSION()"),
        "python": platform.python_version(),
        **data,
    }
    path = ROOT / "load" / "results" / f"{label}-{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"saved {path.relative_to(ROOT)}")
