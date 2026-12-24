# Running a public demo

One small Linux server, Docker, and four settings. MySQL has no published port,
so only the app can reach it. The steps up to HTTPS on `localhost` were tested; the
ones on a cloud provider's console are written from its documentation.

## What it needs

- About 1 GB of free memory for MySQL and the app. x86 and ARM both work: every
  base image has both.
- Ports 80 and 443 open to the internet, and nothing else except SSH.
- A name that points at the server, for the certificate. A free DuckDNS name is enough.

## Steps

1. Open ports 80 and 443 in the provider's firewall, and in the server's own if it
   has one (Oracle's Ubuntu images do, in `iptables`).
2. Install Docker from <https://docs.docker.com/engine/install/>.
3. On the server:

   ```console
   git clone https://github.com/brinx04/MarginDesk.git && cd MarginDesk
   python3 scripts/make_env.py
   ```

4. Edit `.env`:

   ```
   DEMO_LOGIN=1
   COOKIE_SECURE=1
   TRUST_PROXY=1
   DOMAIN=your-name.duckdns.org
   RESET_EVERY_SECONDS=86400
   ```

5. Start it and click through it:

   ```console
   docker compose --profile demo --profile https up -d --build --wait
   python3 scripts/smoke_test.py https://your-name.duckdns.org
   ```

## Good to know

- `--profile demo` rebuilds the sample data every `RESET_EVERY_SECONDS`. Visitors
  see a "Back in a moment" page for a few seconds.
- Caddy gets and renews the certificate by itself.
- Point a free uptime monitor at `/health`. It answers 503 when the database is down.
- Update with `git pull`, then the same `docker compose` command.
- `TRUST_PROXY=1` is only right behind Caddy: it makes the rate limits use the
  visitor's address from a header that anyone could otherwise forge.
