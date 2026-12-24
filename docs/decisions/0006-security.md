# 6. Security: least privilege in the database, small libraries in the app

**Date:** 2026-12-24

**Problem:** no login, no CSRF protection, a redirect to any address given in the
form, database error text on the page, and a sample configuration that ran as the
MySQL root user with Flask's debugger on.

**Decision**

- **Database user.** The app connects as a user that can read the views, call the
  procedures and write the lab's own tables. It cannot read or write a table that
  holds money, clients or password hashes, so even an SQL injection could only do
  what the procedures allow. The tests run as this user.
- **Two roles.** A viewer reads; an operator also trades and moves funds. One rule,
  before every request, denies everything not listed as public, so a new page is
  private by default. A test walks every route.
- **Sessions** are Flask's signed cookies, `HttpOnly` and `SameSite=Lax`, cleared
  at sign-in. The app refuses to start without a secret key.
- **CSRF** by Flask-WTF and **rate limits** by Flask-Limiter (10 sign-ins a minute).
  Both are easy to get subtly wrong by hand.
- **Redirects** go only to the pages that show the order ticket.
- **Errors:** only our own business rules reach the page; the rest is logged.
- **Headers:** a content security policy without inline scripts, no framing, no
  sniffing, and HSTS when served over HTTPS.

- **Visitor addresses** for rate limits come from the proxy. Behind Cloudflare that is
  `CF-Connecting-IP`, switched on by `CLIENT_IP_HEADER` and ignored otherwise.

**Trade-offs**

- Views and procedures run with their creator's rights. That is what makes the
  limited user possible, and it means their code must be reviewed as privileged.
- Signed cookies cannot be revoked one by one. Changing `SECRET_KEY` signs
  everyone out; sessions last 8 hours.
- Rate-limit counts live in memory, which is right for one process. Several would
  need a shared store.
- The public demo signs visitors in as an operator without a password, on sample
  data only (`DEMO_LOGIN`, off by default). Adding clients is refused there, because one
  visitor's text would be shown to all the others.
