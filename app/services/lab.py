"""Transaction lab.

Live ACID and concurrency demonstrations, run against the real database.
Where a scenario involves two sessions (B1, B2, B3) the lab opens two
independent MySQL connections -- session 2 genuinely blocks on session 1's
row locks, and dirty reads genuinely happen under READ UNCOMMITTED.

Demos that commit rows (A1, C1) snapshot the affected position/ledger rows
first and restore them afterwards, so the lab can be run any number of
times without polluting the book.
"""

import threading
import time

import mysql.connector

from app import db

# Ananya Iyer's account: large free margin, safe to play with.
LAB_ACCOUNT = 106
# Account 110 (Meera Krishnan) is nearly fully leveraged -- used by A3.
POOR_ACCOUNT = 110

RELIANCE, TCS = 1, 2

DEMOS = [
    {
        "code": "A1", "section": "A — Atomicity",
        "title": "Commit: order and trade as one unit",
        "blurb": "An order and its fill are inserted inside one transaction and "
                 "committed. Both rows persist together, and the settlement "
                 "trigger moves the position and ledger in the same unit.",
        "tone": "green",
    },
    {
        "code": "A2", "section": "A — Atomicity",
        "title": "Rollback: a failing step undoes the whole unit",
        "blurb": "The order inserts cleanly, then the trade insert hits a "
                 "duplicate primary key. ROLLBACK removes the order too -- "
                 "the database never shows an order that half-executed.",
        "tone": "red",
    },
    {
        "code": "A3", "section": "A — Atomicity",
        "title": "CHECK constraint as the last line of defence",
        "blurb": "A ledger update tries to push available margin below zero. "
                 "The CHECK constraint rejects the statement and the "
                 "transaction rolls back with the ledger untouched.",
        "tone": "red",
    },
    {
        "code": "B1", "section": "B — Concurrency",
        "title": "Lost update: two sessions, no locking",
        "blurb": "Two real connections read the same available margin, then "
                 "both write back absolute values. The second write silently "
                 "erases the first deduction -- money disappears.",
        "tone": "red",
    },
    {
        "code": "B2", "section": "B — Concurrency",
        "title": "SELECT ... FOR UPDATE: the pessimistic fix",
        "blurb": "Session 1 locks the ledger row. Session 2 (a second "
                 "connection on its own thread) blocks on the same lock -- "
                 "the lab measures how long -- then reads the fresh value. "
                 "Both deductions survive.",
        "tone": "green",
    },
    {
        "code": "B3", "section": "B — Concurrency",
        "title": "Dirty read under READ UNCOMMITTED",
        "blurb": "Session 1 updates the ledger but does not commit. Session 2 "
                 "reads the uncommitted value at READ UNCOMMITTED, and the "
                 "same query at READ COMMITTED for contrast. Session 1 rolls "
                 "back: the dirty value never existed.",
        "tone": "red",
    },
    {
        "code": "C1", "section": "C — Savepoints",
        "title": "Partial rollback in a three-leg basket order",
        "blurb": "Legs 1 and 2 execute and are checkpointed with SAVEPOINT. "
                 "Leg 3 violates a CHECK constraint, so the transaction rolls "
                 "back to the last savepoint and commits legs 1 and 2 only.",
        "tone": "blue",
    },
]

_BY_CODE = {d["code"]: d for d in DEMOS}

# Last result per demo, kept in memory so the page survives the redirect.
last_results = {}


def demo_list():
    return DEMOS


def get_meta(code):
    return _BY_CODE.get(code)


# ---------------------------------------------------------------------------
# snapshot / restore of the lab account's book
# ---------------------------------------------------------------------------

def _snapshot_book(account_id, stock_ids):
    snap = {"positions": {}, "ledger": None}
    for sid in stock_ids:
        snap["positions"][sid] = db.query_one(
            "SELECT net_qty, avg_price, unrealized_pnl FROM position "
            "WHERE account_id = %s AND stock_id = %s", (account_id, sid))
    snap["ledger"] = db.query_one(
        "SELECT cash_bal, margin_used, avail_margin FROM ledger_account "
        "WHERE account_id = %s", (account_id,))
    return snap


