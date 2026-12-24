# 7. Tuning: fix the query plan first, store totals only where needed

**Date:** 2026-12-24

**Problem:** with a million orders and trades, the dashboard, the blotter and four
reports took about 2 to 3 seconds. `EXPLAIN ANALYZE` showed why.

| Slow | Cause | Fix |
|---|---|---|
| Blotter, dashboard | Added up all trades, then sorted all orders | `orders.filled_qty`, kept by the settlement trigger; index on `placed_at`; `STRAIGHT_JOIN` starting at `orders` |
| Latest trades | The optimizer began at the accounts and joined every trade to show 40 | `STRAIGHT_JOIN` starting at `trade` |
| VWAP, turnover | Looked up the client and stock for each of a million trades | Add up per account first, then join names |
| Orders without a fill | Read every order | Name the statuses that can be unfilled, so the status index applies |
| Every call | The pool reset the session each time: three round trips | Reset only after an error |

The index alone was not enough. On a freshly loaded database MySQL started from the
accounts, ignored it, and still took 2 seconds, while the same query took a few
milliseconds once every table had been analysed. The fixed join order removes that luck.

**Tried and left out**

- Index on `orders (status, placed_at)`: no clear gain over `placed_at` alone, and one
  more index to change on every order.
- Covering index on `trade (order_id, qty, price)`: about 10% on two reports, paid for
  by every trade.
- Running totals per account for VWAP and turnover: would make them instant, but adds
  two more figures that must always reconcile, for reports that are read rarely.

**Trade-offs:** `STRAIGHT_JOIN` takes the choice away from the optimizer, so a report on one
account should not use `v_trade_journal` or `v_order_blotter` as they are. VWAP and turnover still read every trade.
