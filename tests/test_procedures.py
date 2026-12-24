"""Every stored procedure: what it does, and that a failure changes nothing."""

import re
from decimal import Decimal

import pytest
from mysql.connector import Error

COUNTS = """
    SELECT (SELECT COUNT(*) FROM orders) AS orders, (SELECT COUNT(*) FROM trade) AS trades,
           (SELECT COUNT(*) FROM user) AS users, (SELECT COUNT(*) FROM cash_transaction) AS cash
"""


def breached_account(db, price=60):
    """100,000 of cash, 200,000 of shares bought at 50%, then the price falls.

    At 60: equity 100,000 - 80,000 = 20,000 against a requirement of 30,000.
    """
    account, stock = db.client(100000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 2000)
    db.set_price(stock, price)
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


@pytest.mark.parametrize("side, limit, accepted", [
    ("BUY", 100, True), ("BUY", 99.99, False), ("SELL", 100, True), ("SELL", 100.01, False)])
def test_the_price_limit_protects_the_client(db, side, limit, accepted):
    account, stock = db.client(), db.stock(100)
    db.place(account, stock, "BUY", 1)
    if accepted:
        db.place(account, stock, side, 1, limit)
    else:
        with pytest.raises(Error, match="worse than your limit"):
            db.place(account, stock, side, 1, limit)


def test_repeating_a_request_does_not_trade_twice(db):
    account, other, stock = db.client(), db.client(), db.stock(100)
    first = db.place(account, stock, "BUY", 5, key="k1")
    db.set_price(stock, 200)  # a retry returns the original fill, whatever happened since
    assert db.call("sp_place_order", account, stock, "BUY", 5, None, "k1", 0, 0)[6:] == (
        first, 100)
    assert db.qty(account, stock) == 5
    with pytest.raises(Error, match="used for another order"):
        db.place(account, stock, "BUY", 6, key="k1")
    assert db.place(other, stock, "BUY", 5, key="k1") != first  # keys are per account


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


def test_a_paper_loss_cannot_be_withdrawn_or_spent(db):
    account, stock = db.client(1000), db.stock(100)
    db.place(account, stock, "BUY", 5)
    db.set_price(stock, 40)  # 500 free, but 300 of it is already lost on paper
    with pytest.raises(Error, match="exceeds free margin"):
        db.call("sp_cash_withdraw", account, 201)
    with pytest.raises(Error, match="insufficient available margin"):
        db.place(account, stock, "BUY", 6)
    db.call("sp_cash_withdraw", account, 200)


# -------------------------------------------------- leverage and margin calls

def test_leverage_blocks_the_initial_margin_and_lends_the_rest(db):
    account, stock = db.client(100000), db.stock(100, initial=0.5)
    with pytest.raises(Error, match="insufficient available margin"):
        db.place(account, stock, "BUY", 2001)
    db.place(account, stock, "BUY", 2000)
    a = db.account(account)
    assert (a["margin_used"], a["free_margin"], a["loan"], a["equity"], a["market_value"],
            a["initial_req"], a["maintenance_req"]) == (
        100000, 0, 100000, 100000, 200000, 100000, 50000)


def test_changing_a_margin_rate_does_not_disturb_open_positions(db):
    account, stock = db.client(100000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 100)
    db.run("UPDATE stock SET initial_margin_rate = 0.8 WHERE stock_id = %s", (stock,))
    db.place(account, stock, "BUY", 100)
    assert db.ledger(account)["margin_used"] == 5000 + 8000
    db.place(account, stock, "SELL", 50)
    assert db.ledger(account)["margin_used"] == Decimal("9750")
    db.place(account, stock, "SELL", 150)
    assert db.ledger(account)["margin_used"] == 0


def test_scan_calls_exactly_when_equity_falls_below_maintenance(db):
    """Borrowed 100 of 200 per pair of shares: the call comes below 66.67."""
    account, stock = db.client(100000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 2000)
    calls = "SELECT amount FROM margin_call WHERE account_id = %s"
    db.set_price(stock, "66.67")
    db.call("sp_scan_margin_calls", 0)
    assert db.run(calls, (account,)) == []
    db.set_price(stock, "66.66")
    db.call("sp_scan_margin_calls", 0)
    db.call("sp_scan_margin_calls", 0)  # a second sweep adds nothing
    assert db.run(calls, (account,)) == [{"amount": 10}]


def test_scan_ignores_an_account_that_has_not_borrowed(db):
    account, stock = db.client(100000), db.stock(100)
    db.place(account, stock, "BUY", 900)
    db.set_price(stock, 1)
    db.call("sp_scan_margin_calls", 0)
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 0


def test_the_database_refuses_a_second_open_call(db):
    account, _, _ = breached_account(db)
    with pytest.raises(Error, match="uq_mcall_one_open"):
        db.run("INSERT INTO margin_call (account_id, amount, deadline) "
               "VALUES (%s, 1, CURDATE())", (account,))


