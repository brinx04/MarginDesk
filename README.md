# MarginDesk

A margin trading brokerage back-office built around a MySQL 8 database that
does the heavy lifting itself. Orders are validated by triggers, settlement
is a trigger, money movement goes through stored procedures, and a built-in
**transaction lab** demonstrates ACID properties and concurrency anomalies on
two real database connections — locks genuinely block, dirty reads genuinely
happen.

The Flask app on top is deliberately thin: it renders what the database
already guarantees.

## What the database enforces

The interesting logic lives in `database/`, not in Python:

- **`trg_order_validate`** (BEFORE INSERT on `orders`) — an order physically
  cannot enter the book unless the account is active, a BUY fits inside free
  margin, and a SELL is covered by holdings. Bypassing the app changes nothing.
- **`trg_trade_settle`** (AFTER INSERT on `trade`) — a fill atomically upserts
  the position with a weighted-average cost and blocks/releases ledger margin
  in the same transaction as the trade row.
- **`trg_stock_price_history`** — every price change is journaled.
- **Named CHECK constraints** keep quantities positive and the ledger
  non-negative; the lab deliberately runs into them.
- **Seven stored procedures** (`sp_place_order`, `sp_open_client`,
  `sp_cash_deposit`, `sp_cash_withdraw`, `sp_scan_margin_calls`,
  `sp_resolve_margin_call`, `sp_tick_prices`) wrap every multi-statement
  operation in a transaction with `SELECT ... FOR UPDATE` serialisation and
  rollback-on-error handlers.
- **Five views** (`v_portfolio`, `v_account_overview`, `v_order_blotter`,
  `v_sector_exposure`, `v_open_margin_calls`) form the reporting layer.

A detail worth knowing: the seed script inserts only clients, cash and stocks
directly. Every position and every blocked rupee is produced by **replaying
orders and trades through the real triggers**, so the starting book is
consistent because the system itself built it.

## Schema

```mermaid
erDiagram
    USER ||--|| TRADING_ACCOUNT : owns
    USER ||--|| DEMAT_ACCOUNT : owns
    TRADING_ACCOUNT ||--|| LEDGER_ACCOUNT : "funds"
    TRADING_ACCOUNT ||--o{ ORDERS : places
    TRADING_ACCOUNT ||--o{ POSITION : holds
    TRADING_ACCOUNT ||--o{ MARGIN_CALL : receives
    TRADING_ACCOUNT ||--o{ CASH_TRANSACTION : moves
    STOCK ||--o{ ORDERS : "is traded via"
    STOCK ||--o{ POSITION : "is held as"
    STOCK ||--o{ PRICE_HISTORY : "is journaled in"
    ORDERS ||--o{ TRADE : "fills as"
```

Twelve tables: `user`, `trading_account`, `demat_account`, `ledger_account`,
`stock`, `orders`, `trade`, `position`, `margin_call`, `cash_transaction`,
`price_history`, `audit_log`. Full column detail in
[docs/02-database-design.md](docs/02-database-design.md).

## The transaction lab

The `/lab` page runs seven scenarios against the live database and shows
every statement, session by session:

| Demo | Scenario | Outcome |
|------|----------|---------|
| A1 | Order + trade committed as one unit | committed |
| A2 | Trade insert fails on duplicate key → whole unit undone | rolled back |
| A3 | Ledger pushed negative → CHECK constraint rejects it | rolled back |
| B1 | Two connections, read-modify-write, no locks | **lost update** (money vanishes) |
| B2 | Same workload with `SELECT ... FOR UPDATE` — session 2's lock wait is measured in ms | prevented |
| B3 | Uncommitted read at `READ UNCOMMITTED`, with a `READ COMMITTED` contrast read | **dirty read** |
| C1 | Three-leg basket, leg 3 hits a CHECK → `ROLLBACK TO SAVEPOINT` | legs 1–2 committed |

B1–B3 use two independent MySQL connections (B2 puts the second one on its
own thread so it can genuinely block). Demos that commit rows snapshot the
affected position/ledger rows first and restore them afterwards, so the lab
is endlessly re-runnable. Every run is written to `audit_log`.

The same scenarios exist as plain SQL scripts in `database/demos/` for
running by hand in two `mysql` terminals.

## Running it

Requires Python 3.10+ and MySQL 8.0+.

```console
git clone <this repo>
cd margindesk
python -m venv .venv
.venv\Scripts\activate          # Windows   (source .venv/bin/activate on unix)
pip install -r requirements.txt

copy .env.example .env          # then put your MySQL password in .env

python scripts/init_db.py       # schema + triggers + procedures + views + seed
python run.py                   # http://127.0.0.1:5000
```

`scripts/init_db.py --drop` rebuilds from nothing; `--no-seed` skips the
sample book. The SQL files also run unchanged in Workbench or the CLI, in
numeric order.

## Project layout

```
database/            the actual DBMS project
  01_schema.sql        tables, keys, named CHECK constraints, indexes
  02_triggers.sql      validation + settlement + price journal
  03_procedures.sql    transactional operations (the app's write API)
  04_views.sql         reporting layer
  05_seed.sql          book built by replaying trades through the triggers
  analytics.sql        query library (mirrors the Analytics page)
  demos/               ACID / concurrency scripts for two CLI sessions
app/
  routes/              one blueprint per page
  services/            SQL lives here, not in the routes
  templates/ static/   server-rendered UI, one stylesheet, no frameworks
scripts/init_db.py     bootstrap runner (handles DELIMITER blocks)
docs/                  requirements, design, implementation notes, lab guide
```

## Pages

- **Dashboard** — firm-wide funds, largest positions, recent orders, sector
  exposure, an order ticket, and a *tick* button that moves the simulated
  market and marks every position to market.
- **Order blotter** — every order with fill state, filterable.
- **Portfolio** — positions grouped per client, marked to the latest tick.
- **Clients** — onboarding (one procedure opens user + trading + demat +
  ledger atomically) and deposits/withdrawals.
- **Risk desk** — maintenance-margin sweep, open calls with resolve/liquidate
  actions, leverage and concentration tables.
- **Analytics** — a library of 14 read-only queries (joins, anti-joins,
  scalar subqueries, window functions, conditional aggregation) run live.
- **Transaction lab** — see above.

## Notes and simplifications

- One price per stock, moved by a random-walk procedure — there is no real
  market feed, and no order matching engine: orders fill at their limit price.
- Margin is blocked at cost (1× leverage) and released at sale value, so
  realised P&L flows back into free margin.
- Liquidating a margin call suspends the account rather than force-selling
  the book.
- Single-user back-office: authentication is out of scope.

Docs: [requirements](docs/01-requirements.md) ·
[database design](docs/02-database-design.md) ·
[implementation notes](docs/03-implementation-notes.md) ·
[transaction lab guide](docs/04-transaction-lab.md)
