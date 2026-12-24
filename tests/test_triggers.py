"""trg_order_validate, trg_trade_settle and trg_stock_price_history."""

from decimal import Decimal

import pytest
from mysql.connector import Error


def insert_order(db, account, stock, side="BUY", qty=10, price=100):
    return db.run("INSERT INTO orders (account_id, stock_id, side, qty, price) "
                  "VALUES (%s, %s, %s, %s, %s)", (account, stock, side, qty, price))


def insert_fill(db, order, qty=10, price=100):
    return db.run("INSERT INTO trade (order_id, qty, price) VALUES (%s, %s, %s)",
                  (order, qty, price))


# ---------------------------------------------------------------- validation

def test_validate_accepts_a_buy_that_uses_exactly_the_free_margin(db):
    assert insert_order(db, db.client(1000), db.stock())


def test_validate_rejects_a_buy_over_the_free_margin(db):
    with pytest.raises(Error, match="insufficient available margin"):
        insert_order(db, db.client(999), db.stock())


def test_validate_rejects_selling_more_than_held(db):
    account, stock = db.client(), db.stock()
    db.place(account, stock, "BUY", 5)
    with pytest.raises(Error, match="insufficient holdings"):
        insert_order(db, account, stock, "SELL", 6)


@pytest.mark.parametrize("status", ["SUSPENDED", "CLOSED"])
def test_validate_rejects_an_account_that_is_not_active(db, status):
    account = db.client()
    db.run("UPDATE trading_account SET status = %s WHERE account_id = %s", (status, account))
    with pytest.raises(Error, match="not active"):
        insert_order(db, account, db.stock())


def test_validate_rejects_an_unknown_account(db):
    with pytest.raises(Error, match="unknown trading account"):
        insert_order(db, 99999999, db.stock())


# ---------------------------------------------------------------- settlement

def test_buy_opens_a_position_and_blocks_margin(db):
    account, stock = db.client(), db.stock()
    insert_fill(db, insert_order(db, account, stock))
    assert db.qty(account, stock) == 10
    assert db.ledger(account) == {"cash_bal": 100000, "margin_used": 1000,
                                  "avail_margin": 99000}


def test_second_buy_averages_the_cost(db):
    account, stock = db.client(), db.stock(100)
    db.place(account, stock, "BUY", 10)
    db.set_price(stock, 130)
    db.place(account, stock, "BUY", 20)
    row = db.one("SELECT net_qty, avg_price FROM v_portfolio WHERE account_id = %s", (account,))
    assert row == {"net_qty": 30, "avg_price": Decimal("120.00")}


def test_selling_everything_removes_the_position(db):
    account, stock = db.client(), db.stock()
    db.place(account, stock, "BUY", 10)
    db.place(account, stock, "SELL", 10)
    assert db.run("SELECT * FROM position WHERE account_id = %s", (account,)) == []


def test_selling_at_a_loss_releases_all_the_margin(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 50)
    db.place(account, stock, "SELL", 100)
    assert db.ledger(account) == {"cash_bal": 5000, "margin_used": 0, "avail_margin": 5000}


def test_selling_at_a_profit_credits_the_profit(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 200)
    db.place(account, stock, "SELL", 100)
    assert db.ledger(account) == {"cash_bal": 20000, "margin_used": 0, "avail_margin": 20000}


def test_a_partial_sell_releases_margin_at_average_cost(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 120)
    db.place(account, stock, "SELL", 40)
    assert db.ledger(account) == {"cash_bal": 10800, "margin_used": 6000, "avail_margin": 4800}


def test_fills_cannot_exceed_the_order(db):
    order = insert_order(db, db.client(), db.stock(), qty=1)
    with pytest.raises(Error):
        insert_fill(db, order, qty=2)


def test_a_cancelled_order_cannot_fill(db):
    order = insert_order(db, db.client(), db.stock())
    db.run("UPDATE orders SET status = 'CANCELLED' WHERE order_id = %s", (order,))
    with pytest.raises(Error):
        insert_fill(db, order)


def test_a_fill_cannot_be_worse_than_the_order_price(db):
    order = insert_order(db, db.client(), db.stock(), price=100)
    with pytest.raises(Error, match="worse than the order allows"):
        insert_fill(db, order, price=101)


def test_partial_fills_add_up(db):
    account, stock = db.client(), db.stock()
    order = insert_order(db, account, stock, qty=10)
    insert_fill(db, order, qty=4)
    state = "SELECT status, filled_qty FROM orders WHERE order_id = %s"
    assert db.one(state, (order,)) == {"status": "PENDING", "filled_qty": 4}
    insert_fill(db, order, qty=6)
    assert db.one(state, (order,)) == {"status": "EXECUTED", "filled_qty": 10}
    assert db.ledger(account)["margin_used"] == 1000


def test_a_resting_buy_is_checked_again_when_it_fills(db):
    account, stock = db.client(1000), db.stock()
    order = insert_order(db, account, stock)
    db.call("sp_cash_withdraw", account, 500)
    with pytest.raises(Error, match="insufficient available margin"):
        insert_fill(db, order)
    assert db.qty(account, stock) == 0


def test_cost_is_exact_over_many_uneven_trades(db):
    """The audit's case: rounding the average to 2 decimals gave 251.02."""
    account, stock = db.client(100000), db.stock(10)
    for price, qty in (("10.00", 3), ("10.01", 4), ("10.03", 7), ("10.07", 11)):
        db.set_price(stock, price)
        db.place(account, stock, "BUY", qty)
    assert db.ledger(account)["margin_used"] == Decimal("251.02")
    assert db.value("SELECT cost_basis FROM position WHERE account_id = %s",
                    (account,)) == Decimal("251.02")
    for _ in range(25):  # one share at a time, down to nothing
        db.place(account, stock, "SELL", 1)
    assert db.ledger(account) == {
        "cash_bal": Decimal("100000") + 25 * Decimal("10.07") - Decimal("251.02"),
        "margin_used": 0,
        "avail_margin": Decimal("100000") + 25 * Decimal("10.07") - Decimal("251.02")}


# ----------------------------------------------------- the money journal

def test_every_realised_profit_and_loss_is_journaled(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 30)
    for price in (120, 100, 70):  # profit, break-even, loss
        db.set_price(stock, price)
        db.place(account, stock, "SELL", 10)
    rows = db.run("SELECT txn_type, amount, balance_after FROM cash_transaction "
                  "WHERE account_id = %s AND trade_id IS NOT NULL ORDER BY txn_id", (account,))
    assert rows == [
        {"txn_type": "REALISED_PROFIT", "amount": 200, "balance_after": 10200},
        {"txn_type": "REALISED_LOSS", "amount": 300, "balance_after": 9900}]
    assert db.value("SELECT realized_pnl FROM ledger_account WHERE account_id = %s",
                    (account,)) == -100


@pytest.mark.parametrize("table", ["trade", "cash_transaction", "audit_log"])
@pytest.mark.parametrize("statement", ["UPDATE {} SET {}", "DELETE FROM {}"])
def test_history_cannot_be_edited(db, table, statement):
    column = {"trade": "qty = 1", "cash_transaction": "amount = 1", "audit_log": "message = ''"}
    with pytest.raises(Error, match="append-only"):
        db.run(statement.format(table, column[table]))


# ------------------------------------------------------------- price journal

def test_price_changes_are_journaled_once(db):
    stock = db.stock(100)
    db.set_price(stock, 101)
    db.set_price(stock, 101)
    prices = db.run("SELECT price FROM price_history WHERE stock_id = %s", (stock,))
    assert prices == [{"price": 101}]
