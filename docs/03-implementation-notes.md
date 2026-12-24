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
`Check constraint 'chk_orders_price' is violated` rather than a number.

## Average cost without rounding drift

`trg_trade_settle` keeps the exact cost of a position. Storing an average rounded
to two decimals loses money slowly: 25 shares bought for 251.02 became 25 x 10.04
= 251.00. A partial sale removes

```sql
ROUND(CAST(v_cost AS DECIMAL(27,12)) * NEW.qty / v_held, 2)
```

MySQL keeps only four extra decimals in a division, so without the cast the value
would be rounded twice (once to six decimals, once to two) and could be a cent off
from the true half-up result.

A position sold to zero is deleted, and its last sale removes all remaining cost.

## Why the seed replays trades instead of inserting positions

`05_seed.sql` never writes `position` or blocked margin directly. It inserts
clients, cash and stocks, then replays 25 orders + fills *through the real
triggers*. Consequences:

- the starting book is built by the same code path that handles live orders, and
  the tests check that it reconciles;
- re-running the seed re-derives everything;
- the file doubles as a demonstration that the triggers work.

Account 110 is set up on purpose: it borrowed to buy one stock that then fell by a
third, so the closing `CALL sp_scan_margin_calls(...)` raises a margin call for the
risk desk to show.

## Stored procedures as the write API

The Flask app never hand-writes INSERT/UPDATE against financial tables; it
calls procedures. `sp_place_order` is the pattern:

```
lock ledger row (SELECT ... FOR UPDATE)     -- serialises per-account writes
read stock.current_price (FOR SHARE)         -- execution price; client never picks it
insert order                                 -- validation trigger can SIGNAL
insert trade                                 -- settlement trigger fires
write audit row                             
COMMIT                                       -- or EXIT HANDLER → ROLLBACK + RESIGNAL
```

The `FOR UPDATE` at the top is the lost-update fix that lab demo B2 shows. Every
procedure takes its locks in the same order (ledger, then order or call, then
position), one account at a time, at `READ COMMITTED`. Note that the settlement trigger reads the order row
inserted a statement earlier — same transaction, so it sees its own
uncommitted write; no intermediate commit is needed (or wanted).

## Bootstrap script

`scripts/init_db.py` executes the numbered SQL files in order over one
connection. The only non-trivial part is honouring `DELIMITER $$` blocks so
that trigger/procedure bodies survive statement splitting — which keeps the
`.sql` files fully usable in Workbench and the `mysql` CLI too.

## Application shape

- `app/db.py` — a pool that makes callers wait for a free connection, retries
  deadlocks, and resets a connection after an error, plus
  `raw_connection()` for the transaction lab, which needs dedicated
  sessions it can hold locks on.
- `app/services/` — all SQL lives here; routes only parse input, call a
  service, flash and redirect.
- Money is formatted with Indian digit grouping (`12,34,567.89`) by a
  custom Jinja filter.
- Credentials come from `.env` (gitignored); `.env.example` documents the
  variables. No secret is committed.
