# Transaction lab guide

The lab (`/lab` in the app, `database/demos/` for the CLI) demonstrates the
transactional behaviour the rest of the system depends on. Everything runs
against the live database — nothing is mocked.

## How the two-session demos actually work

B1, B2 and B3 each open **two independent MySQL connections**. In the web
lab, session 2 of B2 runs on its own thread so it can genuinely block on
session 1's row lock; the elapsed block time is measured and reported
(typically ~1,200 ms, matching the artificial hold in session 1). In the CLI
versions you are the scheduler: two terminals, numbered steps.

Demos that commit rows (A1, C1) snapshot the affected position and ledger
rows before running and restore them after verifying, so the lab never
pollutes the book. Every run appends to `audit_log` under category `LAB`.

## A — Atomicity

**A1 · Commit.** Order insert → trade insert (settlement trigger fires) →
status update → `COMMIT`. Verification shows the order, the fill *and* the
settled position all present: the unit persisted as a whole.

**A2 · Rollback.** The order inserts cleanly; the trade insert collides with
an existing primary key (ERROR 1062). `ROLLBACK` removes the order too —
`SELECT COUNT(*)` returns 0. A statement succeeding earlier in a transaction
means nothing until commit.

**A3 · Constraint rollback.** On the over-leveraged account, blocking
another ₹9,99,999 would drive `avail_margin` negative. The UPDATE itself is
rejected by `chk_ledger_avail` (ERROR 3819); after rollback the ledger is
byte-for-byte unchanged. This is the defence that holds even if every
application-level check is deleted.

## B — Concurrency

**B1 · Lost update (the anomaly).** Both sessions read free margin = X with
plain SELECTs. S1 writes `X − 1800`; S2, still holding its stale X, writes
`X − 1250` — overwriting S1. Final value: `X − 1250`; ₹1,800 is gone and no
error was ever raised. The results table also shows the broken invariant:
`cash_bal − margin_used` no longer equals `avail_margin`.

**B2 · The fix.** Same workload, but each session does
`SELECT ... FOR UPDATE` first and applies a *relative* update. S2's lock
request blocks until S1 commits — the lab times this wait — then S2 reads
the fresh value. Final value: `X − 3050`. This is precisely the locking
inside `sp_place_order`.

**B3 · Dirty read.** S1 deducts ₹50,000 and does not commit. S2 at
`READ UNCOMMITTED` sees the deduction (phantom money); the same query at
`READ COMMITTED` does not — a contrast read in the same demo. S1 rolls back,
proving S2's first read was of data that never existed. InnoDB's default
`REPEATABLE READ` makes this anomaly impossible in normal operation.

## C — Savepoints

**C1 · Partial rollback.** A three-leg basket: legs 1 and 2 (RELIANCE, TCS)
insert and are checkpointed with `SAVEPOINT`. Leg 3 carries price 0.00 and
dies on `chk_orders_price`. `ROLLBACK TO SAVEPOINT leg2_done` discards only
leg 3; `COMMIT` lands legs 1 and 2. Verification: legs 1–2 exist, leg 3
does not.

## Suggested demo order

Run A1 → A2 → A3 to establish atomicity, then B1 immediately followed by B2
(the before/after pair is the highlight — point at the measured lock wait),
then B3, then C1. Close on the lab audit trail at the bottom of the page,
which now documents the entire session.