def test_resolve_is_refused_until_the_client_tops_up(db):
    account, _, call = breached_account(db)
    db.call("sp_cash_deposit", account, Decimal("9999.99"))
    with pytest.raises(Error, match="still below maintenance"):
        db.call("sp_resolve_margin_call", call, "RESOLVE")
    db.call("sp_cash_deposit", account, Decimal("0.01"))
    with pytest.raises(Error, match="back above maintenance"):
        db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    db.call("sp_resolve_margin_call", call, "RESOLVE")
    assert db.value("SELECT status FROM margin_call WHERE call_id = %s", (call,)) == "RESOLVED"
    with pytest.raises(Error, match="already closed"):
        db.call("sp_resolve_margin_call", call, "RESOLVE")


@pytest.mark.parametrize("call, action, message", [
    (99999999, "RESOLVE", "Unknown margin call"), (1, "SHRUG", "must be RESOLVE")])
def test_resolve_rejects_bad_input(db, call, action, message):
    with pytest.raises(Error, match=message):
        db.call("sp_resolve_margin_call", call, action)


# --------------------------------------------------------------- liquidation

def test_liquidation_sells_only_what_it_must(db):
    """Equity 20,000 supports 40,000 of shares at 50%: keep 666 of 2,000 at 60."""
    account, stock, call = breached_account(db)
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    a = db.account(account)
    assert db.qty(account, stock) == 666
    assert (a["equity"], a["initial_req"], a["status"]) == (20000, 19980, "ACTIVE")
    assert a["cash_bal"] == 100000 - 1334 * 40
    assert db.value("SELECT status FROM margin_call WHERE call_id = %s", (call,)) == "LIQUIDATED"
    assert db.one("SELECT source, qty, status FROM orders WHERE account_id = %s "
                  "ORDER BY order_id DESC LIMIT 1", (account,)) == {
        "source": "LIQUIDATION", "qty": 1334, "status": "EXECUTED"}
    db.call("sp_scan_margin_calls", 0)
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 1


def test_liquidation_sells_the_largest_position_first(db):
    account = db.client(100000)
    big, small = db.stock(100, initial=0.5), db.stock(100, initial=0.5)
    db.place(account, big, "BUY", 1500)
    db.place(account, small, "BUY", 500)
    db.set_price(big, 55)
    db.call("sp_scan_margin_calls", 0)
    call = db.value("SELECT call_id FROM margin_call WHERE account_id = %s", (account,))
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    a = db.account(account)
    assert db.qty(account, small) == 500 and 0 < db.qty(account, big) < 1500
    assert a["equity"] >= a["initial_req"]


def test_a_loss_beyond_the_deposit_is_a_debt_that_suspends_the_client(db):
    """At 40, 2,000 shares lose 120,000 against 100,000 of cash."""
    account, stock, call = breached_account(db, price=40)
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    assert db.qty(account, stock) == 0
    assert db.ledger(account) == {"cash_bal": -20000, "margin_used": 0, "avail_margin": -20000}
    assert db.account(account)["status"] == "SUSPENDED"
    for refused in (lambda: db.place(account, stock, "BUY", 1),
                    lambda: db.call("sp_cash_withdraw", account, 1)):
        with pytest.raises(Error, match="not active"):
            refused()

    db.call("sp_cash_deposit", account, 19999)
    assert db.account(account)["status"] == "SUSPENDED"
    db.call("sp_cash_deposit", account, 1)
    assert db.account(account)["status"] == "ACTIVE"


def test_liquidation_that_exactly_wipes_out_equity_leaves_no_debt(db):
    account, stock, call = breached_account(db, price=50)
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    assert db.qty(account, stock) == 0
    assert (db.account(account)["cash_bal"], db.account(account)["status"]) == (0, "ACTIVE")


# ------------------------------------------------------------ sp_tick_prices

def test_tick_moves_prices_within_the_band(db):
    before = {r["stock_id"]: r["current_price"] for r in db.run("SELECT * FROM stock")}
    db.call("sp_tick_prices")
    after = {r["stock_id"]: r["current_price"] for r in db.run("SELECT * FROM stock")}
    assert after != before
    for stock, price in after.items():
        assert abs(price - before[stock]) <= float(before[stock]) * 0.015 + 0.01


@pytest.mark.parametrize("view, table", [("v_order_blotter", "o"), ("v_trade_journal", "t")])
def test_newest_first_views_start_at_their_own_table(db, view, table):
    """Starting anywhere else means sorting every row; docs/decisions/0007-tuning.md."""
    plan = db.value(f"EXPLAIN FORMAT=TREE SELECT * FROM {view}")
    assert re.findall(r"scan on (\w+)", plan) == [table]


def test_liquidating_after_the_client_sold_everything_records_the_debt(db):
    """A call is open, the client sells out at a loss, then the desk liquidates."""
    account, stock, call = breached_account(db, price=40)
    db.place(account, stock, "SELL", 2000)
    assert db.ledger(account)["cash_bal"] == -20000

    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    assert db.value("SELECT status FROM margin_call WHERE call_id = %s", (call,)) == "LIQUIDATED"
    assert db.account(account)["status"] == "SUSPENDED"


def test_a_debt_without_shares_is_not_called_again(db):
    """There is nothing to sell; the account is suspended until the debt is paid."""
    account, _, call = breached_account(db, price=40)
    db.call("sp_resolve_margin_call", call, "LIQUIDATE")
    assert db.ledger(account)["cash_bal"] == -20000
    db.call("sp_scan_margin_calls", 0)
    assert db.value("SELECT COUNT(*) FROM margin_call WHERE account_id = %s", (account,)) == 1
