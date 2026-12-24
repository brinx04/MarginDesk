
"""Real sessions racing each other on real locks."""

import random
import threading
import time

import pytest
from conftest import in_parallel
from mysql.connector import Error


def test_concurrent_orders_on_one_account_never_overspend(db, session):
    """12 sessions want 1,000 each from an account that can afford 5."""
    account, stock = db.client(5000), db.stock(100)
    sessions = [session(autocommit=True) for _ in range(12)]
    results = in_parallel([lambda s=s: s.place(account, stock, "BUY", 10) for s in sessions])

    refused = [r for r in results if isinstance(r, Error)]
    assert all("insufficient available margin" in str(r) for r in refused)
    assert len(refused) == 7
    assert db.qty(account, stock) == 50
    assert db.ledger(account) == {"cash_bal": 5000, "margin_used": 5000, "avail_margin": 0}


def test_concurrent_sells_never_oversell(db, session):
    account, stock = db.client(), db.stock(100)
    db.place(account, stock, "BUY", 50)
    sessions = [session(autocommit=True) for _ in range(12)]
    results = in_parallel([lambda s=s: s.place(account, stock, "SELL", 10) for s in sessions])
    assert sum(isinstance(r, Error) for r in results) == 7
    assert db.qty(account, stock) == 0


def test_concurrent_deposits_are_all_kept(db, session):
    account = db.client(1000)
    sessions = [session(autocommit=True) for _ in range(10)]
    in_parallel([lambda s=s: s.call("sp_cash_deposit", account, 100) for s in sessions])
    assert db.ledger(account)["cash_bal"] == 2000


def test_direct_inserts_cannot_overspend(db, session):
    """Two sessions skip sp_place_order; each buys 60% of the account."""
    account, stocks = db.client(100000), [db.stock(100), db.stock(100)]

    def buy(s, stock):
        order = s.run("INSERT INTO orders (account_id, stock_id, side, qty, price) "
                      "VALUES (%s, %s, 'BUY', 600, 100)", (account, stock))
        time.sleep(0.3)  # both sessions validate before either one settles
        s.run("INSERT INTO trade (order_id, qty, price) VALUES (%s, 600, 100)", (order,))
        s.conn.commit()

    pairs = [(session(), k) for k in stocks]
    in_parallel([lambda p=p: buy(*p) for p in pairs])
    assert sum(db.qty(account, k) for k in stocks) == 600


def test_the_margin_scan_and_an_order_cannot_deadlock(db, session):
    account, stock = db.client(1000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 20)
    db.set_price(stock, 60)  # below maintenance, so the scan must visit this account

    order, scanner = session(), session(autocommit=True)
    order.run("SELECT 1 FROM ledger_account WHERE account_id = %s FOR UPDATE", (account,))
    scan_error = []

    def scan():
        try:
            scanner.call("sp_scan_margin_calls", 0)
        except Error as exc:
            scan_error.append(exc.errno)

    thread = threading.Thread(target=scan)
    thread.start()
    time.sleep(0.5)  # the scan is now waiting for the ledger row
    order_error = None
    try:
        order.run("SELECT 1 FROM position WHERE account_id = %s FOR UPDATE", (account,))
        order.conn.commit()
    except Error as exc:
        order_error = exc.errno
        order.conn.rollback()
    thread.join(30)
    assert (order_error, scan_error) == (None, [])


def test_random_concurrent_trading_always_reconciles(db, session):
    """8 sessions fight over 3 accounts while prices move; then replay everything."""
    import check_accounts
    accounts = [db.client(20000) for _ in range(3)]
    stocks = [db.stock(price, initial=0.5) for price in (50, 75, 130)]
    outcomes = []

    def trader(s, seed):
        rng = random.Random(seed)
        for _ in range(60):
            account, stock = rng.choice(accounts), rng.choice(stocks)
            action = rng.choice(("BUY", "BUY", "SELL", "SELL", "price", "cash", "risk"))
            try:
                if action == "price":
                    s.set_price(stock, rng.randint(2000, 20000) / 100)
                elif action == "cash":
                    s.call(rng.choice(("sp_cash_deposit", "sp_cash_withdraw")), account, 50.25)
                elif action == "risk":
                    s.call("sp_scan_margin_calls", 0)
                    call = s.value("SELECT call_id FROM margin_call WHERE open_account = %s",
                                   (account,))
                    if call:
                        s.call("sp_resolve_margin_call", call, "LIQUIDATE")
                else:
                    s.place(account, stock, action, rng.randint(1, 40))
                outcomes.append("ok")
            except Error as exc:
                outcomes.append(exc.errno)

    sessions = [session(autocommit=True) for _ in range(8)]
    results = in_parallel([lambda s=s, i=i: trader(s, i) for i, s in enumerate(sessions)])
    assert results == [None] * 8
    assert set(outcomes) <= {"ok", 1644}  # only business refusals, no database errors
    assert outcomes.count("ok") > 200
    broken = {k: v for k, v in check_accounts.check(db.conn).items() if v}
    assert broken == {}


