"""Click through a running demo over HTTP: python scripts/smoke_test.py [url]

Needs DEMO_LOGIN=1. Places a real (simulated) order, so never point it at anything
but sample data. Uses only the standard library.
"""

import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

URL = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def get(path):
    with browser.open(URL + path, timeout=30) as response:
        return response.read().decode()


def post(path, page, **form):
    form["csrf_token"] = re.search(r'name="csrf_token" value="([^"]+)"', get(page))[1]
    # Browsers send Referer; over HTTPS the CSRF check insists on it.
    request = urllib.request.Request(URL + path, urllib.parse.urlencode(form).encode(),
                                     {"Referer": URL + page})
    with browser.open(request, timeout=30) as response:
        return response.read().decode()


def expect(name, ok):
    print(f"{'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        sys.exit(1)


expect("health", '"database":"ok"' in get("/health").replace(" ", ""))
expect("pages need a login", "Staff sign-in" in get("/"))
expect("login page offers the demo", "Try the demo" in get("/login"))
expect("sample data note", "Sample data, resets every hour" in get("/login"))
try:
    browser.open(URL + "/login/demo", b"", timeout=30)
    expect("a form without a token is refused", False)
except urllib.error.HTTPError as exc:
    expect("a form without a token is refused", exc.code == 400)
expect("demo sign-in", "Morning sheet" in post("/login/demo", "/login"))
for path in ("/", "/orders", "/portfolio", "/clients", "/clients/101", "/risk",
             "/reconciliation", "/analytics?q=turnover", "/lab"):
    get(path)
expect("every page opens", True)
try:
    post("/clients/open", "/clients", name="Smoke Test")
    expect("adding clients is off", False)
except urllib.error.HTTPError as exc:
    expect("adding clients is off", exc.code == 403)
expect("an order executes", "executed" in post(
    "/orders/place", "/", account_id=101, stock_id=8, side="BUY", qty=1))
expect("prices tick", "tick applied" in post("/market/tick", "/"))
expect("margin call liquidated", "liquidate applied" in post("/risk/calls/702/liquidate", "/risk"))
expect("lab demo runs", "Session 2 waited" in post("/lab/run/B2", "/lab"))
expect("accounts reconcile", "Every account agrees" in get("/reconciliation"))
