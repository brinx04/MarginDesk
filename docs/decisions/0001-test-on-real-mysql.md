# 1. Test on real MySQL 8.4, with known bugs as strict expected failures

**Date:** 2026-12-24

**Options:** mock the database; use SQLite; use a real MySQL container.

**Decision:** a real `mysql:8.4` container (`compose.dev.yml`), the same one
locally and in CI. The rules live in triggers, procedures and row locks, so a
mock or SQLite would test nothing that matters. MySQL 8.0 reached end of life
in April 2026, so 8.4 LTS is the version supported.

Each confirmed bug starts as a test marked `bug(...)`, a strict `xfail`. CI
stays green while the bug exists and goes red if a fix lands without removing
the mark, so every fix has a test that was seen failing first. The mark accepts
only failed checks and database errors, so a broken fixture cannot hide in it.

**Trade-off:** the suite needs Docker and takes about 20 seconds. Tests share
one database and isolate themselves by opening their own accounts and stocks,
which is much faster than rebuilding the schema for every test.
