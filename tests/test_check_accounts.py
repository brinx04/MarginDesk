from decimal import Decimal

import check_accounts
import pytest


def fill(side, qty, price, account=1, stock=1):
    return {"account_id": account, "stock_id": stock, "side": side, "qty": qty,
            "price": Decimal(price), "margin_rate": Decimal("0.5")}


def test_replay_matches_a_hand_worked_example():
    """Buy 3 @ 10.00 and 4 @ 10.01 (cost 70.04, half of it margin);
    sell 2 @ 12.00 (cost 20.01, margin 10.01)."""
    qty, cost, margin, realised = check_accounts.replay(
        [fill("BUY", 3, "10.00"), fill("BUY", 4, "10.01"), fill("SELL", 2, "12.00")])
    assert qty[1, 1] == 5
    assert cost[1, 1] == Decimal("50.03")
    assert margin[1, 1] == Decimal("25.01")
    assert realised[1] == Decimal("3.99")


@pytest.mark.parametrize("total, part, whole, expected", [
    ("0.01", 1, 2, "0.01"), ("0.01", 1, 3, "0"), ("100", 1, 3, "33.33"), ("200", 1, 3, "66.67")])
def test_share_rounds_half_up(total, part, whole, expected):
    assert check_accounts.share_of(Decimal(total), part, whole) == Decimal(expected)


def test_check_notices_a_tampered_balance(db):
    account = db.client(1000)
    name = "cash = deposits - withdrawals + realised P&L"
    assert account not in check_accounts.check(db.conn)[name]
    db.run("UPDATE ledger_account SET cash_bal = cash_bal + 0.01 WHERE account_id = %s",
           (account,))
    try:
        assert account in check_accounts.check(db.conn)[name]
    finally:
        db.run("UPDATE ledger_account SET cash_bal = cash_bal - 0.01 WHERE account_id = %s",
               (account,))
