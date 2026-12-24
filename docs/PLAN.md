# MarginDesk: audit results and plan

Audited commit `fec6090` on 2026-12-24, on MySQL 8.0.46 and 8.4.13. A new
session should read this file first: the tables say what was found, what is done
and what comes next.

## Order of work

One pull request each. A finding is done when its `bug(...)` mark is gone from
the tests.

| # | Topic | Status |
|---|-------|--------|
| 1 | Tests, CI, load scripts | done; baseline in [RESULTS.md](RESULTS.md) |
| 2 | Lab isolation (moved ahead of accounting: the lab writes the columns that accounting locks down) | done |
| 3 | Accounting: exact cost, realised P&L, fill checks, append-only journal | done |
| 4 | Leverage and liquidation; scan rewritten account by account, which removes the deadlock | done |
| 5 | Concurrency: safe retries, duplicate-order protection, connection pool | done |
| 6 | Security: login, roles, CSRF, redirects, headers, rate limits, limited database user | done |
| 7 | Docker | done |
| 8 | Load tests and tuning, 250,000-operation run | done; see [RESULTS.md](RESULTS.md) |
| 9 | Demo with scheduled reset | live at <https://margindesk.onrender.com>; the uptime monitor does not keep it awake yet. See [05-deploy.md](05-deploy.md) |
| 10 | README, `docs/INTERVIEW.md` | done |

## Decisions

- Leverage: 50% initial and 25% maintenance by default, stored per stock.
- A loss larger than free cash makes cash negative: a debt the client owes that
  blocks buying and withdrawing until it is repaid.
- Hosting: Render's free plan, sample data only, reset every hour ([decision 8](decisions/0008-demo-hosting.md)).

## Findings from the first review

| | Finding | Verdict and evidence | Fixed in |
|---|---|---|---|
| A1 | A loss blocks margin forever | Confirmed. Buy 100 at 100, sell at 50: cash 10,000, margin used 5,000, no positions. | 3 |
| A2 | Profit disappears | Confirmed. Sell at 200 instead: cash is still 10,000 and nothing records the profit. | 3 |
| A3 | Docs say realised P&L flows back | Confirmed. The design doc also cites seed consistency checks that do not exist; seeded accounts 101 and 104 are off by 307.50 and 216.00. | 3 |
| A4 | "Margin" is 1x | Confirmed. An account that borrowed nothing gets a margin call. | 4 |
| A5 | Liquidation sells nothing | Confirmed. The account is suspended with its shares, cannot sell them, and is called again by the next scan. | 4 |
| B1 | Deadlocks under load | Confirmed, with a narrower cause: only the margin scan. It locks positions then ledgers; orders lock ledgers then positions. | 4 |
| B2 | The lab can overwrite real changes | Confirmed. A deposit made during demo B2 vanished from the ledger but stayed in the journal. | 2 |
| B3 | Lab results are shared by all visitors | Confirmed. | 2 |
| B4 | Savepoint demo uses one session, not two | Confirmed. Only B1 to B3 use two sessions. | docs: 2 |
| C1 | No login, no CSRF, open redirect | Confirmed. | 6 |
| C2 | Runs as root with debug on | Confirmed in `.env.example`. | 6 |
| C3 | No tests, CI or Docker | Confirmed. | 1, 7 |
| C4 | README says fills are at the limit price | Confirmed. Orders fill at the live price. | 3 |

## Findings from this audit

| Finding | Evidence | Fixed in |
|---|---|---|
| Direct inserts can overspend | Two sessions each bought 60,000 on a 100,000 account; the settlement trigger reads the ledger without a lock. | 3 |
| Fills are not checked against orders | An order for 1 share took two fills of 500, and a cancelled order can fill. | 3 |
| A client with no cash breaks `/risk` for everyone | 500 error: utilisation is NULL. | 3 |
| The connection pool fails instead of waiting | 46 of 60 dashboard requests failed with 20 parallel clients. | 5 |
| Average cost is rounded | Margin drifts from cost: 251.02 against 251.00. | 3 |
| `init_db.py` ignored `DB_NAME` and wiped data without `--drop` | The SQL files name the database themselves. | 1 |
| Audit gaps | Rejected orders leave no record, `audit_log` rows can be edited, pending orders cannot be cancelled. | 3 |
| Suspended accounts can withdraw | | 3 |
| Slow at 1 million orders | The blotter view totals every trade before showing 200 rows; `placed_at` has no index. | 8 |
| Unpinned, vulnerable dependency range | `requirements.txt` allowed connector versions before 9.1.0 (PYSEC-2026-1685). | 1 |
| Liquidation fails when the client has already sold everything; a debt is called again by every scan | Found by the randomised test in CI, in the new liquidation code. | 5 |
| Smaller | Money parsed as `float`; database errors shown to users; seed phone numbers could be real. | 6 |

## Improvements chosen

1. Append-only money journal and a reconciliation page.
2. Price-shock test on the risk desk.
3. Duplicate-order protection and a price limit.
4. Margin statement per account.
5. Small health page.

Removed: the stored `position.unrealized_pnl`, and lab writes to a client's account.

## Sources

- Margin rules: [Reg T 220.12](https://www.law.cornell.edu/cfr/text/12/220.12),
  [FINRA 4210](https://www.finra.org/rules-guidance/rulebooks/finra-rules/4210),
  [FINRA on margin calls](https://www.finra.org/investors/insights/margin-calls),
  [SEBI consultation paper quoting the MTF rules](https://www.sebi.gov.in/sebi_data/commondocs/jun-2026/Consultation%20Paper_p.pdf)
- MySQL: [locks set by InnoDB](https://dev.mysql.com/doc/refman/8.4/en/innodb-locks-set.html),
  [8.0 release notes and end of life](https://dev.mysql.com/doc/relnotes/mysql/8.0/en/)
- [Connector advisory PYSEC-2026-1685](https://osv.dev/vulnerability/PYSEC-2026-1685)
