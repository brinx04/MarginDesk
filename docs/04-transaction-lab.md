# Transaction lab guide

The lab (`/lab` in the app, `database/demos/` for the CLI) demonstrates the
transactional behaviour the rest of the system depends on, on a real MySQL
server. The SQL shown on the page is the SQL that was executed.

## Isolation from real accounts

Each run inserts its own row in `lab_ledger`, works on it through `lab_order`
and `lab_trade`, and deletes it at the end. Nothing else reads those tables, so
a demo can corrupt its ledger on purpose, and visitors can run demos at the same
time. Results are stored in `lab_run`; a visitor's cookie holds the ids of their
own runs. See [decision 2](decisions/0002-lab-has-its-own-tables.md).

## The demos

| Demo | Sessions | What happens |
|------|----------|--------------|
| A1 | 1 | Order, fill and the trigger's margin change commit together. |
| A2 | 1 | The fill hits a duplicate key (1062); `ROLLBACK` removes the order too. |
| A3 | 1 | An update that would make free margin negative is refused by `chk_lab_avail` (3819). |
| B1 | 2 | Both sessions read 5,00,000, then write absolute values. The first deduction of 1,800 is lost. |
| B2 | 2 | The same work with `SELECT ... FOR UPDATE`. Session 2 waits about 1.2 s for the lock, then reads the fresh value. |
| B3 | 2 | Session 2 sees an uncommitted deduction at `READ UNCOMMITTED`, but not at `READ COMMITTED`. |
| C1 | 1 | Leg 3 of a basket fails (3819); `ROLLBACK TO SAVEPOINT` keeps legs 1 and 2. |

In the web lab, session 2 of B2 runs on its own thread, so it really blocks on
session 1's row lock. In the CLI versions you are the scheduler: two terminals,
numbered steps.

A good order for a demo is A1, A2, A3, then B1 straight before B2, then B3 and C1.
