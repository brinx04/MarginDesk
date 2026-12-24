"""Transaction lab: live ACID and concurrency demonstrations.

Every run works on its own rows in the lab_* tables, which nothing else reads.
A demo can therefore break its ledger on purpose without touching a client's
money, and two visitors can run demos at the same moment.

The SQL shown on the page is the SQL that was executed, not a description of it.
"""

import json
import threading
import time
import uuid

import mysql.connector

from app import db

OPENING_BALANCE = 500000
HOLD_SECONDS = 1.2  # how long B2 holds its lock, so the wait can be measured

DEMOS = [
    {
        "code": "A1", "section": "A — Atomicity",
        "title": "Commit: order and trade as one unit",
        "blurb": "An order and its fill are inserted inside one transaction and "
                 "committed. Both rows persist together, and a trigger blocks "
                 "the margin in the same unit.",
        "tone": "green",
    },
    {
        "code": "A2", "section": "A — Atomicity",
        "title": "Rollback: a failing step undoes the whole unit",
        "blurb": "The order inserts cleanly, then the trade insert hits a "
                 "duplicate primary key. ROLLBACK removes the order too, so "
                 "no half-executed order survives.",
        "tone": "red",
    },
    {
        "code": "A3", "section": "A — Atomicity",
        "title": "CHECK constraint as the last line of defence",
        "blurb": "A ledger update tries to push free margin below zero. The "
                 "CHECK constraint rejects the statement and the ledger is "
                 "untouched.",
        "tone": "red",
    },
    {
        "code": "B1", "section": "B — Concurrency",
        "title": "Lost update: two sessions, no locking",
        "blurb": "Two real connections read the same free margin, then both "
                 "write back absolute values. The second write silently erases "
                 "the first deduction.",
        "tone": "red",
    },
    {
        "code": "B2", "section": "B — Concurrency",
        "title": "SELECT ... FOR UPDATE: the pessimistic fix",
        "blurb": "Session 1 locks the ledger row. Session 2, on its own "
                 "connection and thread, blocks on the same lock (the wait is "
                 "measured), then reads the fresh value. Both deductions survive.",
        "tone": "green",
    },
    {
        "code": "B3", "section": "B — Concurrency",
        "title": "Dirty read under READ UNCOMMITTED",
        "blurb": "Session 1 updates the ledger but does not commit. Session 2 "
                 "sees the uncommitted value at READ UNCOMMITTED but not at "
                 "READ COMMITTED. Session 1 then rolls back.",
        "tone": "red",
    },
    {
        "code": "C1", "section": "C — Savepoints",
        "title": "Partial rollback in a three-leg basket order",
        "blurb": "One session. Legs 1 and 2 are checkpointed with SAVEPOINT. "
                 "Leg 3 violates a CHECK constraint, so the transaction rolls "
                 "back to the last savepoint and commits legs 1 and 2 only.",
        "tone": "blue",
    },
]

_BY_CODE = {d["code"]: d for d in DEMOS}


def demo_list():
    return DEMOS


def get_meta(code):
    return _BY_CODE.get(code)


# ---------------------------------------------------------------------------
# one run: private rows, its sessions and the recorded steps
# ---------------------------------------------------------------------------

class _Session:
    def __init__(self, run, name):
        self.run_record, self.name = run, name
        self.last_id = None
        self.conn = db.raw_connection(autocommit=True)

    def sql(self, label, statement, result=None, may_fail=False):
        """Execute one statement and record it exactly as it ran.

        `result` turns the first row into the text shown under the statement.
        With may_fail the error is recorded and returned instead of raised.
        """
        cur = self.conn.cursor(dictionary=True)
        row = error = None
        try:
            cur.execute(statement)
            if cur.with_rows:
                row = cur.fetchall()[0]
            self.last_id = cur.lastrowid
        except mysql.connector.Error as exc:
            if not may_fail:
                raise
            error = f"ERROR {exc.errno}: {exc.msg}"
        finally:
            cur.close()
        shown = error or (result(row) if callable(result) else result)
        self.run_record.step(self.name, label, statement, shown)
        return error if may_fail else row


