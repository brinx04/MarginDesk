# Notes for talking about this project

Everything here can be shown in the code. Measured numbers are in [RESULTS.md](RESULTS.md).

## In one minute

MarginDesk is the back office of a margin broker: clients put up part of the price
of a share and borrow the rest from the firm. The hard part is that cash, blocked
margin and positions must agree at all times, while orders, price changes and
margin scans happen at once. The rules live in MySQL (constraints, triggers,
procedures), so no caller can break them. A separate Python program replays every
trade and compares each account to the cent.

## Design

- **An order** goes through `sp_place_order`: lock the account's ledger row, read the
  live price, insert the order (`trg_order_validate` checks margin or holdings),
  insert the trade (`trg_trade_settle` moves position, margin and cash), commit.
- **Money** is `DECIMAL`, never float. A position keeps its exact cost, not a rounded average.
- **The journal** (`cash_transaction`) is append-only and stores the balance after each row.
- **The app** connects as a user that can read views and call procedures, and cannot
  touch the tables that hold money.

## The hardest problems

**1. Margin that never came back.** A sale released margin at its *sale* value. Buy at
100, sell at 50, and half the margin stayed blocked for ever; sell at 200 and the
profit vanished. It left up to 102 of 110 accounts wrong in the load test, and it was not a
race: one client was enough. The fix was a model, not a patch: a sale releases the *cost*,
and proceeds minus cost goes to cash and to the journal. The test failed first.

**2. Deadlocks.** These lost orders, not money: MySQL rolled each one back. The margin scan
locked positions and then ledgers. Orders lock a ledger and then a position. Each could
hold what the other needed. The fix is one lock order everywhere and a scan that commits one account at a time. Retries only cover what
is left, and only errors where MySQL has rolled back.

**3. A check that passed on old data.** Two sessions could each buy 60,000 on a 100,000
account by inserting directly, because the trigger read the ledger without a lock.
Now the triggers lock too, so the procedures are not the only safe path.

**4. A bug that 250,000 operations missed.** The randomised test failed once in CI with a NULL
stock. A client with an open margin call had sold everything at a loss before the desk
liquidated, so there was nothing to sell. The big load test had passed because its prices
never pushed anyone into debt. Now there are direct tests for the case, and the load test
includes crashes. A test only covers the states it reaches.

**5. Measurements that lied.** The first load tests varied 20-fold between identical runs.
The client was on Windows and every call crossed into Docker's virtual machine. Those
numbers were thrown away and the client moved next to the database.

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Rules in the database | No caller can skip them | Harder to debug and to scale out than app code |
| Lock the ledger row first | Simple, provably no overspending | Orders on one account run one at a time |
| `READ COMMITTED` in procedures | No gap locks between accounts | Money decisions must lock what they read |
| Negative cash allowed | Losses are visible as debt | "Cash >= 0" is no longer a constraint |
| Retry only on 1213 and 1205 | Never trades twice | A lost connection is reported, not retried |
| No session reset after a good call | Fewer round trips per order | Code must not leave session state behind |

## Known limits

- One price per stock from a random walk. No market feed, matching engine or partial fills
  from the app (the trigger supports them).
- No interest, fees, taxes, short selling or settlement delay.
- Prices move the instant a tick commits; margin scans and liquidations are started by a person.
- One MySQL server and one app process. Rate limits live in memory.
- The load tests ran on one laptop with MySQL on a RAM disk. They compare versions of
  this code; they are not a capacity claim.

## Likely questions

**Why triggers? Many teams avoid them.** The validation and the settlement must hold for
every insert, including a manual fix at 2 a.m. The cost is hidden behaviour, so there are
only two with business logic, each tested directly. With several services writing, I would
move to one settlement service and keep the constraints.

**Why `FOR UPDATE` and not optimistic locking?** Two orders on one account always compete
for the same cash. A version column would turn that conflict into retries. Locks on
different accounts do not touch each other.

**Why is a lost connection not retried?** The commit may have happened before the reply was
lost. The ticket sends a request id (`orders.client_key`, unique per account), so sending the
same form again returns the first order.

**`READ COMMITTED` allows non-repeatable reads. Is that safe?** Whatever moves money
reads the account under a lock taken at the start, so it cannot change before the commit. The default
level would add gap locks and more deadlocks.

**How do you know the accounting is right?** `scripts/check_accounts.py` rebuilds cash,
margin, cost and realised profit from the raw trades in Python and shares no code with the
SQL. It runs after the test suite and after every load test. It finds the errors in the
original version, which shows that it can fail.

**What happens if a client loses more than they have?** Liquidation sells everything, cash
goes negative and the account is suspended. A deposit that repays the debt reactivates it.
The price-shock test on the risk desk shows what the firm could lose first.

**Why liquidate to the initial and not the maintenance level?** Stopping at maintenance
leaves the client one tick from the next call.

**What made the slow pages slow?** The blotter added up every trade before showing 200 rows,
and nothing was indexed by time. A fill count on the order and an index on `placed_at` fixed
it. "Latest trades" needed a fixed join order: the optimizer started from the accounts.

**What did not help?** An index on `(status, placed_at)` and a covering index on `trade`. Both
cost writes and gained little, so neither is in the schema.

**How would you scale it?** Read replicas for reports first. Then partition by account:
an order touches one account plus a shared price, so accounts can live on different servers.

**What would you add next?** Double-entry books with the firm's own accounts, and interest on
the loan as journal entries.
