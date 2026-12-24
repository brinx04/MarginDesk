"""Every stored procedure: what it does, and that a failure changes nothing."""

import pytest
from conftest import bug
from mysql.connector import Error

COUNTS = """
    SELECT (SELECT COUNT(*) FROM orders) AS orders, (SELECT COUNT(*) FROM trade) AS trades,
           (SELECT COUNT(*) FROM user) AS users, (SELECT COUNT(*) FROM cash_transaction) AS cash
"""


def breached_account(db):
    """An account under any maintenance rule, with its open margin call id."""
    account, stock = db.client(100000), db.stock(100)
    db.place(account, stock, "BUY", 1000)
    db.set_price(stock, 20)
    db.call("sp_scan_margin_calls", 0)
    call = db.value("SELECT call_id FROM margin_call "
                    "WHERE account_id = %s AND status = 'OPEN'", (account,))
    return account, stock, call


# ------------------------------------------------------------ sp_place_order

def test_place_order_fills_at_the_live_price(db):
    account, stock = db.client(), db.stock(123.45)
    order = db.place(account, stock, "BUY", 2)
    row = db.one("SELECT o.status, o.price, t.qty, t.price AS fill_price FROM orders o "
                 "JOIN trade t USING (order_id) WHERE order_id = %s", (order,))
    assert (row["status"], float(row["price"]), row["qty"], float(row["fill_price"])) == (
        "EXECUTED", 123.45, 2, 123.45)
    assert db.value("SELECT COUNT(*) FROM audit_log WHERE category = 'ORDER' "
                    "AND ref_id = %s", (order,)) == 1


@pytest.mark.parametrize("side, qty", [("BUY", 1001), ("SELL", 1), ("BUY", 0), ("BUY", -1)])
def test_a_rejected_order_changes_nothing(db, side, qty):
    account, stock = db.client(100000), db.stock(100)
    before = db.one(COUNTS), db.ledger(account)
    with pytest.raises(Error):
        db.place(account, stock, side, qty)
    assert (db.one(COUNTS), db.ledger(account)) == before


def test_place_order_rejects_an_unknown_stock(db):
    with pytest.raises(Error, match="unknown stock"):
        db.place(db.client(), 99999999, "BUY", 1)


def test_a_rejected_order_is_recorded(db):
    account, stock = db.client(1), db.stock(100)
    with pytest.raises(Error, match="insufficient available margin"):
        db.place(account, stock, "BUY", 1)
    row = db.one("SELECT * FROM audit_log WHERE status = 'REJECTED' AND ref_id = %s", (account,))
    assert "insufficient available margin" in row["message"]


def test_cancel_only_works_on_a_pending_order(db):
    account, stock = db.client(), db.stock()
    order = db.run("INSERT INTO orders (account_id, stock_id, side, qty, price) "
                   "VALUES (%s, %s, 'BUY', 1, 100)", (account, stock))
    db.call("sp_cancel_order", order)
    assert db.value("SELECT status FROM orders WHERE order_id = %s", (order,)) == "CANCELLED"
    for refused in (order, db.place(account, stock, "BUY", 1), 99999999):
        with pytest.raises(Error, match="Only a pending order"):
            db.call("sp_cancel_order", refused)


# ------------------------------------------------------------ sp_open_client

def test_open_client_creates_all_four_records(db):
    account = db.client(5000)
    row = db.one("SELECT l.cash_bal, d.bo_id, t.amount FROM trading_account a "
                 "JOIN ledger_account l USING (account_id) JOIN demat_account d USING (user_id) "
                 "JOIN cash_transaction t USING (account_id) WHERE account_id = %s", (account,))
    assert (row["cash_bal"], row["amount"]) == (5000, 5000)


def test_open_client_rolls_back_as_a_unit(db):
    before = db.one(COUNTS)
    with pytest.raises(Error):  # the risk level fails after the user row is inserted
        db.call("sp_open_client", "X", "x@example.com", "0", "X", "NO SUCH RISK", 1, 0, 0)
    with pytest.raises(Error, match="negative"):
        db.call("sp_open_client", "X", "x@example.com", "0", "X", "LOW", -1, 0, 0)
    assert db.one(COUNTS) == before


