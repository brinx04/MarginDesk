"""Time every report and the main pages with a million orders and trades.

    python load/reports.py --label baseline [--rows 1000000] [--repeat 5] [--reuse]

Rows are bulk loaded with the triggers dropped, then the triggers are put
back; balances are not meaningful here, only sizes. --reuse keeps the last
loaded database. The first call of each query is reported apart from the rest.
"""

import argparse
import re
import statistics
import time

import common


def bulk_load(conn, rows):
    import init_db
    cur = conn.cursor()
    trigger_file = init_db.SQL_DIR / "02_triggers.sql"
    triggers = re.findall(r"DROP TRIGGER IF EXISTS (\w+)", trigger_file.read_text("utf-8"))
    for name in triggers:
        cur.execute(f"DROP TRIGGER IF EXISTS {name}")
    cur.execute("SHOW COLUMNS FROM orders")
    columns = {r[0] for r in cur.fetchall()}
    extra, values = "", ""
    if "filled_qty" in columns:
        extra = ", filled_qty, last_fill_at"
        values = ", 1 + i % 50, NOW() - INTERVAL i * 20 SECOND"
    cur.execute("SET cte_max_recursion_depth = 100000")
    for first in range(1, rows + 1, 50000):
        last = min(first + 49999, rows)
        cur.execute(
            f"INSERT INTO orders "
            f"(account_id, stock_id, side, qty, price, status, placed_at{extra}) "
            f"WITH RECURSIVE n AS (SELECT {first} AS i UNION ALL SELECT i + 1 FROM n "
            f"WHERE i < {last}) SELECT 101 + i % 10, 1 + i % 12, IF(i % 3, 'BUY', 'SELL'), "
            f"1 + i % 50, 100 + i % 900, 'EXECUTED', NOW() - INTERVAL i * 20 SECOND{values} FROM n")
    cur.execute("SELECT COALESCE(MAX(order_id), 0) FROM trade")
    done = cur.fetchone()[0]
    cur.execute("SELECT MIN(order_id), MAX(order_id) FROM orders WHERE order_id > 5028")
    low, high = cur.fetchone()
    assert done < low
    for first in range(low, high + 1, 50000):
        cur.execute("INSERT INTO trade (order_id, qty, price, executed_at) "
                    "SELECT order_id, qty, price, placed_at FROM orders "
                    "WHERE order_id BETWEEN %s AND %s", (first, first + 49999))
    cur.execute("ANALYZE TABLE orders, trade")
    cur.fetchall()
    init_db.run_file(cur, trigger_file, common.DB_NAME)
    cur.close()


def timed(fn, repeat):
    times = []
    for _ in range(repeat + 1):
        begun = time.perf_counter()
        fn()
        times.append((time.perf_counter() - begun) * 1000)
    return {"first_ms": round(times[0], 1),
            "median_ms": round(statistics.median(times[1:]), 1),
            "max_ms": round(max(times[1:]), 1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", required=True)
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()

    if args.reuse:
        conn = common.connect(database=common.DB_NAME)
    else:
        conn = common.rebuild()
        begun = time.perf_counter()
        bulk_load(conn, args.rows)
        print(f"loaded {args.rows:,} orders and trades in {time.perf_counter() - begun:.0f} s")

    from app import create_app
    from app.services import analytics, orders
    app = create_app()
    from app.security import limiter
    limiter.enabled = False
    web = app.test_client()
    with web.session_transaction() as session:
        session.update(username="load", role="OPERATOR")

    def page(url):
        assert web.get(url).status_code == 200, url

    results = {}

    def measure(name, fn):
        results[name] = timed(fn, args.repeat)
        r = results[name]
        print(f"{name:34} first {r['first_ms']:9.1f}  median {r['median_ms']:9.1f}  "
              f"max {r['max_ms']:9.1f} ms", flush=True)

    with app.app_context():
        measure("blotter, latest 200", orders.blotter)
        measure("blotter, latest 200 buys", lambda: orders.blotter(side="BUY"))
        measure("blotter, pending", lambda: orders.blotter(status="PENDING"))
        measure("recent orders, latest 8", orders.recent)
        for q in analytics.QUERIES:
            measure("report: " + q["key"], lambda q=q: analytics.run(q["key"]))
        for url in ("/", "/orders", "/portfolio", "/clients", "/risk"):
            measure("page: " + url, lambda url=url: page(url))

    plans = {}
    cur = conn.cursor()
    explained = {"blotter, latest 200": "SELECT * FROM v_order_blotter "
                 "ORDER BY placed_at DESC, order_id DESC LIMIT 200"}
    explained.update({"report: " + q["key"]: q["sql"] for q in analytics.QUERIES
                      if results["report: " + q["key"]]["median_ms"] > 100})
    for name, sql in explained.items():
        cur.execute("EXPLAIN ANALYZE " + sql)
        plans[name] = "".join(r[0] for r in cur.fetchall()).splitlines()
    cur.close()

    counts = {t: common.value(conn, f"SELECT COUNT(*) FROM {t}") for t in ("orders", "trade")}
    common.save(args.label, "reports", conn, {
        "rows": counts, "repeats": args.repeat, "timings": results, "explain_analyze": plans})


if __name__ == "__main__":
    main()
