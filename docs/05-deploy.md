# Running a public demo

One small Linux server and Docker. MySQL has no published port,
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
   python3 scripts/make_env.py --demo your-name.duckdns.org
   docker compose up -d --build --wait
   python3 scripts/smoke_test.py https://your-name.duckdns.org
   ```

   `--demo` writes `.env` with random passwords, the demo sign-in, HTTPS-only cookies and the
   Compose profiles for the hourly reset and for HTTPS.

## Updating

The database keeps its old procedures until it is rebuilt, so rebuild it at once:

```console
git pull && docker compose up -d --build --wait
docker compose run --rm setup python scripts/init_db.py --drop
```

## Good to know

- The sample data is rebuilt every hour. Visitors see a "Back in a moment" page for a few seconds.
- Visitors cannot add clients in the demo, so nobody can publish text on it.
- Caddy gets and renews the certificate by itself.
- Point an uptime monitor at `/health`. It answers 503 when the database is down or empty. Let it
  confirm a failure before it alerts, because a reset takes a few seconds.
- `TRUST_PROXY=1` is only right behind Caddy: it makes the rate limits use the
  visitor's address from a header that anyone could otherwise forge.
