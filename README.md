# MarginDesk

**[Try the live demo](https://margindesk.onrender.com)**: no password, sample data that resets
every hour. The first page can take about a minute if the demo was asleep or has just restarted.

[![The MarginDesk dashboard: firm-wide funds, an order ticket and the largest positions](docs/images/dashboard.png)](https://margindesk.onrender.com)

[![CI](https://github.com/brinx04/MarginDesk/actions/workflows/ci.yml/badge.svg)](https://github.com/brinx04/MarginDesk/actions/workflows/ci.yml)

The back office of a simulated margin broker, built around MySQL 8.4. Clients put up
part of the price of a share and borrow the rest; the firm must know at any moment
what each client owns, owes and may still spend, while orders, price changes and
margin scans happen at once.

The rules live in the database, so no caller can skip them. The Flask app on top only
reads views and calls procedures, and its database user can do nothing else.

**Measured** against the original version, on one laptop with MySQL on a RAM disk
([method, ranges and what did not help](docs/RESULTS.md)):

| | Before | After |
|---|---|---|
| Accounts wrong after 50 clients trade during price changes and margin scans (a settlement bug, not a race) | 102 of 110 | 0 of 110 |
| Orders lost to deadlocks in that test | 4.5% | 0% |
| Orders per second in that test | 2,258 | 4,011 |
| Dashboard with a million orders and trades | 2,022 ms | 6.9 ms |

After 250,000 random operations from 50 clients, with 541 liquidations among them, all 110
accounts passed all 9 accounting checks.

## What the database enforces

The interesting logic lives in `database/`, not in Python:

- **`trg_order_validate`** (before insert on `orders`): an order cannot enter the book
  unless the account is active, a BUY's initial margin fits inside free margin, and a
  SELL is covered by holdings. Bypassing the app changes nothing.
- **`trg_trade_settle`** (after insert on `trade`): a fill updates the position at exact
  cost, blocks or releases margin, and posts realised profit or loss to cash and to
  the journal, in the same transaction as the trade.
- **Append-only records**: triggers refuse to change or delete rows of `trade`,
  `cash_transaction` and `audit_log`.
- **Constraints**: named CHECKs keep quantities and prices positive, and free margin
  is a generated column, so it cannot disagree with cash and margin used.
- **Procedures** wrap each operation in one transaction that locks the account first
  and rolls back on any error.
- **Margin calls**: an account is called when its equity falls below 25% of its
  holdings. Liquidation sells only what is needed to get back to the initial 50%.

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

The diagram shows the twelve business tables except `audit_log`. Four `lab_*` tables
hold the transaction lab's private rows and `app_user` holds the sign-ins. Every column
is described in [the database design](docs/02-database-design.md).

## The transaction lab

The `/lab` page runs seven scenarios on a real MySQL server and shows every
statement as it was executed, session by session: commit, rollback, a CHECK
constraint, a lost update, the `SELECT ... FOR UPDATE` fix with the measured lock
wait, a dirty read, and savepoints. The lost-update, locking and dirty-read demos
use two independent connections. Every run works on its own private rows, never
on a client's account. See the [lab guide](docs/04-transaction-lab.md).

## Running it

### With Docker

Needs Docker with Compose, and Python 3 for one script that writes random passwords
to `.env`. On Windows use `python` instead of `python3`.

```console
git clone https://github.com/brinx04/MarginDesk.git
cd MarginDesk
python3 scripts/make_env.py
docker compose up -d --build --wait
docker compose run --rm setup python scripts/add_user.py alice --role OPERATOR
```

The last command asks for a password. Then sign in at <http://127.0.0.1:8000>. To see
the public demo instead, set `DEMO_LOGIN=1` in `.env` and run `docker compose --profile demo up -d`:
no password, no adding clients, and the data resets every hour.

### With your own MySQL

Needs Python 3.10+ and MySQL 8.4 or 8.0 (the tests pass on 8.4.13 and 8.0.46).

```console
git clone https://github.com/brinx04/MarginDesk.git
cd MarginDesk
python -m venv .venv
.venv\Scripts\activate                       # Windows; elsewhere: source .venv/bin/activate
pip install -r requirements.txt
python scripts/make_env.py                   # then set DB_ADMIN_USER and DB_ADMIN_PASSWORD in .env
python scripts/init_db.py                    # tables, triggers, procedures, views, sample data
python scripts/add_user.py alice --role OPERATOR
python run.py                                # http://127.0.0.1:5000
```

`init_db.py --drop` deletes the database and rebuilds it. Without it the script refuses to
touch a database that has tables.

## Tests

```console
docker compose -f compose.dev.yml up -d --wait
pip install -r requirements-dev.txt
pytest
```

They run on a real MySQL server, as the app's limited user. They cover every trigger
and procedure, real sessions racing on real locks, a real deadlock that the app retries,
and every route's access rules. The run ends by replaying all trades and comparing each account.

## Project layout

```
database/            the actual DBMS project
  01_schema.sql        tables, keys, named CHECK constraints, indexes
  02_triggers.sql      validation + settlement + price journal
  03_procedures.sql    transactional operations (the app's write API)
  04_views.sql         reporting layer
  05_seed.sql          book built by replaying trades through the triggers
  analytics.sql        the Analytics page's queries (a test keeps them equal)
  demos/               ACID / concurrency scripts for two CLI sessions
app/
  routes/              one blueprint per page
  services/            SQL lives here, not in the routes
  templates/ static/   server-rendered UI, one stylesheet, no frameworks
scripts/               database setup, users, account checker, smoke test
load/                  load tests and their raw results
tests/                 run against a real MySQL
docs/                  design, decisions, results, deployment
```

## Pages

- **Dashboard** — firm-wide funds, largest positions, recent orders, sector
  exposure, an order ticket, and a *tick* button that moves the simulated
  market.
- **Order blotter** — every order with fill state, filterable.
- **Portfolio** — positions grouped per client, marked to the latest tick.
- **Clients** — onboarding (one procedure opens user + trading + demat +
  ledger atomically) and deposits/withdrawals.
- **Risk desk** — maintenance-margin sweep, open calls with resolve/liquidate
  actions, leverage per account, sector concentration, and a price-shock test: who
  would be called, and what the firm could lose, if every price fell by x%.
- **Reconciliation** — every balance beside the same figure rebuilt from the journal.
- **Margin statement** — one account, with each figure explained.
- **Analytics** — a library of 14 read-only queries (joins, anti-joins,
  scalar subqueries, window functions, conditional aggregation) run live.
- **Transaction lab** — see above.

## Notes and simplifications

- One price per stock, moved by a random-walk procedure — there is no real
  market feed, and no order matching engine: orders fill in full at the live price.
- House margin rates are 50% initial and 25% maintenance, stored per stock. There is
  no interest on the loan, short selling or fees
  ([margin model](docs/decisions/0004-margin-model.md)).
- Two roles, viewer and operator. Clients do not sign in; this is the broker's side.
- One MySQL server and one app process.

Docs: [requirements](docs/01-requirements.md) ·
[database design](docs/02-database-design.md) ·
[implementation notes](docs/03-implementation-notes.md) ·
[transaction lab](docs/04-transaction-lab.md) ·
[running a public demo](docs/05-deploy.md) ·
[measured results](docs/RESULTS.md) ·
decisions: [testing](docs/decisions/0001-test-on-real-mysql.md),
[lab](docs/decisions/0002-lab-has-its-own-tables.md),
[accounting](docs/decisions/0003-accounting-model.md),
[margin](docs/decisions/0004-margin-model.md),
[concurrency](docs/decisions/0005-concurrency.md),
[security](docs/decisions/0006-security.md),
[tuning](docs/decisions/0007-tuning.md),
[demo hosting](docs/decisions/0008-demo-hosting.md)

Released under the [MIT License](LICENSE).