class _Run:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.steps, self.sessions = [], []
        db.execute("INSERT INTO lab_ledger (run_id, cash_bal, margin_used, avail_margin) "
                   "VALUES (%s, %s, 0, %s)", (self.id, OPENING_BALANCE, OPENING_BALANCE))

    def session(self, name):
        self.sessions.append(_Session(self, name))
        return self.sessions[-1]

    def step(self, session, label, sql, result=None):
        self.steps.append({"session": session, "label": label, "sql": sql + ";",
                           "result": result})

    def ledger(self):
        return db.query_one("SELECT cash_bal, margin_used, avail_margin "
                            "FROM lab_ledger WHERE run_id = %s", (self.id,))

    def order_exists(self, order_id):
        return bool(db.query_one("SELECT 1 FROM lab_order WHERE order_id = %s", (order_id,)))

    def order_sql(self, symbol, qty, price):
        return ("INSERT INTO lab_order (run_id, symbol, qty, price)\n"
                f"VALUES ('{self.id}', '{symbol}', {qty}, {price})")

    def close(self):
        for s in self.sessions:
            s.conn.close()  # also rolls back anything left open
        db.execute("DELETE FROM lab_ledger WHERE run_id = %s", (self.id,))


def _money(value):
    return f"{value:,.2f}"


def _outcome(ok, status, headline, detail, tables):
    return {"status": status if ok else "failed",
            "headline": headline if ok else "The demo did not behave as expected. "
                                            "The steps show what happened.",
            "detail": detail, "tables": tables}


# ---------------------------------------------------------------------------
# demos
# ---------------------------------------------------------------------------

def _run_a1(run):
    s1 = run.session("S1")
    s1.sql("Open the transaction", "START TRANSACTION")
    s1.sql("Insert the order", run.order_sql("RELIANCE", 5, "2850.00"))
    order = s1.last_id
    s1.sql("Insert the fill; the trigger blocks 14,250 of margin",
           f"INSERT INTO lab_trade (order_id, qty, price) VALUES ({order}, 5, 2850.00)")
    s1.sql("Commit: all of it becomes visible together", "COMMIT")

    fills = db.query_one("SELECT COUNT(*) AS c FROM lab_trade WHERE order_id = %s", (order,))["c"]
    used = run.ledger()["margin_used"]
    return _outcome(
        run.order_exists(order) and fills == 1 and used == 14250, "committed",
        "The order, its fill and the blocked margin were committed as one unit.",
        "The ledger change came from a trigger inside the same transaction, so "
        "it can never be saved without the trade.",
        [{"title": "After COMMIT", "columns": ["Check", "Found", "Expected"],
          "rows": [["order rows", int(run.order_exists(order)), 1], ["fill rows", fills, 1],
                   ["margin used", _money(used), _money(14250)]]}])


def _run_a2(run):
    s1 = run.session("S1")
    s1.sql("An earlier order", run.order_sql("TCS", 1, "4100.00"))
    s1.sql("and its fill", f"INSERT INTO lab_trade (order_id, qty, price) "
                           f"VALUES ({s1.last_id}, 1, 4100.00)")
    taken = s1.last_id
    s1.sql("Open the transaction", "START TRANSACTION")
    s1.sql("Insert a new order: succeeds", run.order_sql("RELIANCE", 5, "2850.00"))
    order = s1.last_id
    error = s1.sql(f"Insert its fill with primary key {taken}, already taken: fails",
                   "INSERT INTO lab_trade (trade_id, order_id, qty, price)\n"
                   f"VALUES ({taken}, {order}, 5, 2850.00)", may_fail=True)
    s1.sql("Roll back the whole unit", "ROLLBACK")

    survived = run.order_exists(order)
    return _outcome(
        bool(error) and not survived, "rolled_back",
        "The fill failed, and ROLLBACK also removed the order that had succeeded.",
        "A statement that succeeded earlier in a transaction means nothing until COMMIT.",
        [{"title": "After ROLLBACK", "columns": ["Check", "Found", "Expected"],
          "rows": [[f"order {order}", int(survived), 0]]}])


def _run_a3(run):
    before = run.ledger()
    s1 = run.session("S1")
    error = s1.sql(
        "Try to block 9,99,999 on an account holding 5,00,000",
        "UPDATE lab_ledger SET avail_margin = avail_margin - 999999,\n"
        f"       margin_used = margin_used + 999999 WHERE run_id = '{run.id}'", may_fail=True)
    after = run.ledger()
    return _outcome(
        bool(error) and before == after, "rolled_back",
        "chk_lab_avail rejected the negative balance and the ledger is unchanged.",
        "A CHECK constraint is enforced for every client of the database, whatever "
        "the application does.",
        [{"title": "Ledger before and after",
          "columns": ["Moment", "cash", "margin used", "free margin"],
          "rows": [[moment, *(_money(v) for v in row.values())]
                   for moment, row in (("before", before), ("after", after))]}])