def test_parallel_scans_raise_one_call_and_never_fail(db, session):
    account, stock = db.client(1000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 20)
    db.set_price(stock, 60)
    sessions = [session(autocommit=True) for _ in range(6)]
    results = in_parallel([lambda s=s: s.call("sp_scan_margin_calls", 0)[0] for s in sessions])
    assert not [r for r in results if isinstance(r, Exception)]
    assert sum(results) == 1
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 1


def test_a_call_cannot_be_liquidated_twice(db, session):
    account, stock = db.client(1000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 20)
    db.set_price(stock, 60)
    db.call("sp_scan_margin_calls", 0)
    call = db.value("SELECT call_id FROM margin_call WHERE account_id = %s", (account,))
    sessions = [session(autocommit=True) for _ in range(4)]
    results = in_parallel(
        [lambda s=s: s.call("sp_resolve_margin_call", call, "LIQUIDATE") for s in sessions])
    assert sum("already closed" in str(r) for r in results) == 3
    assert db.qty(account, stock) == 6  # equity 200 supports 400 of shares at 60 each


def test_a_double_click_buys_once(db, session):
    account, stock = db.client(), db.stock(100)
    sessions = [session(autocommit=True) for _ in range(5)]
    results = in_parallel(
        [lambda s=s: s.place(account, stock, "BUY", 3, key="click") for s in sessions])
    assert len(set(results)) == 1
    assert db.qty(account, stock) == 3


def test_the_app_retries_a_real_deadlock(app, db, session):
    """The other session holds stock B and wants A; the tick holds A and wants B."""
    from app import metrics
    from app.services import market
    first, last = db.stock(100), db.stock(100)
    other = session()
    # More changed rows than the tick, so InnoDB picks the tick as the victim.
    for _ in range(300):
        other.run("INSERT INTO audit_log (category, status, message) VALUES ('T', 'T', 'T')")
    other.run("UPDATE stock SET current_price = 50 WHERE stock_id = %s", (last,))
    before = metrics.snapshot()["deadlock_or_timeout_retries"]

    results = []
    tick = threading.Thread(target=lambda: results.append(market.tick()))
    tick.start()
    time.sleep(0.5)
    other.run("UPDATE stock SET current_price = 50 WHERE stock_id = %s", (first,))
    other.conn.commit()
    tick.join(30)
    assert results == [None]
    assert metrics.snapshot()["deadlock_or_timeout_retries"] > before
    assert 49 <= db.value("SELECT current_price FROM stock WHERE stock_id = %s", (last,)) <= 51


def test_a_failed_call_leaves_nothing_behind_on_its_connection(app):
    """The pool does not reset sessions, so get_conn must do it after an error."""
    from app import db as app_db
    with pytest.raises(ZeroDivisionError), app_db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SET @left_behind = 1")
        cur.execute("START TRANSACTION")
        cur.execute("INSERT INTO lab_ledger (run_id, cash_bal, margin_used, avail_margin) "
                    "VALUES ('left-behind', 1, 0, 1)")
        raise ZeroDivisionError
    for _ in range(40):  # more than the pool holds, so every connection gets a turn
        row = app_db.query_one("SELECT @left_behind AS v, @@autocommit AS a, "
                               "(SELECT COUNT(*) FROM lab_ledger "
                               " WHERE run_id = 'left-behind') AS n")
        assert (row["v"], row["a"], row["n"]) == (None, 1, 0)
