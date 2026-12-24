# 5. Deadlocks: remove the cause first, then retry the rest safely

**Date:** 2026-12-24

**Problem:** with 50 clients trading while margin scans ran, 4 to 6% of orders
failed with a deadlock ([results](../RESULTS.md)). The scan was one
`INSERT ... SELECT` that locked positions and then ledgers. Orders lock a ledger
and then a position, so the two waited for each other.

The deadlocks only made orders fail. The wrong balances in the same test had another
cause, the settlement arithmetic ([decision 3](0003-accounting-model.md)).

**Decision**

1. *One lock order everywhere:* ledger, then order or margin call, then position,
   and stocks only in `stock_id` order.
2. *Hold less:* the scan finds candidates without locking, then locks, re-checks
   and commits one account at a time.
3. *`READ COMMITTED` in the procedures:* no gap locks between neighbouring
   accounts, and each read after the ledger lock sees the latest committed data.
   The ledger lock provides the serialisation that matters.
4. *Retry what is left:* `call_proc` repeats a call up to 5 times after error 1213
   or 1205, with a short random pause. This is safe because MySQL has rolled the
   work back. A lost connection is *not* retried, because the order may have been
   committed before the reply was lost.
5. *A request id per order:* repeating it returns the first order, which makes a
   double click or a manual retry harmless.

**Options not taken:** retries alone hide the cause and waste work under load.
Optimistic locking with a version column suits rare conflicts, but orders on one
account always conflict on its cash. `SERIALIZABLE` would add shared locks to
every read and cause more deadlocks, not fewer.

**Trade-off:** orders on the same account run one after another. That is
intended: they compete for the same money.