def _run_b1(run):
    s1, s2 = run.session("S1"), run.session("S2")
    read = f"SELECT avail_margin FROM lab_ledger WHERE run_id = '{run.id}'"
    write = ("UPDATE lab_ledger SET avail_margin = {}, margin_used = margin_used + {}\n"
             f"WHERE run_id = '{run.id}'")
    a = s1.sql("Session 1 reads the free margin, without a lock", read,
               lambda r: f"reads {_money(r['avail_margin'])}")["avail_margin"]
    b = s2.sql("Session 2 reads the same value, also without a lock", read,
               lambda r: f"reads {_money(r['avail_margin'])}")["avail_margin"]
    s1.sql("Session 1 writes its result (minus 1,800)", write.format(a - 1800, 1800))
    s2.sql("Session 2 writes its own stale result (minus 1,250)", write.format(b - 1250, 1250),
           "session 1's deduction has just been erased")

    row = run.ledger()
    expected = OPENING_BALANCE - 1800 - 1250
    lost = row["avail_margin"] - expected
    return _outcome(
        lost == 1800, "anomaly",
        f"Session 2 erased session 1's deduction: {_money(lost)} vanished with no error.",
        "Both sessions computed from a value they had read earlier. B2 shows the fix.",
        [{"title": "The damage", "columns": ["Metric", "Value"],
          "rows": [["free margin before", _money(OPENING_BALANCE)],
                   ["expected after both deductions", _money(expected)],
                   ["stored value", _money(row["avail_margin"])],
                   ["cash minus margin used", _money(row["cash_bal"] - row["margin_used"])]]}])


def _run_b2(run):
    s1, s2 = run.session("S1"), run.session("S2")
    lock = f"SELECT avail_margin FROM lab_ledger WHERE run_id = '{run.id}' FOR UPDATE"
    write = ("UPDATE lab_ledger SET avail_margin = avail_margin - {0}, "
             f"margin_used = margin_used + {{0}}\nWHERE run_id = '{run.id}'")
    begun, waited, failure = [], [], []

    def lock_acquired(row):
        waited.append(int((time.perf_counter() - begun[0]) * 1000))
        return f"waited {waited[0]} ms, then read {_money(row['avail_margin'])}"

    def session2():
        try:
            begun.append(time.perf_counter())
            s2.sql("Session 2 asks for the same lock and blocks until session 1 commits",
                   lock, lock_acquired)
            s2.sql("Session 2 deducts 1,250 from the fresh value", write.format(1250))
            s2.sql("Session 2 commits", "COMMIT")
        except mysql.connector.Error as exc:
            failure.append(exc)

    s1.sql("Session 1 opens a transaction", "START TRANSACTION")
    s1.sql("Session 1 locks the ledger row", lock,
           lambda r: f"reads {_money(r['avail_margin'])}, row lock held")
    s2.sql("Session 2 opens a transaction", "START TRANSACTION")
    worker = threading.Thread(target=session2)
    worker.start()
    time.sleep(HOLD_SECONDS)
    s1.sql("Session 1 deducts 1,800", write.format(1800))
    s1.sql(f"Session 1 commits after holding the lock for {HOLD_SECONDS} s", "COMMIT",
           "lock released")
    worker.join(60)
    if failure:
        raise failure[0]

    actual, expected = run.ledger()["avail_margin"], OPENING_BALANCE - 1800 - 1250
    wait = waited[0] if waited else 0
    return _outcome(
        actual == expected and wait >= HOLD_SECONDS * 500, "prevented",
        f"Session 2 waited {wait} ms for the row lock, then used the fresh value. Nothing lost.",
        "Same workload as B1. sp_place_order takes the same kind of lock on the "
        "account's ledger row for every real order.",
        [{"title": "Both deductions survived", "columns": ["Metric", "Value"],
          "rows": [["free margin before", _money(OPENING_BALANCE)],
                   ["expected after both deductions", _money(expected)],
                   ["stored value", _money(actual)], ["lock wait, session 2", f"{wait} ms"]]}])


