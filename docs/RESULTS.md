# Measured results

Every number here comes from a script in `load/` and a result file in
`load/results/`, which records the date, commit, machine and every single run.

## How to repeat it

```console
docker compose -f compose.dev.yml --profile load up -d --wait db-load
docker build -t margindesk-load -f load/Dockerfile .
docker run --rm --network margindesk-dev_default -v "$PWD:/repo" \
  -e TEST_DB_HOST=db-load -e LOAD_DB_PORT=3306 -e LOAD_COMMIT=$(git rev-parse --short HEAD) \
  margindesk-load load/orders.py --label mine
```

`load/reports.py` takes the same options. What the setup means:

- MySQL 8.4 with default settings, except that its data is on a **RAM disk**. The
  figures show locking and query cost, not disk speed; real disks are slower.
- The client runs in a container beside MySQL, as the app does in production. The
  first attempts ran it on Windows and varied by a factor of 20 between identical
  runs, because of the hop into Docker's virtual machine. They were discarded.
- Each client places its next order as soon as the last one returns. An order the
  rules refuse (no shares to sell) counts as a correct answer, not an error.
- After every run, `scripts/check_accounts.py` replays all trades in Python and
  compares every account.

## Old and new code under the same load

2026-12-24, Intel i7-13650HX laptop on mains power, Performance power plan, Docker VM with
7.6 GiB. Old: `253abef`, whose application and SQL behave as the original `fec6090`.
New: `411edf4`. Five rounds of 6 seconds each; every round ran both versions on a new
database container and swapped which went first. Files: `ab-old-*.json`, `ab-new-*.json`.

Median of the five runs, with the lowest and highest in brackets:

| Load | Clients | Orders/s old | Orders/s new | p50 ms old / new | p95 ms old / new |
|---|---|---|---|---|---|
| Orders only | 1 | 378 (310-544) | 535 (231-606) | 2.1 / 1.5 | 4.1 / 2.7 |
| Orders only | 10 | 2,767 (2,759-3,203) | 3,782 (3,722-4,055) | 3.3 / 2.4 | 4.8 / 3.6 |
| Orders only | 50 | 2,916 (1,717-4,062) | 4,309 (3,473-4,893) | 14.1 / 10.3 | 39.4 / 22.4 |
| With price ticks and margin scans | 1 | 278 (233-523) | 482 (349-565) | 2.9 / 1.7 | 5.1 / 2.9 |
| With price ticks and margin scans | 10 | 2,514 (1,838-2,791) | 3,578 (3,336-3,709) | 3.3 / 2.5 | 6.4 / 4.2 |
| With price ticks and margin scans | 50 | 2,258 (2,100-2,951) | 4,011 (3,926-4,645) | 14.3 / 10.6 | 49.8 / 24.3 |

The spread is wide, above all with 1 client and for the old code with 50. The laptop was
short of memory and had other programs open. Where the ranges overlap (orders only with
1 or 50 clients, mixed with 1), read the gain as a direction, not a precise factor.

Correctness did not vary at all:

| Load | Clients | Failed orders old | Failed orders new | Accounts wrong old | Accounts wrong new |
|---|---|---|---|---|---|
| Orders only | 1, 10, 50 | 0% | 0% | 2 of 110 | 0 of 110 |
| With price ticks and margin scans | 1 | 0% | 0% | 86 to 102 of 110 | 0 of 110 |
| With price ticks and margin scans | 10 | 1.2% (1.1-1.6) | 0% | 102 of 110 | 0 of 110 |
| With price ticks and margin scans | 50 | 4.5% (4.4-5.5) | 0% | 102 of 110 | 0 of 110 |

- Every failure in the old code was a deadlock. The server counted 854 to 1,040 deadlocks per
  run with 50 clients, and none in any run of the new code.
- **The wrong accounts were not a concurrency problem.** The old settlement released margin at
  the sale value instead of at cost and never posted profit or loss to cash, so any sale at a
  changed price left the account wrong. It happened with 1 client too, while 50 clients trading at
  fixed prices added no wrong account. The lock order fixed the deadlocks; the new settlement
  fixed the accounts.
