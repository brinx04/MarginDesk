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

## Baseline: the original code

Commit `9e13d4e`, whose application and SQL behave exactly as the original
`fec6090`. 2026-12-24, Intel i7-13650HX laptop on battery, Docker VM with 7.6 GiB.
Median of 3 runs of 8 seconds.

| Load | Clients | Orders/s | p50 ms | p95 ms | Failed orders | Accounts wrong afterwards |
|---|---|---|---|---|---|---|
| Orders only | 1 | 460 | 1.7 | 3.4 | 0% | 2 of 110 |
| Orders only | 10 | 2,457 | 3.7 | 6.8 | 0% | 2 of 110 |
| Orders only | 50 | 3,140 | 13.2 | 35.8 | 0% | 2 of 110 |
| With price ticks and margin scans | 1 | 378 | 2.1 | 3.9 | 0% | 102 of 110 |
| With price ticks and margin scans | 10 | 2,552 | 3.4 | 4.7 | 1.5% | 102 of 110 |
| With price ticks and margin scans | 50 | 2,598 | 13.1 | 43.8 | 4.1% | 102 of 110 |

The two accounts that are wrong even without price changes come from the seed data.
All failures were deadlocks.

With 1,000,000 orders and 1,000,000 trades, median of 5 after a first call:

| Page or report | ms |
|---|---|
| Dashboard | 2,441 |
| Order blotter page | 2,481 |
| Trade journal | 3,414 |
| Orders without a fill | 2,416 |
| VWAP per account | 2,292 |
| Turnover per account | 2,205 |

The blotter view added up every trade before showing 200 rows. The plans are in
`load/results/baseline-reports.json`.
