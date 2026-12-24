"""Order throughput, latency and errors, then the accounting checks.

    python load/orders.py --label baseline
    python load/orders.py --label tuned --profiles mixed --clients 50 --runs 3
    python load/orders.py --label soak --operations 100000 --profiles mixed --clients 50

Each client is a closed loop calling app.services.orders.place, the same
function the web app uses, so any retry the app does is part of the latency.

Profiles
    orders  only orders: 100 accounts, 12 stocks, 2 buys to 1 sell, 1-5 shares
    mixed   the same, plus a price tick every 250 ms and a margin scan every 250 ms

Every run starts from a rebuilt database and ends with scripts/check_accounts.py.
"""

import argparse
import multiprocessing as mp
import random
import statistics
import threading
import time
from collections import Counter

import common

ACCOUNTS = 100
WARMUP = 2.0
MAX_PROCESSES = 10  # spread clients over processes so the GIL is not the limit


def open_accounts(conn):
    cur = conn.cursor()
    ids = []
    for n in range(ACCOUNTS):
        ids.append(cur.callproc("sp_open_client", (
            f"Load {n}", f"load{n}@example.com", f"L{n:09d}", f"LOADX{n:04d}Z", "LOW",
            1_000_000_000, 0, 0))[7])
    cur.close()
    return ids


def error_name(exc):
    errno = getattr(exc, "errno", None)
    return {1213: "deadlock", 1205: "lock wait timeout", 1644: "business rule"}.get(
        errno, f"{type(exc).__name__} {errno}")


def background(service, period, stop, counts, tag):
    while not stop.is_set():
        try:
            service()
            counts[f"{tag} ok"] += 1
        except Exception as exc:
            counts[f"{tag} {error_name(exc)}"] += 1
        stop.wait(period)


def worker(clients, seed, accounts, helpers, seconds, operations, ready, go, results):
    """One process: `clients` order threads, plus the tick and scan loops if asked."""
    from app import db
    from app.config import Config
    from app.services import market, orders, risk
    db.init_pool(Config.DB, pool_size=clients + (2 if helpers else 0))

    lock, counts, latencies = threading.Lock(), Counter(), []
    start = [0.0]

    def client(n):
        rng, mine, lat = random.Random(seed * 1000 + n), Counter(), []
        measure_from, end = start[0] + WARMUP, start[0] + WARMUP + seconds
        done = 0
        while (done < operations) if operations else (time.perf_counter() < end):
            begun = time.perf_counter()
            try:
                orders.place(rng.choice(accounts), rng.randint(1, 12),
                             rng.choice(("BUY", "BUY", "SELL")), rng.randint(1, 5))
                outcome = "ok"
            except Exception as exc:
                outcome = error_name(exc)
            done += 1
            if operations or begun >= measure_from:
                mine[outcome] += 1
                if outcome == "ok":
                    lat.append(time.perf_counter() - begun)
        with lock:
            counts.update(mine)
            latencies.extend(lat)

    ready.release()
    go.wait()
    start[0] = time.perf_counter()
    stop, helper_counts, side = threading.Event(), Counter(), []
    if helpers:
        side = [threading.Thread(target=background, args=(fn, 0.25, stop, helper_counts, tag))
                for fn, tag in ((market.tick, "tick"), (risk.scan, "scan"))]
    threads = [threading.Thread(target=client, args=(n,)) for n in range(clients)]
    for t in side + threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    for t in side:
        t.join()
    results.put((dict(counts), dict(helper_counts), latencies, time.perf_counter() - start[0]))


def run_once(profile, clients, seconds, operations, seed):
    import check_accounts
    conn = common.rebuild()
    accounts = open_accounts(conn)
    deadlocks_sql = ("SELECT count FROM information_schema.innodb_metrics "
                     "WHERE name = 'lock_deadlocks'")
    deadlocks = common.value(conn, deadlocks_sql)

    processes = min(clients, MAX_PROCESSES)
    share = [clients // processes + (i < clients % processes) for i in range(processes)]
    ready, go, results = mp.Semaphore(0), mp.Event(), mp.Queue()
    per_client = -(-operations // clients) if operations else 0
    jobs = [mp.Process(target=worker, args=(
        n, seed * 100 + i, accounts, profile == "mixed" and i == 0, seconds, per_client,
        ready, go, results)) for i, n in enumerate(share)]
    for j in jobs:
        j.start()
    for _ in jobs:
        ready.acquire()
    go.set()
    parts = [results.get() for _ in jobs]
    for j in jobs:
        j.join()

    counts, helpers = Counter(), Counter()
    latencies = []
    for c, h, lat, _ in parts:
        counts.update(c)
        helpers.update(h)
        latencies += lat
    latencies.sort()
    elapsed = max(p[3] for p in parts) if operations else seconds
    # A refused order (no shares to sell) is a correct answer, not an error.
    attempts = sum(counts.values())
    errors = attempts - counts["ok"] - counts["business rule"]
    checks = check_accounts.check(conn)
    result = {
        "profile": profile, "clients": clients, "seconds": round(elapsed, 1),
        "orders_per_s": round(counts["ok"] / elapsed, 1),
        "p50_ms": round(common.percentile(latencies, 50) * 1000, 1),
        "p95_ms": round(common.percentile(latencies, 95) * 1000, 1),
        "attempts": attempts, "outcomes": dict(counts), "errors": errors,
        "error_pct": round(100 * errors / attempts, 3), "background": dict(helpers),
        "server_deadlocks": common.value(conn, deadlocks_sql) - deadlocks,
        "accounts": common.value(conn, "SELECT COUNT(*) FROM ledger_account"),
        "checks_failed": {name: len(bad) for name, bad in checks.items() if bad},
        "checks_run": len(checks),
    }
    return result, conn


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", required=True)
    parser.add_argument("--clients", type=int, nargs="+", default=[1, 10, 50])
    parser.add_argument("--profiles", nargs="+", default=["orders", "mixed"])
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--operations", type=int, default=0,
                        help="run this many order attempts instead of a fixed time")
    args = parser.parse_args()

    runs = []
    for profile in args.profiles:
        for clients in args.clients:
            batch = []
            for n in range(args.runs):
                result, conn = run_once(profile, clients, args.seconds, args.operations, n + 1)
                batch.append(result)
                print(f"{profile:7}{clients:3} clients run {n + 1}: "
                      f"{result['orders_per_s']:8} orders/s  p50 {result['p50_ms']:6} ms  "
                      f"p95 {result['p95_ms']:6} ms  errors {result['errors']}/"
                      f"{result['attempts']}  {result['background']}  deadlocks "
                      f"{result['server_deadlocks']}  checks failed "
                      f"{result['checks_failed'] or 0}", flush=True)
            runs += batch
            if len(batch) > 1:
                print(f"{'':7}median: " + ", ".join(
                    f"{k} {statistics.median(r[k] for r in batch):g}"
                    for k in ("orders_per_s", "p50_ms", "p95_ms", "error_pct")), flush=True)
    common.save(args.label, "soak" if args.operations else "orders", conn, {"runs": runs})


if __name__ == "__main__":
    main()
