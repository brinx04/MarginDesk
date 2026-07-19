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
        decimal cash_bal "CHECK >= 0"
        decimal margin_used "CHECK >= 0"
        decimal avail_margin "CHECK >= 0"
    }
    STOCK {
        int stock_id PK
        varchar symbol UK
        varchar company_name
        varchar sector
        decimal current_price "CHECK > 0"
        decimal prev_close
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
        decimal avg_price
        decimal unrealized_pnl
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
        enum txn_type "DEPOSIT / WITHDRAWAL"
        decimal amount "CHECK > 0"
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
   *named* CHECK constraints (`chk_ledger_avail`, `chk_orders_price`, …).
   These make invalid financial states unrepresentable regardless of what
   the application does. Demo A3 relies on this layer alone.
2. **Triggers** (row-level business rules): `trg_order_validate` refuses
   orders that break margin/holdings rules using `SIGNAL SQLSTATE '45000'`;
   `trg_trade_settle` keeps `position` and `ledger_account` derived state in
   step with every fill, inside the same transaction as the fill itself.
3. **Stored procedures** (unit-of-work boundaries): every multi-statement
   operation runs between `START TRANSACTION` and `COMMIT` with an
   `EXIT HANDLER` that rolls back and `RESIGNAL`s. Concurrent access to a
   ledger is serialised with `SELECT ... FOR UPDATE`.

## Ledger semantics

`avail_margin = cash_bal − margin_used` is the working invariant.

- A BUY fill blocks `qty × price` (margin at cost, 1× leverage).
- A SELL fill releases `qty × sale price`. Because release is at sale value
  while the position's cost basis drops at average cost, **realised P&L flows
  into free margin** — after a profitable sell, `margin_used` is deliberately
  lower than the cost basis of what remains. This mirrors how a cash ledger
  actually behaves and is asserted by the seed's consistency checks.

## Maintenance margin rule

`sp_scan_margin_calls` raises an OPEN call (deadline T+3) for any account
whose free margin is below **25% of the market value of its open long
positions**, skipping accounts that already have an open call. The shortfall
is the call amount. `sp_resolve_margin_call` refuses to resolve a call while
the account is still below requirement; liquidation marks the call
LIQUIDATED and suspends the trading account.

## Indexing

Beyond primary keys: every foreign key column used in joins
(`orders.account_id`, `orders.stock_id`, `trade.order_id`,
`position.stock_id`, `margin_call.account_id`), the blotter filter column
(`orders.status`, `margin_call.status`), the price journal's composite
`(stock_id, captured_at)`, and `audit_log(category, created_at)` for the
lab's trail view. Unique keys on `email`, `phone`, `pan_no`, `symbol` and
`(account_id, stock_id)` double as constraints and fast lookups.
