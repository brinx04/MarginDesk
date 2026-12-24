# Database design

## Entity-relationship model

```mermaid
erDiagram
    USER {
        int user_id PK
        varchar name
        varchar email UK
        varchar phone UK
        char pan_no UK
    }
    TRADING_ACCOUNT {
        int account_id PK
        int user_id FK
        enum status "ACTIVE / SUSPENDED / CLOSED"
        enum risk_level "LOW / MEDIUM / HIGH"
    }
    DEMAT_ACCOUNT {
        int demat_id PK
        int user_id FK
        varchar dp_id
        varchar bo_id
    }
    LEDGER_ACCOUNT {
        int ledger_id PK
        int account_id FK "UNIQUE"
        decimal cash_bal "negative = client owes"
        decimal margin_used "CHECK >= 0"
        decimal realized_pnl
        decimal avail_margin "generated"
    }
    STOCK {
        int stock_id PK
        varchar symbol UK
        varchar company_name
        varchar sector
        decimal current_price "CHECK > 0"
        decimal prev_close
        decimal initial_margin_rate
        decimal maintenance_margin_rate
    }
    ORDERS {
        int order_id PK
        int account_id FK
        int stock_id FK
        enum side "BUY / SELL"
        int qty "CHECK > 0"
        decimal price "CHECK > 0"
        enum status "PENDING / EXECUTED / CANCELLED / REJECTED"
        datetime placed_at
        int filled_qty
        decimal margin_rate
        enum source "CLIENT / LIQUIDATION"
    }
    TRADE {
        int trade_id PK
        int order_id FK
        int qty "CHECK > 0"
        decimal price "CHECK > 0"
        datetime executed_at
    }
    POSITION {
        int position_id PK
        int account_id FK "UNIQUE(account,stock)"
        int stock_id FK
        int net_qty
        decimal cost_basis "exact"
        decimal margin_blocked
    }
    MARGIN_CALL {
        int call_id PK
        int account_id FK
        decimal amount "CHECK > 0"
        date deadline
        enum status "OPEN / RESOLVED / LIQUIDATED"
    }
    CASH_TRANSACTION {
        int txn_id PK
        int account_id FK
        enum txn_type "DEPOSIT / WITHDRAWAL / REALISED_PROFIT / REALISED_LOSS"
        decimal amount "CHECK > 0"
        decimal balance_after
        int trade_id FK
    }
    PRICE_HISTORY {
        bigint price_id PK
        int stock_id FK
        decimal price
        datetime captured_at
    }
    AUDIT_LOG {
        int log_id PK
        varchar category
        varchar ref_id
        varchar status
        varchar message
    }

    USER ||--|| TRADING_ACCOUNT : "1:1 total"
    USER ||--|| DEMAT_ACCOUNT : "1:1 total"
    TRADING_ACCOUNT ||--|| LEDGER_ACCOUNT : "1:1 total"
    TRADING_ACCOUNT ||--o{ ORDERS : "1:N"
    TRADING_ACCOUNT ||--o{ POSITION : "1:N partial"
    TRADING_ACCOUNT ||--o{ MARGIN_CALL : "1:N partial"
    TRADING_ACCOUNT ||--o{ CASH_TRANSACTION : "1:N"
    STOCK ||--o{ ORDERS : "1:N"
    STOCK ||--o{ POSITION : "1:N"
    STOCK ||--o{ PRICE_HISTORY : "1:N"
    ORDERS ||--o{ TRADE : "1:N partial"
```

## Cardinality and participation

| Relationship | Cardinality | Participation |
|---|---|---|
| user – trading_account | 1:1 (`UNIQUE(user_id)`) | total on trading_account |
| user – demat_account | 1:1 (`UNIQUE(user_id)`) | total on demat_account |
| trading_account – ledger_account | 1:1 (`UNIQUE(account_id)`) | total on ledger_account |
| trading_account – orders | 1:N | partial (dormant accounts exist) |
| orders – trade | 1:N | partial (pending/cancelled orders have no fill) |
| trading_account – position | 1:N, one per stock (`UNIQUE(account_id, stock_id)`) | partial |
| stock – price_history | 1:N | total once the price moves |

## Integrity strategy — three layers

1. **Declarative constraints** (schema): primary/foreign/unique keys plus
   *named* CHECK constraints (`chk_position_qty`, `chk_orders_filled`, …)
   and the generated `avail_margin`. Demo A3 shows this layer alone.
2. **Triggers** (row-level business rules): `trg_order_validate` refuses
   orders that break margin/holdings rules using `SIGNAL SQLSTATE '45000'`;
   `trg_trade_settle` keeps `position` and `ledger_account` derived state in
   step with every fill, inside the same transaction as the fill itself.
3. **Stored procedures** (unit-of-work boundaries): every multi-statement
   operation runs between `START TRANSACTION` and `COMMIT` with an
   `EXIT HANDLER` that rolls back and `RESIGNAL`s. Concurrent access to a
   ledger is serialised with `SELECT ... FOR UPDATE`.

## Ledger semantics

- A BUY adds its exact cost to the position and blocks its initial margin.
- A SELL removes cost and margin at the average, and posts the profit or loss to cash and to the `cash_transaction` journal.
- `avail_margin` is a generated column: `cash_bal - margin_used`.
- `trade`, `cash_transaction` and `audit_log` are append-only: triggers refuse
  `UPDATE` and `DELETE`.

These hold after every committed transaction and are checked at the end of every
test run by replaying all trades ([decision 3](decisions/0003-accounting-model.md)):

    cash_bal    = deposits - withdrawals + realised P&L
    margin_used = margin blocked by the open positions

Every operation on an account locks its `ledger_account` row first, then the
order, then the position. The triggers take the same locks, so inserting orders
and trades without the procedures is just as safe.

## Margin rules

A BUY blocks the stock's initial margin rate (50% by default) and the firm lends
the rest. `v_account_overview` works out equity, loan and requirements in one
place, and the procedures use that view, so the pages and the rules cannot drift
apart. The model and its limits are in [decision 4](decisions/0004-margin-model.md).

- `sp_scan_margin_calls` finds accounts whose equity is below maintenance without
  locking anything, then locks, re-checks and commits them one at a time. A unique
  key on a generated column allows one open call per account.
- `sp_resolve_margin_call` refuses to resolve while equity is still short, and
  refuses to liquidate once it is not. Liquidation sells the largest position
  first, only until equity covers the initial margin again.

## Indexing

Beyond primary keys: every foreign key column used in joins
(`orders.account_id`, `orders.stock_id`, `trade.order_id`,
`position.stock_id`, `margin_call.account_id`), the blotter filter column
(`orders.status`, `margin_call.status`), `orders.placed_at` for the newest orders,
the price journal's composite
`(stock_id, captured_at)`, and separate indexes on
`audit_log.category` and `audit_log.created_at`. Unique keys on `email`, `phone`, `pan_no`, `symbol` and
`(account_id, stock_id)` double as constraints and fast lookups.