def _run_b3(run):
    s1, s2 = run.session("S1"), run.session("S2")
    read = f"SELECT avail_margin FROM lab_ledger WHERE run_id = '{run.id}'"

    def shown(row):
        return f"reads {_money(row['avail_margin'])}"

    s1.sql("Session 1 opens a transaction", "START TRANSACTION")
    s1.sql("Session 1 deducts 50,000 and does not commit",
           "UPDATE lab_ledger SET avail_margin = avail_margin - 50000\n"
           f"WHERE run_id = '{run.id}'")
    s2.sql("Session 2 allows dirty reads",
           "SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    dirty = s2.sql("Session 2 sees money that was never committed", read, shown)["avail_margin"]
    s2.sql("Session 2 switches to committed data only",
           "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    clean = s2.sql("The same query no longer sees it", read, shown)["avail_margin"]
    s1.sql("Session 1 rolls back: the deduction never happened", "ROLLBACK")

    final = run.ledger()["avail_margin"]
    return _outcome(
        dirty == OPENING_BALANCE - 50000 and clean == final == OPENING_BALANCE, "anomaly",
        f"Session 2 read {_money(dirty)}, a balance that never existed.",
        "A margin decision based on that read would be wrong. InnoDB's default, "
        "REPEATABLE READ, never returns uncommitted data.",
        [{"title": "What each read saw", "columns": ["Read", "Value", "Real?"],
          "rows": [["READ UNCOMMITTED", _money(dirty), "no"],
                   ["READ COMMITTED", _money(clean), "yes"],
                   ["after the rollback", _money(final), "yes"]]}])


def _run_c1(run):
    s1 = run.session("S1")
    s1.sql("Open the basket transaction", "START TRANSACTION")
    s1.sql("Leg 1: buy 3 RELIANCE", run.order_sql("RELIANCE", 3, "2850.00"))
    leg1 = s1.last_id
    s1.sql("Checkpoint", "SAVEPOINT leg1_done")
    s1.sql("Leg 2: buy 2 TCS", run.order_sql("TCS", 2, "4120.00"))
    leg2 = s1.last_id
    s1.sql("Checkpoint", "SAVEPOINT leg2_done")
    error = s1.sql("Leg 3: a price of 0.00 fails", run.order_sql("INFY", 2, "0.00"), may_fail=True)
    s1.sql("Undo only what came after leg 2", "ROLLBACK TO SAVEPOINT leg2_done")
    s1.sql("Commit legs 1 and 2", "COMMIT")

    legs = db.query_one("SELECT COUNT(*) AS c FROM lab_order WHERE run_id = %s", (run.id,))["c"]
    ok1, ok2 = run.order_exists(leg1), run.order_exists(leg2)
    return _outcome(
        bool(error) and ok1 and ok2 and legs == 2, "committed",
        "Legs 1 and 2 were committed; only leg 3 was rolled back.",
        "A savepoint lets one bad leg fail without throwing the whole basket away.",
        [{"title": "Which legs survived", "columns": ["Leg", "Found", "Expected"],
          "rows": [["leg 1, RELIANCE", int(ok1), 1], ["leg 2, TCS", int(ok2), 1],
                   ["leg 3, INFY at 0.00", legs - ok1 - ok2, 0]]}])


_RUNNERS = {"A1": _run_a1, "A2": _run_a2, "A3": _run_a3,
            "B1": _run_b1, "B2": _run_b2, "B3": _run_b3, "C1": _run_c1}


# ---------------------------------------------------------------------------
# running and remembering
# ---------------------------------------------------------------------------

def run(code):
    """Run one demo, store its result and return it. result["run_id"] finds it again."""
    started = time.perf_counter()
    record = _Run()
    try:
        result = _RUNNERS[code](record)
    finally:
        record.close()
    result.update(code=code, run_id=record.id, steps=record.steps,
                  elapsed_ms=int((time.perf_counter() - started) * 1000),
                  ran_at=time.strftime("%H:%M:%S"))
    db.execute("DELETE FROM lab_run WHERE created_at < NOW() - INTERVAL 1 DAY")
    db.execute("INSERT INTO lab_run (run_id, code, status, headline, result) "
               "VALUES (%s, %s, %s, %s, %s)",
               (record.id, code, result["status"], result["headline"], json.dumps(result)))
    return result


def results(run_ids):
    """Stored results by demo code, for the run ids one visitor holds."""
    if not run_ids:
        return {}
    marks = ", ".join(["%s"] * len(run_ids))
    rows = db.query(f"SELECT code, result FROM lab_run WHERE run_id IN ({marks})", tuple(run_ids))
    return {r["code"]: json.loads(r["result"]) for r in rows}


def recent_runs(limit=15):
    """The public trail: what was run and how it ended, by anyone."""
    return db.query("SELECT code, status, headline, created_at FROM lab_run "
                    "ORDER BY created_at DESC, run_id LIMIT %s", (limit,))
