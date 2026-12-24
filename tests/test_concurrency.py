"""Real sessions racing each other on real locks."""

import random
import threading
import time

from conftest import bug, in_parallel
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


@bug("B1", "the scan locks positions before ledgers; orders do the opposite")
def test_the_margin_scan_and_an_order_cannot_deadlock(db, session):
    account, stock = db.client(), db.stock(100)
    db.place(account, stock, "BUY", 10)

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
        order.run("UPDATE position SET net_qty = net_qty + 1 WHERE account_id = %s", (account,))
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
    stocks = [db.stock(price) for price in (50, 75, 130)]
    outcomes = []

    def trader(s, seed):
        rng = random.Random(seed)
        for _ in range(60):
            account, stock = rng.choice(accounts), rng.choice(stocks)
            action = rng.choice(("BUY", "BUY", "SELL", "SELL", "price", "cash"))
            try:
                if action == "price":
                    s.set_price(stock, rng.randint(2000, 20000) / 100)
                elif action == "cash":
                    s.call(rng.choice(("sp_cash_deposit", "sp_cash_withdraw")), account, 50.25)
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
