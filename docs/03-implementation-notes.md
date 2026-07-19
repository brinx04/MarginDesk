# Implementation notes

Decisions that are not obvious from reading the schema top to bottom.

## Naming

- **`orders`, not `order`** — ORDER is a reserved word; a table named
  `order` forces backticks into every query that touches it. Renamed once,
  problem gone forever.
- **`side`, not `type`** — BUY/SELL is an order's *side* in actual trading
  vocabulary; `type` collides mentally with SQL types.
- **`placed_at` / `executed_at`, not `timestamp`** — `TIMESTAMP` is a MySQL
  type name, and two tables with a column called `timestamp` invite join
  mistakes.
- Snake_case throughout (`trading_account`, `margin_call`) to match the
  relational model in the design doc.

## ENUM + CHECK instead of free VARCHAR

Status and side columns are ENUMs (`'BUY','SELL'`, `'OPEN','RESOLVED',
'LIQUIDATED'`, …), which documents the domain in the schema itself and
rejects typos at insert time. Financial columns carry *named* CHECK
constraints so that error messages read
`Check constraint 'chk_ledger_avail' is violated` rather than a number.

## The settlement trigger's weighted average

`trg_trade_settle` upserts positions with `INSERT ... ON DUPLICATE KEY
UPDATE`, leaning on the `UNIQUE (account_id, stock_id)` key. One subtlety:
MySQL evaluates the UPDATE assignments left to right, so `avg_price` must be
recomputed *before* `net_qty` is overwritten:

```sql
ON DUPLICATE KEY UPDATE
    avg_price = ROUND((avg_price * net_qty + NEW.price * NEW.qty)
                      / (net_qty + NEW.qty), 2),
    net_qty   = net_qty + NEW.qty;
```

Swap the two lines and every average is silently wrong. The ledger update
reads current values into locals first and writes once, for the same reason.

A position sold to zero is **deleted**, not left at qty 0 — a lingering zero
row would let the SELL validation pass against nothing.

## Why the seed replays trades instead of inserting positions

`05_seed.sql` never writes `position` or blocked margin directly. It inserts
clients, cash and stocks, then replays 25 orders + fills *through the real
triggers*. Consequences:

- the starting book cannot be internally inconsistent — the same code path
  that handles live orders produced it;
- re-running the seed re-derives everything;
- the file doubles as a demonstration that the triggers work.

The one deliberately engineered datum: account 110 is over-leveraged so that
the closing `CALL sp_scan_margin_calls(...)` organically raises a margin
call for the risk desk to show.

## Stored procedures as the write API

The Flask app never hand-writes INSERT/UPDATE against financial tables; it
calls procedures. `sp_place_order` is the pattern:

```
lock ledger row (SELECT ... FOR UPDATE)     -- serialises per-account writes
read stock.current_price (FOR SHARE)         -- execution price; client never picks it
insert order                                 -- validation trigger can SIGNAL
insert trade                                 -- settlement trigger fires
mark order EXECUTED, write audit row
COMMIT                                       -- or EXIT HANDLER → ROLLBACK + RESIGNAL
```

The `FOR UPDATE` at the top is exactly the lost-update fix that lab demo B2
proves the need for. Note that the settlement trigger reads the order row
inserted a statement earlier — same transaction, so it sees its own
uncommitted write; no intermediate commit is needed (or wanted).

## Bootstrap script

`scripts/init_db.py` executes the numbered SQL files in order over one
connection. The only non-trivial part is honouring `DELIMITER $$` blocks so
that trigger/procedure bodies survive statement splitting — which keeps the
`.sql` files fully usable in Workbench and the `mysql` CLI too.

## Application shape

- `app/db.py` — a 5-connection pool for page queries, plus
  `raw_connection()` for the transaction lab, which needs dedicated
  sessions it can hold locks on.
- `app/services/` — all SQL lives here; routes only parse input, call a
  service, flash and redirect.
- Money is formatted with Indian digit grouping (`12,34,567.89`) by a
  custom Jinja filter.
- Credentials come from `.env` (gitignored); `.env.example` documents the
  variables. No secret is committed.