- The two accounts wrong without price changes come from the old sample data. The new code
  is checked on more points (9) than the old code could be.

## 250,000 mixed operations

`load/orders.py --label soak --operations 250000 --profiles everything --clients 50 --runs 1`,
new code, one run, `soak.json`. Fifty clients pick at random among orders, deposits,
withdrawals, margin scans and closing margin calls, on small borrowed accounts, while
another session moves prices by up to 45% about ten times a second, and sometimes
crashes them by half or more. Commit `63729fe`.

| | |
|---|---|
| Operations | 250,000 in 70.0 s |
| Orders executed | 107,316 |
| Deposits and withdrawals made | 43,357 |
| Correctly refused by a rule | 87,806 |
| Margin calls liquidated / resolved | 541 / 155 (2 of the calls come from the sample data) |
| Liquidations that left the client in debt | 266 |
| Errors and deadlocks | 0 |
| **Accounts failing any of 9 accounting checks** | **0 of 110** |

An earlier run with milder prices also passed, but never put a client in debt. CI's
randomised test then found two bugs in exactly that case: liquidating after the client had
sold everything failed, and an account in debt was called again by every scan. Both are
fixed, and the prices now crash. The comparison above ran before that fix, which changes only
the scan's filter and the liquidation loop.

## A million orders and trades

1,000,000 bulk-loaded orders and trades, median of 5 calls after a first one.

| Page or report | Old ms | New ms |
|---|---|---|
| Dashboard page | 2,022 | 6.9 |
| Order blotter page | 1,998 | 9.5 |
| Latest trades | 2,969 | 1.1 |
| Orders without a fill | 2,212 | 0.6 |
| VWAP per account | 2,040 | 1,285 |
| Turnover per account | 1,872 | 1,123 |
| Dormant accounts | 5.4 | 77.2 |

- The very first blotter query after loading took 2.3 s in the new code too (8.7 s in the old).
- VWAP and turnover still read every trade. That is their floor without stored totals.
- Dormant accounts got slower. Not investigated further, as 77 ms is acceptable for that report.
- Plans from `EXPLAIN ANALYZE` are in the two `reports.json` files. Causes and fixes are in
  [decision 7](decisions/0007-tuning.md).

## What was wrong in the original version

Each of these was reproduced before it was fixed, and has a test now.

- **A loss kept margin blocked for ever.** Buy 100 shares at 100 and sell them at 50: 5,000 stayed
  blocked with no position left. Sell at 200 instead, and the profit was recorded nowhere.
- **Direct inserts could overspend.** Two sessions each bought for 60,000 on an account with 100,000,
  because the settlement trigger read the ledger without a lock.
- **Fills were not checked against orders.** An order for 1 share took two fills of 500.
- **"Margin" lent nothing.** An account that had borrowed nothing got a margin call, and
  liquidation suspended the account without selling a share.
- **The margin scan caused the deadlocks.** It locked positions and then ledgers; orders lock them
  the other way round.
- **The transaction lab wrote to a real client's ledger.** A deposit made during a demo vanished
  from the ledger but stayed in the journal.
- **The connection pool failed instead of waiting:** 46 of 60 dashboard requests with 20 parallel clients.

## What did not help

- An index on `orders (status, placed_at)`: no clear gain over `placed_at` alone.
- A covering index on `trade (order_id, qty, price)`: 1,160 to 1,042 ms at best on the two trade totals.
- The `placed_at` index by itself: MySQL ignored it on a freshly loaded database, and the blotter
  still took 2 s, until the join order was fixed.

## Discarded measurements

- Client on Windows: identical runs differed 20-fold.
- A three-round comparison before this one: the RAM disk filled up, the old report run crashed,
  and the second round was slow for both versions. The new code was slower in some of that
  round's loads. The correctness results were the same as above.
- An earlier baseline of the old code gave 3,140 orders/s with 50 clients (orders only) and 2,598 (mixed).
  It is in the git history and was replaced so that both versions ran under the same conditions.
