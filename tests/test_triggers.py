"""trg_order_validate, trg_trade_settle and trg_stock_price_history."""

from decimal import Decimal

import pytest
from conftest import bug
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


@bug("A1", "a loss leaves margin blocked after the position is closed")
def test_selling_at_a_loss_releases_all_the_margin(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 50)
    db.place(account, stock, "SELL", 100)
    assert db.ledger(account) == {"cash_bal": 5000, "margin_used": 0, "avail_margin": 5000}


@bug("A2", "the profit is discarded")
def test_selling_at_a_profit_credits_the_profit(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 200)
    db.place(account, stock, "SELL", 100)
    assert db.ledger(account) == {"cash_bal": 20000, "margin_used": 0, "avail_margin": 20000}


@bug("A3", "margin is released at the sale value, not at cost")
def test_a_partial_sell_releases_margin_at_average_cost(db):
    account, stock = db.client(10000), db.stock(100)
    db.place(account, stock, "BUY", 100)
    db.set_price(stock, 120)
    db.place(account, stock, "SELL", 40)
    assert db.ledger(account) == {"cash_bal": 10800, "margin_used": 6000, "avail_margin": 4800}


@bug("new", "fills are not checked against the order")
def test_fills_cannot_exceed_the_order(db):
    order = insert_order(db, db.client(), db.stock(), qty=1)
    with pytest.raises(Error):
        insert_fill(db, order, qty=2)


@bug("new", "fills are not checked against the order")
def test_a_cancelled_order_cannot_fill(db):
    order = insert_order(db, db.client(), db.stock())
    db.run("UPDATE orders SET status = 'CANCELLED' WHERE order_id = %s", (order,))
    with pytest.raises(Error):
        insert_fill(db, order)


# ------------------------------------------------------------- price journal

def test_price_changes_are_journaled_once(db):
    stock = db.stock(100)
    db.set_price(stock, 101)
    db.set_price(stock, 101)
    prices = db.run("SELECT price FROM price_history WHERE stock_id = %s", (stock,))
    assert prices == [{"price": 101}]
