"""Recompute every account from its trades and cash movements, and compare.

The replay below is plain Python on purpose: it shares no code with the
triggers, so an error in the settlement SQL shows up as a difference.

    python scripts/check_accounts.py      # uses .env; exit code 1 on a mismatch
"""

import os
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

CENT = Decimal("0.01")


def share_of(total, part, whole):
    """total * part / whole, rounded half-up to a cent with no binary error."""
    cents = Fraction(total) * 100 * part / whole
    return Decimal((2 * cents.numerator + cents.denominator)
                   // (2 * cents.denominator)) / 100


def replay(trades):
    """Shares, cost, blocked margin and realised P&L implied by a list of fills."""
    cost = defaultdict(Decimal)
    margin = defaultdict(Decimal)
    qty = defaultdict(int)
    realised = defaultdict(Decimal)
    for t in trades:
        account, key = t["account_id"], (t["account_id"], t["stock_id"])
        value = (t["qty"] * t["price"]).quantize(CENT, ROUND_HALF_UP)
        if t["side"] == "BUY":
            qty[key] += t["qty"]
            cost[key] += value
            margin[key] += (value * t["margin_rate"]).quantize(CENT, ROUND_HALF_UP)
        else:
            held = qty[key] or t["qty"]
            relieved = share_of(cost[key], t["qty"], held)
            margin[key] -= share_of(margin[key], t["qty"], held)
            qty[key] -= t["qty"]
            cost[key] -= relieved
            realised[account] += value - relieved
    return qty, cost, margin, realised


def check(conn):
    """Return {check name: [offending ids]}; empty lists mean it passed."""
    cur = conn.cursor(dictionary=True)

    def rows(sql):
        cur.execute(sql)
        return cur.fetchall()

    # One snapshot, so a busy database cannot look inconsistent.
    conn.rollback()
    cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
    qty, cost, margin, realised = replay(rows(
        "SELECT o.account_id, o.stock_id, o.side, o.margin_rate, t.qty, t.price "
        "FROM trade t JOIN orders o USING (order_id) ORDER BY t.trade_id"))
    ledgers = rows("SELECT * FROM ledger_account")
    deposits = {r["account_id"]: r["net"] for r in rows(
        "SELECT account_id, SUM(CASE txn_type WHEN 'DEPOSIT' THEN amount "
        "WHEN 'WITHDRAWAL' THEN -amount ELSE 0 END) AS net "
        "FROM cash_transaction GROUP BY account_id")}
    held = {(r["account_id"], r["stock_id"]):
            (r["net_qty"], r["cost_basis"], r["margin_blocked"])
            for r in rows("SELECT * FROM position")}
    journal = rows("SELECT account_id, txn_type, amount, balance_after "
                   "FROM cash_transaction ORDER BY txn_id")
    overfilled = rows("SELECT o.order_id FROM orders o JOIN trade t USING (order_id) "
                      "GROUP BY o.order_id, o.qty HAVING SUM(t.qty) > o.qty")
    duplicate_calls = rows("SELECT account_id FROM margin_call WHERE status = 'OPEN' "
                           "GROUP BY account_id HAVING COUNT(*) > 1")
    conn.rollback()
    cur.close()

    blocked = defaultdict(Decimal)
    for (account, _), amount in margin.items():
        blocked[account] += amount
    expected_held = {k: (q, cost[k], margin[k]) for k, q in qty.items() if q}

    balance, wrong_balance = defaultdict(Decimal), set()
    for j in journal:
        sign = 1 if j["txn_type"] in ("DEPOSIT", "REALISED_PROFIT") else -1
        balance[j["account_id"]] += sign * j["amount"]
        if balance[j["account_id"]] != j["balance_after"]:
            wrong_balance.add(j["account_id"])

    return {
        "cash = deposits - withdrawals + realised P&L": [
            row["account_id"] for row in ledgers
            if row["cash_bal"] != deposits.get(row["account_id"], 0) + realised[row["account_id"]]],
        "cash = sum of the journal": [
            row["account_id"] for row in ledgers if row["cash_bal"] != balance[row["account_id"]]],
        "every journal row has the right running balance": sorted(wrong_balance),
        "realised P&L matches the trades": [
            row["account_id"] for row in ledgers
            if row["realized_pnl"] != realised[row["account_id"]]],
        "margin used = margin of the open positions": [
            row["account_id"] for row in ledgers
            if row["margin_used"] != blocked[row["account_id"]]],
        "free margin = cash - margin used": [
            row["account_id"] for row in ledgers
            if row["avail_margin"] != row["cash_bal"] - row["margin_used"]],
        "positions (shares, cost, margin) match the trades": sorted(
            {k[0] for k in expected_held.keys() | held.keys()
             if expected_held.get(k) != held.get(k)}),
        "no order is overfilled": [r["order_id"] for r in overfilled],
        "at most one open margin call per account": [
            r["account_id"] for r in duplicate_calls],
    }


def report(result, log=print):
    for name, bad in result.items():
        log(f"  {'FAIL' if bad else 'ok  '} {name}"
            + (f": {len(bad)} wrong, e.g. {bad[:5]}" if bad else ""))
    return sum(1 for bad in result.values() if bad)


def main():
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_ADMIN_USER", "root"), password=os.getenv("DB_ADMIN_PASSWORD", ""),
        database=os.getenv("DB_NAME", "margin_trading_db"))
    failed = report(check(conn))
    conn.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
