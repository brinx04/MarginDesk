"""Tests run against a real MySQL server, never a mock.

Start one with:  docker compose -f compose.dev.yml up -d --wait
Point somewhere else with TEST_DB_HOST / _PORT / _USER / _PASSWORD / _NAME.
The named database is dropped and rebuilt at the start of every run.
"""

import itertools
import os
import sys
import threading
from pathlib import Path

import mysql.connector
import pytest
from mysql.connector import Error  # noqa: F401  (shared by the tests)

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

DB_NAME = os.getenv("TEST_DB_NAME", "margindesk_test")
if not DB_NAME.endswith("_test"):
    raise RuntimeError("TEST_DB_NAME must end in _test: the tests drop that database")

SERVER = {
    "host": os.getenv("TEST_DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("TEST_DB_PORT", "3317")),
    "user": os.getenv("TEST_DB_USER", "root"),
    "password": os.getenv("TEST_DB_PASSWORD", "margindesk-test"),
}

# Set before app.config is imported; load_dotenv never overrides these,
# so a developer's own .env database is out of reach.
os.environ.update(
    DB_HOST=SERVER["host"], DB_PORT=str(SERVER["port"]), DB_NAME=DB_NAME,
    # The app runs as the limited user, so a page that needs more than views
    # and procedures fails here.
    DB_USER="margindesk_test", DB_PASSWORD="app-under-test",
    SECRET_KEY="tests-only", FLASK_DEBUG="0", DEMO_LOGIN="0", COOKIE_SECURE="0",
    TRUST_PROXY="0", CLIENT_IP_HEADER="")

_ids = itertools.count(1)


def bug(finding, reason):
    """A confirmed bug (docs/PLAN.md). Strict: the fix must remove the mark.

    Only a failed check or a database error counts, so a broken test or
    fixture cannot hide behind the mark.
    """
    return pytest.mark.xfail(
        strict=True, reason=f"{finding}: {reason}",
        raises=(AssertionError, pytest.fail.Exception, mysql.connector.Error))


class Database:
    """One session with the helpers the tests share."""

    def __init__(self, autocommit=True):
        self.conn = mysql.connector.connect(
            **SERVER, database=DB_NAME, autocommit=autocommit)

    def run(self, sql, params=()):
        """Rows for a SELECT, lastrowid for anything else."""
        cur = self.conn.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            return cur.fetchall() if cur.with_rows else cur.lastrowid
        finally:
            cur.close()

    def one(self, sql, params=()):
        rows = self.run(sql, params)
        return rows[0] if rows else None

    def value(self, sql, params=()):
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    def call(self, name, *args):
        cur = self.conn.cursor()
        try:
            return cur.callproc(name, args)
        finally:
            cur.close()

    # ---- fixtures in the domain's own words

    def client(self, deposit=100000):
        n = next(_ids)
        return self.call("sp_open_client", f"Test {n}", f"t{n}@example.com",
                         f"T{n:09d}", f"ABCDE{n:04d}Z", "LOW", deposit, 0, 0)[7]

    def stock(self, price=100, initial=1, maintenance=0.25):
        """A new stock. Paid for in full unless the test asks for leverage."""
        n = next(_ids)
        return self.run("INSERT INTO stock (symbol, company_name, sector, current_price, "
                        "prev_close, initial_margin_rate, maintenance_margin_rate) "
                        "VALUES (%s, %s, 'Test', %s, %s, %s, %s)",
                        (f"T{n}", f"Test {n}", price, price, initial, maintenance))

    def set_price(self, stock, price):
        self.run("UPDATE stock SET current_price = %s WHERE stock_id = %s", (price, stock))

    def place(self, account, stock, side, qty, limit=None, key=None):
        """Returns the order id."""
        return self.call("sp_place_order", account, stock, side, qty, limit, key, 0, 0)[6]

    def ledger(self, account):
        return self.one("SELECT cash_bal, margin_used, avail_margin "
                        "FROM ledger_account WHERE account_id = %s", (account,))

    def account(self, account):
        return self.one("SELECT * FROM v_account_overview WHERE account_id = %s", (account,))

    def qty(self, account, stock):
        return self.value("SELECT net_qty FROM position "
                          "WHERE account_id = %s AND stock_id = %s", (account, stock)) or 0

    def fingerprint(self):
        """Checksums of every table that holds real money or real orders."""
        return self.run("CHECKSUM TABLE ledger_account, position, orders, trade, "
                        "cash_transaction, margin_call, audit_log")

    def close(self):
        self.conn.close()


@pytest.fixture(scope="session", autouse=True)
def built_database():
    import init_db
    conn = mysql.connector.connect(**SERVER, autocommit=True)
    init_db.build(conn, DB_NAME, drop=True, log=lambda *_: None)
    init_db.create_app_user(conn, DB_NAME, os.environ["DB_USER"], os.environ["DB_PASSWORD"])
    conn.close()
    yield
    # Whatever the tests did, every account must still reconcile.
    import check_accounts
    conn = mysql.connector.connect(**SERVER, database=DB_NAME)
    result = check_accounts.check(conn)
    conn.close()
    assert not any(result.values()), result


@pytest.fixture
def session():
    """Factory for extra sessions, closed at the end of the test."""
    opened = []

    def open_session(autocommit=False):
        opened.append(Database(autocommit))
        return opened[-1]

    yield open_session
    for s in opened:
        s.close()


@pytest.fixture
def db(session):
    return session(autocommit=True)


@pytest.fixture(scope="session")
def app(built_database):
    from app import create_app
    app = create_app()
    # CSRF and rate limits have their own tests in test_security.py.
    app.config.update(PROPAGATE_EXCEPTIONS=False, WTF_CSRF_ENABLED=False)
    from app.security import limiter
    limiter.enabled = False
    return app


def signed_in(app, role="OPERATOR"):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(username="tester", role=role)
    return client


@pytest.fixture
def web(app):
    return signed_in(app)


def in_parallel(functions):
    """Start every function at the same moment; return results or exceptions."""
    barrier = threading.Barrier(len(functions))
    results = [None] * len(functions)

    def worker(i, fn):
        barrier.wait()
        try:
            results[i] = fn()
        except Exception as exc:  # returned to the test, which asserts on it
            results[i] = exc

    threads = [threading.Thread(target=worker, args=(i, fn))
               for i, fn in enumerate(functions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return results
