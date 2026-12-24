# Business requirements

## Problem

Margin trading lets an investor trade beyond their own capital by borrowing
from the broker against collateral. Leverage cuts both ways: a small price
move produces a large gain or loss, so the broker must track fund balances,
blocked margin, open positions and liquidation conditions *exactly* — under
many concurrent users. Any inconsistency in these numbers is a financial and
regulatory problem, which makes this a database design problem first and an
application problem second.

## Objective

Design and implement the database for a margin trading brokerage that:

- guarantees financial correctness through constraints, triggers and
  transactions rather than application discipline;
- supports controlled use of leverage with pre-trade checks;
- keeps a complete audit trail of every critical action;
- answers the analytical questions a broker actually asks.

## Functional requirements

1. Register and maintain trader profiles (KYC fields: PAN, phone, email).
2. Open trading, demat and ledger accounts per client — atomically.
3. Deposit and withdraw funds with a journaled cash ledger; withdrawals
   only from unblocked margin.
4. Track available cash, blocked margin and free margin per account.
5. Accept, execute and cancel buy/sell orders.
6. Validate *before* accepting any order: account active, sufficient margin
   for buys, sufficient holdings for sells.
7. On execution, update positions (weighted average cost) and the ledger
   automatically and atomically.
8. Compute unrealised P&L against current market prices.
9. Enforce a maintenance margin rule and raise margin calls on breach;
   resolve or liquidate them.
10. Record every operation in an append-only audit log.

## Non-functional requirements

- **Integrity** — invalid financial states must be unrepresentable
  (CHECK constraints, foreign keys, unique keys).
- **Atomicity & durability** — every multi-statement operation commits or
  rolls back as a unit.
- **Concurrency safety** — correct behaviour under simultaneous sessions;
  demonstrated, not assumed (see the transaction lab).
- **Performance** — indexes on every frequent access path.
- **Auditability** — critical actions traceable in `audit_log`.

## Users

- **Trader** — places margin-based orders, monitors portfolio, P&L and
  margin position.
- **Broker / admin** — onboards clients, moves funds, monitors firm-wide
  risk, runs margin sweeps, resolves or liquidates margin calls.

## Scope boundaries

The project is the backend database and a thin back-office UI over it.
Staff sign in as viewer or operator. Market connectivity, an order matching engine,
sign-in for clients and multi-firm support are explicitly out of scope; prices move via a simulated feed.
