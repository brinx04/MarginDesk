# 8. Demo hosting: one container on Render's free plan

**Date:** 2026-12-25

**Problem:** the demo should cost nothing and need no credit card. The first choice, a free
Oracle server, needs a card to sign up.

**Decision:** run MySQL and the app in one container on Render's free plan
(`Dockerfile.demo`). The sample data is built into the image, and the passwords are new at
every start.

**Trade-offs**

- Render stops it after 15 minutes without visitors, and waking takes about a minute. An
  uptime monitor on `/health` keeps it awake, using nearly all of the free hours.
- Two programs in one container is not how to run real data: nothing is kept, and both
  stop together. `compose.yml` remains the proper setup, with MySQL on its own network.
- Ubuntu's MySQL package is 8.0, while `compose.yml` uses 8.4. The tests pass on both.
- 0.1 CPU is slow. The numbers in [RESULTS.md](../RESULTS.md) say nothing about the demo.
