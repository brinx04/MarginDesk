# 2. The transaction lab works on its own tables

**Date:** 2026-12-24

**Problem:** the demos wrote to a real client's ledger and put a snapshot back
afterwards. A deposit made during a demo disappeared from the ledger but stayed
in the cash journal. Results lived in one Python global, so every visitor saw
everyone's.

**Options:** run each demo in a transaction that is always rolled back; restore
by applying the opposite change; give the lab its own rows or tables.

**Decision:** separate `lab_*` tables, with one private ledger row per run.
Rolling back cannot show a lost update between two committed sessions, and
reversing changes still leaves a real account wrong while the demo runs.

**Trade-off:** the demos no longer go through `trg_trade_settle`; A1 uses a
small trigger of its own. What they show (locks, isolation, atomicity) belongs
to InnoDB and is the same on any table. In return the application's database
user needs write access to the lab tables only, never to a client's ledger.
