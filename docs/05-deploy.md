# Running a public demo

Two ways: Render's free plan, or your own server.

## On Render's free plan

`Dockerfile.demo` puts MySQL and the app in one container, because the free plan has no
MySQL and no disk that survives a restart. The sample data is baked into the image and every
start makes new random passwords, so there is nothing to configure and nothing to lose.
It is for sample data only.

1. Sign in at <https://dashboard.render.com> with GitHub.
2. **New > Web Service**, tab **Git Provider**, and choose this repository. The other tab,
   *Public Git Repository*, does not deploy new commits by itself.
3. Set these fields and leave the rest:

   | Field | Value |
   |---|---|
   | Language | Docker |
   | Branch | `main` |
   | Instance type | Free |
   | Dockerfile Path (under Advanced) | `./Dockerfile.demo` |
   | Health Check Path (under Advanced) | `/health` |

   No environment variables are needed.
4. **Create Web Service** and wait until it is live.
5. Open the link once to wake it, then click through it:

   ```console
   python scripts/smoke_test.py https://your-service.onrender.com
   ```

**The first page can take about a minute if the demo was asleep or has just restarted.**
Render stops a free service after 15 minutes without a visitor, and may restart it at any time.
It then starts with fresh sample data, which also resets every hour. An uptime monitor on
`/health` sends an alert when the demo is down. It can also keep the demo awake, but only if
its requests arrive less than 15 minutes apart. To check, wait 20 minutes and open `/robots.txt`:
Render answers it with `Disallow: /` while the demo sleeps, without waking it.

Staying awake all month takes up to 744 of the 750 free hours a month, so run no other free service in
the same Render workspace: when the hours run out, Render suspends them all until next month.

Render passes requests through Cloudflare and its own proxies. The container therefore takes the
visitor's address for rate limits from `CF-Connecting-IP`, not from `X-Forwarded-For`.

If MySQL or the app stops, the container stops and Render starts a new one. A reset takes
`/health` down for a few seconds (6 in a local test with the free plan's 0.1 CPU and 512 MB);
Render restarts a service only after 60 seconds. A reset that fails is logged and tried again
after 15 seconds.

To run the same container locally, over plain HTTP:

```console
docker build -t margindesk-demo -f Dockerfile.demo .
docker run --rm --cpus 0.1 --memory 512m -e COOKIE_SECURE=0 -p 8000:8000 margindesk-demo
```

Sources: Render on [free services](https://render.com/docs/free),
[web services](https://render.com/docs/web-services) and
[health checks](https://render.com/docs/health-checks).

## On your own server

One small Linux server and Docker. MySQL has no published port, so only the app can reach it.
The steps up to HTTPS on `localhost` were tested; the ones on a cloud provider's console are
written from its documentation.

### What it needs

- About 1 GB of free memory for MySQL and the app. x86 and ARM both work: every
  base image has both.
- Ports 80 and 443 open to the internet, and nothing else except SSH.
- A name that points at the server, for the certificate. A free DuckDNS name is enough.

### Steps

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

### Updating

The database keeps its old procedures until it is rebuilt, so rebuild it at once:

```console
git pull && docker compose up -d --build --wait
docker compose run --rm setup python scripts/init_db.py --drop
```

### Good to know

- The sample data is rebuilt every hour. Visitors see a "Back in a moment" page for a few seconds.
- Visitors cannot add clients in the demo, so nobody can publish text on it.
- Caddy gets and renews the certificate by itself.
- Point an uptime monitor at `/health`. It answers 503 when the database is down or empty. Let it
  confirm a failure before it alerts, because a reset takes a few seconds.
- `TRUST_PROXY=1` is only right behind Caddy: it makes the rate limits use the
  visitor's address from a header that anyone could otherwise forge.