def _restore_book(account_id, stock_ids, snap, order_ids):
    conn = db.raw_connection()
    cur = conn.cursor()
    try:
        conn.start_transaction()
        if order_ids:
            marks = ",".join(["%s"] * len(order_ids))
            cur.execute(f"DELETE FROM trade  WHERE order_id IN ({marks})", order_ids)
            cur.execute(f"DELETE FROM orders WHERE order_id IN ({marks})", order_ids)
        for sid in stock_ids:
            row = snap["positions"][sid]
            if row is None:
                cur.execute("DELETE FROM position WHERE account_id = %s AND stock_id = %s",
                            (account_id, sid))
            else:
                cur.execute(
                    "UPDATE position SET net_qty = %s, avg_price = %s, unrealized_pnl = %s "
                    "WHERE account_id = %s AND stock_id = %s",
                    (row["net_qty"], row["avg_price"], row["unrealized_pnl"],
                     account_id, sid))
        led = snap["ledger"]
        cur.execute(
            "UPDATE ledger_account SET cash_bal = %s, margin_used = %s, avail_margin = %s "
            "WHERE account_id = %s",
            (led["cash_bal"], led["margin_used"], led["avail_margin"], account_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()


def _restore_ledger(account_id, snap):
    led = snap["ledger"]
    db.execute(
        "UPDATE ledger_account SET cash_bal = %s, margin_used = %s, avail_margin = %s "
        "WHERE account_id = %s",
        (led["cash_bal"], led["margin_used"], led["avail_margin"], account_id))


def _audit(code, status, headline):
    db.execute(
        "INSERT INTO audit_log (category, ref_id, status, message) VALUES ('LAB', %s, %s, %s)",
        (code, status, headline[:500]))


def _step(steps, session, label, sql, result=None):
    steps.append({"session": session, "label": label,
                  "sql": sql.strip(), "result": result})


# ---------------------------------------------------------------------------
# demos
# ---------------------------------------------------------------------------

def _run_a1():
    steps = []
    snap = _snapshot_book(LAB_ACCOUNT, [RELIANCE])
    price = float(db.query_one(
        "SELECT current_price FROM stock WHERE stock_id = %s", (RELIANCE,))["current_price"])

    conn = db.raw_connection()
    cur = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        _step(steps, "S1", "Open the transaction", "START TRANSACTION;")

        cur.execute(
            "INSERT INTO orders (account_id, stock_id, side, qty, price, status) "
            "VALUES (%s, %s, 'BUY', 5, %s, 'PENDING')", (LAB_ACCOUNT, RELIANCE, price))
        order_id = cur.lastrowid
        _step(steps, "S1", f"Insert order #{order_id} (validation trigger passes)",
              f"INSERT INTO orders (account_id, stock_id, side, qty, price, status)\n"
              f"VALUES ({LAB_ACCOUNT}, {RELIANCE}, 'BUY', 5, {price:.2f}, 'PENDING');")

        cur.execute("INSERT INTO trade (order_id, qty, price) VALUES (%s, 5, %s)",
                    (order_id, price))
        trade_id = cur.lastrowid
        _step(steps, "S1", f"Insert trade #{trade_id} (settlement trigger fires)",
              f"INSERT INTO trade (order_id, qty, price)\nVALUES ({order_id}, 5, {price:.2f});")

        cur.execute("UPDATE orders SET status = 'EXECUTED' WHERE order_id = %s", (order_id,))
        conn.commit()
        _step(steps, "S1", "Mark executed and commit",
              f"UPDATE orders SET status = 'EXECUTED' WHERE order_id = {order_id};\nCOMMIT;")
    finally:
        cur.close()
        conn.close()

    order_row = db.query_one(
        "SELECT order_id, status FROM orders WHERE order_id = %s", (order_id,))
    trade_row = db.query_one(
        "SELECT trade_id FROM trade WHERE trade_id = %s", (trade_id,))
    pos_row = db.query_one(
        "SELECT net_qty, avg_price FROM position WHERE account_id = %s AND stock_id = %s",
        (LAB_ACCOUNT, RELIANCE))

    tables = [{
        "title": "After COMMIT — everything persisted together",
        "columns": ["Check", "Result"],
        "rows": [
            [f"orders row #{order_id}",
             f"EXISTS, status {order_row['status']}" if order_row else "MISSING"],
            [f"trade row #{trade_id}", "EXISTS" if trade_row else "MISSING"],
            ["position (settled by trigger)",
             f"{pos_row['net_qty']} sh @ avg {pos_row['avg_price']}" if pos_row else "MISSING"],
        ],
    }]

    ok = bool(order_row and trade_row)
    _restore_book(LAB_ACCOUNT, [RELIANCE], snap, [order_id])
    _step(steps, "—", "Lab cleanup", "-- demo rows removed, book restored to its prior state")

    headline = ("COMMIT made the order, its fill and the settlement permanent as one unit."
                if ok else "Unexpected: rows missing after commit.")
    _audit("A1", "COMMITTED" if ok else "FAILED", headline)
    return {"status": "committed" if ok else "anomaly",
            "headline": headline,
            "detail": "Atomicity on the success path: either every row of the unit "
                      "exists, or none do. Here, all of them do.",
            "steps": steps, "tables": tables}


def _run_a2():
    steps = []
    dup = db.query_one("SELECT MIN(trade_id) AS t FROM trade")
    dup_id = dup["t"] or 9001

    conn = db.raw_connection()
    cur = conn.cursor(dictionary=True)
    err_msg = None
    try:
        conn.start_transaction()
        _step(steps, "S1", "Open the transaction", "START TRANSACTION;")

        cur.execute(
            "INSERT INTO orders (account_id, stock_id, side, qty, price, status) "
            "VALUES (%s, %s, 'BUY', 5, 100.00, 'PENDING')", (LAB_ACCOUNT, RELIANCE))
        order_id = cur.lastrowid
        _step(steps, "S1", f"Insert order #{order_id} — succeeds",
              f"INSERT INTO orders (account_id, stock_id, side, qty, price, status)\n"
              f"VALUES ({LAB_ACCOUNT}, {RELIANCE}, 'BUY', 5, 100.00, 'PENDING');")

        try:
            cur.execute(
                "INSERT INTO trade (trade_id, order_id, qty, price) VALUES (%s, %s, 5, 100.00)",
                (dup_id, order_id))
        except mysql.connector.Error as exc:
            err_msg = exc.msg
            _step(steps, "S1", f"Insert trade with duplicate PK {dup_id} — FAILS",
                  f"INSERT INTO trade (trade_id, order_id, qty, price)\n"
                  f"VALUES ({dup_id}, {order_id}, 5, 100.00);",
                  result=f"ERROR {exc.errno}: {exc.msg}")

        conn.rollback()
        _step(steps, "S1", "Roll back the whole unit",
              "ROLLBACK;  -- removes the order insert as well")
    finally:
        cur.close()
        conn.close()

    count = db.query_one(
        "SELECT COUNT(*) AS c FROM orders WHERE order_id = %s", (order_id,))["c"]

    tables = [{
        "title": "After ROLLBACK — the order must not exist",
        "columns": ["Check", "Count", "Expected"],
        "rows": [[f"orders WHERE order_id = {order_id}", count, 0]],
    }]

    ok = count == 0 and err_msg is not None
    headline = (f"Trade insert failed (duplicate key {dup_id}); ROLLBACK also removed "
                f"order #{order_id}. No half-executed order survives."
                if ok else "Unexpected: order survived the rollback.")
    _audit("A2", "ROLLED_BACK" if ok else "FAILED", headline)
    return {"status": "rolled_back" if ok else "anomaly",
            "headline": headline,
            "detail": "Atomicity on the failure path: a transaction is all or "
                      "nothing, even when the failing statement is not the first one.",
            "steps": steps, "tables": tables}


def _run_a3():
    steps = []
    before = db.query_one(
        "SELECT cash_bal, margin_used, avail_margin FROM ledger_account "
        "WHERE account_id = %s", (POOR_ACCOUNT,))

    conn = db.raw_connection()
    cur = conn.cursor(dictionary=True)
    err_text = None
    try:
        conn.start_transaction()
        _step(steps, "S1", f"Account {POOR_ACCOUNT} holds only "
              f"{float(before['avail_margin']):,.2f} free margin",
              f"SELECT avail_margin FROM ledger_account WHERE account_id = {POOR_ACCOUNT};")

        try:
            cur.execute(
                "UPDATE ledger_account "
                "SET avail_margin = avail_margin - 999999, margin_used = margin_used + 999999 "
                "WHERE account_id = %s", (POOR_ACCOUNT,))
        except mysql.connector.Error as exc:
            err_text = f"ERROR {exc.errno}: {exc.msg}"
            _step(steps, "S1", "Try to block 9,99,999 — CHECK constraint fires",
                  f"UPDATE ledger_account\n"
                  f"SET avail_margin = avail_margin - 999999,\n"
                  f"    margin_used  = margin_used  + 999999\n"
                  f"WHERE account_id = {POOR_ACCOUNT};",
                  result=err_text)

        conn.rollback()
        _step(steps, "S1", "Roll back", "ROLLBACK;  -- nothing partial may remain")
    finally:
        cur.close()
        conn.close()

    after = db.query_one(
        "SELECT cash_bal, margin_used, avail_margin FROM ledger_account "
        "WHERE account_id = %s", (POOR_ACCOUNT,))

    unchanged = before == after
    tables = [{
        "title": f"Ledger of account {POOR_ACCOUNT}, before vs after",
        "columns": ["Moment", "cash_bal", "margin_used", "avail_margin"],
        "rows": [
            ["before", float(before["cash_bal"]), float(before["margin_used"]),
             float(before["avail_margin"])],
            ["after rollback", float(after["cash_bal"]), float(after["margin_used"]),
             float(after["avail_margin"])],
        ],
    }]

    ok = unchanged and err_text is not None
    headline = ("chk_ledger_avail rejected the negative balance; the ledger is "
                "byte-for-byte unchanged." if ok
                else "Unexpected: ledger changed or CHECK did not fire.")
    _audit("A3", "ROLLED_BACK" if ok else "FAILED", headline)
    return {"status": "rolled_back" if ok else "anomaly",
            "headline": headline,
            "detail": "Constraints are the database's own defence: even if every "
                      "application check is bypassed, the ledger cannot go negative.",
            "steps": steps, "tables": tables}


def _run_b1():
    steps = []
    snap = _snapshot_book(LAB_ACCOUNT, [])
    base = float(snap["ledger"]["avail_margin"])

    conn1 = db.raw_connection(autocommit=True)
    conn2 = db.raw_connection(autocommit=True)
    cur1 = conn1.cursor(dictionary=True)
    cur2 = conn2.cursor(dictionary=True)
    try:
        cur1.execute("SELECT avail_margin FROM ledger_account WHERE account_id = %s",
                     (LAB_ACCOUNT,))
        s1_read = float(cur1.fetchone()["avail_margin"])
        _step(steps, "S1", "Session 1 reads the free margin (no lock)",
              f"SELECT avail_margin FROM ledger_account WHERE account_id = {LAB_ACCOUNT};",
              result=f"reads {s1_read:,.2f}")

        cur2.execute("SELECT avail_margin FROM ledger_account WHERE account_id = %s",
                     (LAB_ACCOUNT,))
        s2_read = float(cur2.fetchone()["avail_margin"])
        _step(steps, "S2", "Session 2 reads the same value — also no lock",
              f"SELECT avail_margin FROM ledger_account WHERE account_id = {LAB_ACCOUNT};",
              result=f"reads {s2_read:,.2f} (stale copy)")

        cur1.execute(
            "UPDATE ledger_account SET avail_margin = %s, margin_used = margin_used + 1800 "
            "WHERE account_id = %s", (s1_read - 1800, LAB_ACCOUNT))
        _step(steps, "S1", "Session 1 writes back an absolute value (−1,800)",
              f"UPDATE ledger_account SET avail_margin = {s1_read - 1800:,.2f}, "
              f"margin_used = margin_used + 1800\nWHERE account_id = {LAB_ACCOUNT};")

        cur2.execute(
            "UPDATE ledger_account SET avail_margin = %s, margin_used = margin_used + 1250 "
            "WHERE account_id = %s", (s2_read - 1250, LAB_ACCOUNT))
        _step(steps, "S2", "Session 2 writes its own stale value (−1,250) — OVERWRITES S1",
              f"UPDATE ledger_account SET avail_margin = {s2_read - 1250:,.2f}, "
              f"margin_used = margin_used + 1250\nWHERE account_id = {LAB_ACCOUNT};",
              result="S1's deduction has just been erased")
    finally:
        cur1.close(); cur2.close()
        conn1.close(); conn2.close()

    row = db.query_one(
        "SELECT cash_bal, margin_used, avail_margin FROM ledger_account "
        "WHERE account_id = %s", (LAB_ACCOUNT,))
    actual = float(row["avail_margin"])
    expected = base - 1800 - 1250
    lost = round(actual - expected, 2)

    tables = [{
        "title": "The damage",
        "columns": ["Metric", "Value"],
        "rows": [
            ["free margin before", f"{base:,.2f}"],
            ["expected after both deductions", f"{expected:,.2f}"],
            ["actual stored value", f"{actual:,.2f}"],
            ["silently lost", f"{lost:,.2f}"],
            ["ledger invariant cash − used (now broken)",
             f"{float(row['cash_bal']) - float(row['margin_used']):,.2f} ≠ {actual:,.2f}"],
        ],
    }]

    _restore_ledger(LAB_ACCOUNT, snap)
    _step(steps, "—", "Lab cleanup", "-- ledger restored to its prior state")

    headline = (f"Session 2's write erased Session 1's deduction: {lost:,.2f} "
                "vanished without any error being raised.")
    _audit("B1", "ANOMALY", headline)
    return {"status": "anomaly", "headline": headline,
            "detail": "Read-modify-write on two connections with no locking. Both "
                      "UPDATEs succeeded; the database did exactly what it was told, "
                      "and the money is still gone. B2 shows the fix.",
            "steps": steps, "tables": tables}


def _run_b2():
    steps = []
    snap = _snapshot_book(LAB_ACCOUNT, [])
    base = float(snap["ledger"]["avail_margin"])
    HOLD_SECONDS = 1.2

    s2 = {}

    def session2():
        conn2 = db.raw_connection()
        cur2 = conn2.cursor(dictionary=True)
        try:
            conn2.start_transaction()
            t0 = time.perf_counter()
            cur2.execute(
                "SELECT avail_margin FROM ledger_account WHERE account_id = %s FOR UPDATE",
                (LAB_ACCOUNT,))
            s2["fresh"] = float(cur2.fetchone()["avail_margin"])
            s2["waited_ms"] = int((time.perf_counter() - t0) * 1000)
            cur2.execute(
                "UPDATE ledger_account SET avail_margin = avail_margin - 1250, "
                "margin_used = margin_used + 1250 WHERE account_id = %s", (LAB_ACCOUNT,))
            conn2.commit()
        finally:
            cur2.close()
            conn2.close()

    conn1 = db.raw_connection()
    cur1 = conn1.cursor(dictionary=True)
    try:
        conn1.start_transaction()
        cur1.execute(
            "SELECT avail_margin FROM ledger_account WHERE account_id = %s FOR UPDATE",
            (LAB_ACCOUNT,))
        s1_read = float(cur1.fetchone()["avail_margin"])
        _step(steps, "S1", "Session 1 locks the ledger row",
              f"START TRANSACTION;\nSELECT avail_margin FROM ledger_account\n"
              f"WHERE account_id = {LAB_ACCOUNT} FOR UPDATE;",
              result=f"reads {s1_read:,.2f}, row lock held")

        worker = threading.Thread(target=session2)
        worker.start()
        _step(steps, "S2", "Session 2 (second connection) requests the same lock",
              f"START TRANSACTION;\nSELECT avail_margin FROM ledger_account\n"
              f"WHERE account_id = {LAB_ACCOUNT} FOR UPDATE;",
              result="BLOCKED — waiting for Session 1's lock")

        time.sleep(HOLD_SECONDS)  # hold the lock so the wait is measurable
        cur1.execute(
            "UPDATE ledger_account SET avail_margin = avail_margin - 1800, "
            "margin_used = margin_used + 1800 WHERE account_id = %s", (LAB_ACCOUNT,))
        conn1.commit()
        _step(steps, "S1", f"Session 1 deducts 1,800 and commits after ~{HOLD_SECONDS:.1f}s",
              "UPDATE ledger_account SET avail_margin = avail_margin - 1800,\n"
              f"       margin_used = margin_used + 1800 WHERE account_id = {LAB_ACCOUNT};\n"
              "COMMIT;  -- lock released")

        worker.join(timeout=30)
        _step(steps, "S2", "Session 2 unblocks with the fresh value and commits −1,250",
              "UPDATE ledger_account SET avail_margin = avail_margin - 1250,\n"
              f"       margin_used = margin_used + 1250 WHERE account_id = {LAB_ACCOUNT};\n"
              "COMMIT;",
              result=f"waited {s2.get('waited_ms', '?')} ms for the lock, then read "
                     f"{s2.get('fresh', 0):,.2f} (not the stale value)")
    finally:
        cur1.close()
        conn1.close()

    actual = float(db.query_one(
        "SELECT avail_margin FROM ledger_account WHERE account_id = %s",
        (LAB_ACCOUNT,))["avail_margin"])
    expected = base - 1800 - 1250

    tables = [{
        "title": "Both deductions survived",
        "columns": ["Metric", "Value"],
        "rows": [
            ["free margin before", f"{base:,.2f}"],
            ["expected after both deductions", f"{expected:,.2f}"],
            ["actual stored value", f"{actual:,.2f}"],
            ["measured lock wait (session 2)", f"{s2.get('waited_ms', '?')} ms"],
        ],
    }]

    ok = abs(actual - expected) < 0.01
    _restore_ledger(LAB_ACCOUNT, snap)
    _step(steps, "—", "Lab cleanup", "-- ledger restored to its prior state")

    headline = (f"Session 2 genuinely waited {s2.get('waited_ms', '?')} ms on the row lock, "
                "then applied its deduction on the fresh value. Nothing lost."
                if ok else "Unexpected final value — check the audit log.")
    _audit("B2", "COMMITTED" if ok else "FAILED", headline)
    return {"status": "prevented" if ok else "anomaly", "headline": headline,
            "detail": "Same workload as B1, but SELECT ... FOR UPDATE serialises the "
                      "two sessions. This is exactly what sp_place_order does on "
                      "every real order.",
            "steps": steps, "tables": tables}


def _run_b3():
    steps = []
    base = float(db.query_one(
        "SELECT avail_margin FROM ledger_account WHERE account_id = %s",
        (LAB_ACCOUNT,))["avail_margin"])

    conn1 = db.raw_connection()
    conn2 = db.raw_connection(autocommit=True)
    cur1 = conn1.cursor(dictionary=True)
    cur2 = conn2.cursor(dictionary=True)
    try:
        conn1.start_transaction()
        cur1.execute(
            "UPDATE ledger_account SET avail_margin = avail_margin - 50000 "
            "WHERE account_id = %s", (LAB_ACCOUNT,))
        _step(steps, "S1", "Session 1 deducts 50,000 but does NOT commit",
              "START TRANSACTION;\nUPDATE ledger_account SET avail_margin = avail_margin - 50000\n"
              f"WHERE account_id = {LAB_ACCOUNT};\n-- no COMMIT yet")

        cur2.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
        cur2.execute("SELECT avail_margin FROM ledger_account WHERE account_id = %s",
                     (LAB_ACCOUNT,))
        dirty = float(cur2.fetchone()["avail_margin"])
        _step(steps, "S2", "Session 2 reads at READ UNCOMMITTED — sees the dirty value",
              "SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;\n"
              f"SELECT avail_margin FROM ledger_account WHERE account_id = {LAB_ACCOUNT};",
              result=f"reads {dirty:,.2f} — data that was never committed")

        cur2.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        cur2.execute("SELECT avail_margin FROM ledger_account WHERE account_id = %s",
                     (LAB_ACCOUNT,))
        clean = float(cur2.fetchone()["avail_margin"])
        _step(steps, "S2", "Same query at READ COMMITTED — dirty value invisible",
              "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;\n"
              f"SELECT avail_margin FROM ledger_account WHERE account_id = {LAB_ACCOUNT};",
              result=f"reads {clean:,.2f} — only committed data")

        conn1.rollback()
        _step(steps, "S1", "Session 1 rolls back",
              "ROLLBACK;  -- the 50,000 deduction never happened")
    finally:
        cur1.close(); cur2.close()
        conn1.close(); conn2.close()

    final = float(db.query_one(
        "SELECT avail_margin FROM ledger_account WHERE account_id = %s",
        (LAB_ACCOUNT,))["avail_margin"])

    tables = [{
        "title": "What each read saw",
        "columns": ["Read", "Value", "Real?"],
        "rows": [
            ["S2 @ READ UNCOMMITTED (dirty)", f"{dirty:,.2f}", "no — phantom money"],
            ["S2 @ READ COMMITTED", f"{clean:,.2f}", "yes"],
            ["final value after S1 rollback", f"{final:,.2f}", "yes"],
        ],
    }]

    ok = abs(final - base) < 0.01 and abs(dirty - (base - 50000)) < 0.01
    headline = (f"Session 2 acted on {dirty:,.2f} — a balance that never existed. "
                "After the rollback the truth is {:,.2f}.".format(final))
    _audit("B3", "ANOMALY" if ok else "FAILED", headline)
    return {"status": "anomaly" if ok else "anomaly", "headline": headline,
            "detail": "A margin decision made on the dirty read (e.g. approving an "
                      "order) would have been based on phantom data. InnoDB's default "
                      "REPEATABLE READ makes this impossible, as the contrast read shows.",
            "steps": steps, "tables": tables}


def _run_c1():
    steps = []
    snap = _snapshot_book(LAB_ACCOUNT, [RELIANCE, TCS])
    prices = {r["stock_id"]: float(r["current_price"]) for r in db.query(
        "SELECT stock_id, current_price FROM stock WHERE stock_id IN (%s, %s)",
        (RELIANCE, TCS))}

    conn = db.raw_connection()
    cur = conn.cursor(dictionary=True)
    order_ids = []
    err_text = None
    try:
        conn.start_transaction()
        _step(steps, "S1", "Open the basket transaction", "START TRANSACTION;")

        # Leg 1 — RELIANCE
        cur.execute(
            "INSERT INTO orders (account_id, stock_id, side, qty, price, status) "
            "VALUES (%s, %s, 'BUY', 3, %s, 'EXECUTED')",
            (LAB_ACCOUNT, RELIANCE, prices[RELIANCE]))
        leg1 = cur.lastrowid
        order_ids.append(leg1)
        cur.execute("INSERT INTO trade (order_id, qty, price) VALUES (%s, 3, %s)",
                    (leg1, prices[RELIANCE]))
        cur.execute("SAVEPOINT leg1_done")
        _step(steps, "S1", f"Leg 1: BUY 3 RELIANCE (order #{leg1}) — checkpoint",
              f"INSERT INTO orders ... VALUES ({LAB_ACCOUNT}, RELIANCE, 'BUY', 3, "
              f"{prices[RELIANCE]:.2f});\nINSERT INTO trade ...;\nSAVEPOINT leg1_done;")

        # Leg 2 — TCS
        cur.execute(
            "INSERT INTO orders (account_id, stock_id, side, qty, price, status) "
            "VALUES (%s, %s, 'BUY', 2, %s, 'EXECUTED')",
            (LAB_ACCOUNT, TCS, prices[TCS]))
        leg2 = cur.lastrowid
        order_ids.append(leg2)
        cur.execute("INSERT INTO trade (order_id, qty, price) VALUES (%s, 2, %s)",
                    (leg2, prices[TCS]))
        cur.execute("SAVEPOINT leg2_done")
        _step(steps, "S1", f"Leg 2: BUY 2 TCS (order #{leg2}) — checkpoint",
              f"INSERT INTO orders ... VALUES ({LAB_ACCOUNT}, TCS, 'BUY', 2, "
              f"{prices[TCS]:.2f});\nINSERT INTO trade ...;\nSAVEPOINT leg2_done;")

        # Leg 3 — invalid price
        try:
            cur.execute(
                "INSERT INTO orders (account_id, stock_id, side, qty, price, status) "
                "VALUES (%s, %s, 'BUY', 2, 0.00, 'PENDING')", (LAB_ACCOUNT, RELIANCE))
        except mysql.connector.Error as exc:
            err_text = f"ERROR {exc.errno}: {exc.msg}"
            _step(steps, "S1", "Leg 3: price 0.00 violates chk_orders_price — FAILS",
                  f"INSERT INTO orders ... VALUES ({LAB_ACCOUNT}, RELIANCE, 'BUY', 2, "
                  "0.00, 'PENDING');", result=err_text)

        cur.execute("ROLLBACK TO SAVEPOINT leg2_done")
        conn.commit()
        _step(steps, "S1", "Rewind to the last good checkpoint, commit legs 1 and 2",
              "ROLLBACK TO SAVEPOINT leg2_done;  -- only leg 3 undone\nCOMMIT;")
    finally:
        cur.close()
        conn.close()

    leg1_ok = db.query_one("SELECT COUNT(*) AS c FROM orders WHERE order_id = %s",
                           (leg1,))["c"] == 1
    leg2_ok = db.query_one("SELECT COUNT(*) AS c FROM orders WHERE order_id = %s",
                           (leg2,))["c"] == 1

    tables = [{
        "title": "Which legs survived",
        "columns": ["Leg", "Expected", "Actual"],
        "rows": [
            [f"Leg 1 — order #{leg1} (RELIANCE)", "EXISTS", "EXISTS" if leg1_ok else "MISSING"],
            [f"Leg 2 — order #{leg2} (TCS)", "EXISTS", "EXISTS" if leg2_ok else "MISSING"],
            ["Leg 3 — invalid order", "MISSING", "MISSING" if err_text else "EXISTS"],
        ],
    }]

    ok = leg1_ok and leg2_ok and err_text is not None
    _restore_book(LAB_ACCOUNT, [RELIANCE, TCS], snap, order_ids)
    _step(steps, "—", "Lab cleanup", "-- demo rows removed, book restored to its prior state")

    headline = ("Legs 1 and 2 committed; leg 3 alone was rolled back to the savepoint."
                if ok else "Unexpected leg state — check the audit log.")
    _audit("C1", "COMMITTED" if ok else "FAILED", headline)
    return {"status": "committed" if ok else "anomaly", "headline": headline,
            "detail": "SAVEPOINT gives sub-transaction granularity: one bad leg does "
                      "not force the whole basket to be thrown away.",
            "steps": steps, "tables": tables}


_RUNNERS = {"A1": _run_a1, "A2": _run_a2, "A3": _run_a3,
            "B1": _run_b1, "B2": _run_b2, "B3": _run_b3, "C1": _run_c1}


def run(code):
    runner = _RUNNERS.get(code)
    if runner is None:
        return None
    started = time.perf_counter()
    result = runner()
    result["code"] = code
    result["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
    result["ran_at"] = time.strftime("%H:%M:%S")
    last_results[code] = result
    return result