# ------------------------------------------------------------ cash movements

def test_deposit_and_withdraw_move_cash_and_are_journaled(db):
    account = db.client(1000)
    db.call("sp_cash_deposit", account, 500)
    db.call("sp_cash_withdraw", account, 1200)
    assert db.ledger(account) == {"cash_bal": 300, "margin_used": 0, "avail_margin": 300}
    assert db.value("SELECT COUNT(*) FROM cash_transaction WHERE account_id = %s",
                    (account,)) == 3


@pytest.mark.parametrize("proc", ["sp_cash_deposit", "sp_cash_withdraw"])
@pytest.mark.parametrize("amount", [0, -1])
def test_cash_amounts_must_be_positive(db, proc, amount):
    with pytest.raises(Error, match="must be positive"):
        db.call(proc, db.client(), amount)


@pytest.mark.parametrize("proc", ["sp_cash_deposit", "sp_cash_withdraw"])
def test_cash_needs_a_real_account(db, proc):
    with pytest.raises(Error, match="No ledger"):
        db.call(proc, 99999999, 1)


def test_blocked_margin_cannot_be_withdrawn(db):
    account = db.client(1000)
    db.place(account, db.stock(100), "BUY", 5)
    before = db.ledger(account)
    with pytest.raises(Error, match="exceeds free margin"):
        db.call("sp_cash_withdraw", account, 1000)
    assert db.ledger(account) == before


def test_a_suspended_client_can_deposit_but_not_withdraw(db):
    account = db.client(1000)
    db.run("UPDATE trading_account SET status = 'SUSPENDED' WHERE account_id = %s", (account,))
    db.call("sp_cash_deposit", account, 1)
    with pytest.raises(Error, match="not active"):
        db.call("sp_cash_withdraw", account, 1)


# -------------------------------------------------------------- margin calls

def test_scan_raises_one_call_per_breached_account(db):
    account, _, call = breached_account(db)
    assert call
    db.call("sp_scan_margin_calls", 0)
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 1


@bug("A4", "accounts that borrowed nothing get margin calls")
def test_scan_ignores_an_account_that_has_not_borrowed(db):
    account = db.client(100000)
    db.place(account, db.stock(100), "BUY", 900)
    db.call("sp_scan_margin_calls", 0)
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 0


def test_resolve_is_refused_until_the_client_tops_up(db):
    account, _, call = breached_account(db)
    with pytest.raises(Error, match="still below maintenance"):
        db.call("sp_resolve_margin_call", call, "RESOLVE")
    db.call("sp_cash_deposit", account, 200000)
    db.call("sp_resolve_margin_call", call, "RESOLVE")
    assert db.value("SELECT status FROM margin_call WHERE call_id = %s", (call,)) == "RESOLVED"
    with pytest.raises(Error, match="already closed"):
        db.call("sp_resolve_margin_call", call, "RESOLVE")


@pytest.mark.parametrize("call, action, message", [
    (99999999, "RESOLVE", "Unknown margin call"), (None, "SHRUG", "must be RESOLVE")])
def test_resolve_rejects_bad_input(db, call, action, message):
    if call is None:
        call = breached_account(db)[2]
    with pytest.raises(Error, match=message):
        db.call("sp_resolve_margin_call", call, action)


@bug("A5", "liquidation only marks the call and suspends the account")
def test_liquidation_sells_shares(db):
    account, stock, call = breached_account(db)
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    assert db.value("SELECT status FROM margin_call WHERE call_id = %s", (call,)) == "LIQUIDATED"
    assert db.qty(account, stock) < 1000


# ------------------------------------------------------------ sp_tick_prices

def test_tick_moves_prices_within_the_band(db):
    before = {r["stock_id"]: r["current_price"] for r in db.run("SELECT * FROM stock")}
    db.call("sp_tick_prices")
    after = {r["stock_id"]: r["current_price"] for r in db.run("SELECT * FROM stock")}
    assert after != before
    for stock, price in after.items():
        assert abs(price - before[stock]) <= float(before[stock]) * 0.015 + 0.01
