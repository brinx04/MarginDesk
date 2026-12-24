import re

import mysql.connector
import pytest
from conftest import DB_NAME, SERVER, signed_in
from mysql.connector import errorcode

PASSWORD = "correct horse battery"


@pytest.fixture
def people(db):
    from add_user import add_user
    add_user(db.conn, "viewer", PASSWORD, "VIEWER")
    add_user(db.conn, "operator", PASSWORD, "OPERATOR")


@pytest.fixture
def protected(app):
    """The app as deployed: CSRF checks and rate limits on."""
    from app.security import limiter
    app.config["WTF_CSRF_ENABLED"] = limiter.enabled = True
    limiter.reset()
    yield app
    app.config["WTF_CSRF_ENABLED"] = limiter.enabled = False


def token(client, page):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get(page).text)[1]


# ---------------------------------------------------------------- signing in

def test_every_page_and_action_needs_a_login(app):
    public = {"/login", "/login/demo", "/health"}
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static" or rule.rule in public:
            continue
        url = re.sub(r"<[^>]+>", "1", rule.rule)
        method = "POST" if "POST" in rule.methods else "GET"
        response = app.test_client().open(url, method=method)
        assert (response.status_code, response.headers.get("Location")) == (302, "/login"), url


@pytest.mark.parametrize("name", ["viewer", "operator"])
def test_sign_in_and_out(app, people, name):
    client = app.test_client()
    response = client.post("/login", data={"username": name, "password": PASSWORD})
    assert response.headers["Location"] == "/"
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Lax" in response.headers["Set-Cookie"]
    assert name in client.get("/").text
    client.post("/logout")
    assert client.get("/").headers["Location"] == "/login"


@pytest.mark.parametrize("name, password", [
    ("viewer", "wrong"), ("viewer", ""), ("nobody", PASSWORD), ("", ""), ("' OR 1=1 -- ", "x")])
def test_wrong_credentials_all_look_the_same(app, people, name, password):
    client = app.test_client()
    page = client.post("/login", data={"username": name, "password": password}).text
    assert "Wrong username or password" in page
    assert client.get("/").status_code == 302


def test_a_viewer_can_look_but_not_touch(app, db):
    viewer, account = signed_in(app, "VIEWER"), db.client(100)
    assert viewer.get("/clients").status_code == 200
    for rule in app.url_map.iter_rules():
        if "POST" in rule.methods and not rule.endpoint.startswith("auth."):
            assert viewer.post(re.sub(r"<[^>]+>", "1", rule.rule)).status_code == 403, rule
    viewer.post("/clients/funds", data={
        "account_id": account, "amount": "5", "direction": "DEPOSIT"})
    assert db.ledger(account)["cash_bal"] == 100


@pytest.fixture
def demo(app):
    app.config["DEMO_LOGIN"] = True
    yield app
    app.config["DEMO_LOGIN"] = False


def test_demo_login_only_exists_when_enabled(app):
    client = app.test_client()
    assert client.post("/login/demo").status_code == 404
    assert "Try the demo" not in client.get("/login").text


def test_the_demo_needs_no_password(demo):
    client = demo.test_client()
    assert "Try the demo" in client.get("/login").text
    client.post("/login/demo")
    assert client.get("/").status_code == 200


NEW_CLIENT = {"name": "Demo Visitor", "email": "visitor@example.com", "phone": "0000007777",
              "pan": "ZZZZZ7777Z", "deposit": "10"}


def test_the_demo_does_not_accept_new_clients(demo, db):
    """Whatever a visitor typed would be shown to every other visitor."""
    client, count = signed_in(demo), "SELECT COUNT(*) FROM user"
    before = db.value(count)
    response = client.post("/clients/open", data=NEW_CLIENT)
    assert response.status_code == 403 and "off in the public demo" in response.text
    assert db.value(count) == before
    page = client.get("/clients").text
    assert "/clients/open" not in page and "/clients/funds" in page


NOTE = "Sample data, resets every hour"
REPO = 'href="https://github.com/brinx04/MarginDesk"'
PAGES = ("/", "/orders", "/portfolio", "/clients", "/clients/101", "/risk", "/reconciliation",
         "/analytics", "/lab", "/no-such-page")


def test_every_demo_page_says_it_is_sample_data_and_links_to_the_code(demo):
    client = signed_in(demo)
    texts = {page: client.get(page).text for page in PAGES}
    texts["/login"] = demo.test_client().get("/login").text
    for page, text in texts.items():
        assert NOTE in text and REPO in text, page


def test_a_private_installation_does_not_claim_to_reset(web):
    text = web.get("/").text
    assert NOTE not in text and REPO in text


def test_short_passwords_are_refused(db):
    from add_user import add_user
    with pytest.raises(ValueError):
        add_user(db.conn, "short", "elevenchars", "VIEWER")


def test_the_app_will_not_start_without_a_secret(app, monkeypatch):
    from app import create_app
    from app.config import Config
    for weak in ("", "CHANGE-ME"):
        monkeypatch.setattr(Config, "SECRET_KEY", weak)
        with pytest.raises(RuntimeError, match="SECRET_KEY"):
            create_app()


# --------------------------------------------------- forged and repeated requests

def test_a_form_without_a_token_changes_nothing(protected, db):
    client, account = signed_in(protected), db.client(100)
    form = {"account_id": account, "amount": "5", "direction": "DEPOSIT"}
    assert client.post("/clients/funds", data=form).status_code == 400
    assert db.ledger(account)["cash_bal"] == 100
    client.post("/clients/funds", data={**form, "csrf_token": token(client, "/clients")})
    assert db.ledger(account)["cash_bal"] == 105


def test_every_form_carries_a_token(app, db):
    client = signed_in(app)
    pages = [client.get(p).text for p in ("/", "/orders", "/clients", "/risk", "/lab")]
    pages.append(app.test_client().get("/login").text)
    for page in pages:
        assert page.count('method="post"') == page.count('name="csrf_token"') > 0


def test_password_guessing_is_slowed_down(protected):
    client = protected.test_client()
    form = {"username": "viewer", "password": "guess", "csrf_token": token(client, "/login")}
    codes = [client.post("/login", data=form).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]


def sign_in_as(protected, address, times):
    """Failed sign-ins from one visitor behind Cloudflare; returns the last status."""
    client = protected.test_client()
    form = {"username": "viewer", "password": "guess", "csrf_token": token(client, "/login")}
    for _ in range(times):
        response = client.post("/login", data=form, headers={"CF-Connecting-IP": address})
    return response.status_code


def test_each_visitor_behind_cloudflare_has_their_own_limit(protected, monkeypatch):
    monkeypatch.setitem(protected.config, "CLIENT_IP_HEADER", "CF-Connecting-IP")
    assert sign_in_as(protected, "203.0.113.1", 11) == 429
    assert sign_in_as(protected, "203.0.113.2", 1) == 200
    # One IPv6 visitor has a whole /64 to pick addresses from.
    assert sign_in_as(protected, "2001:db8:0:1::1", 11) == 429
    assert sign_in_as(protected, "2001:db8:0:1::2", 1) == 429
    assert sign_in_as(protected, "2001:db8:0:2::1", 1) == 200


def test_the_address_header_is_ignored_unless_configured(protected):
    """Without Cloudflare in front, anyone could send it to escape the limit."""
    assert sign_in_as(protected, "203.0.113.1", 10) == 200
    assert sign_in_as(protected, "203.0.113.2", 1) == 429


def test_headers_and_no_inline_scripts(web):
    response = web.get("/")
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "script-src" not in csp  # so scripts fall back to 'self' only
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    for page in ("/", "/orders", "/clients", "/risk", "/lab"):
        text = web.get(page).text
        assert not re.search(r"<script(?![^>]*src=)|\son\w+=", text)


# ---------------------------------------------------------- the database user

@pytest.fixture
def limited(built_database):
    import os
    conn = mysql.connector.connect(
        host=SERVER["host"], port=SERVER["port"], user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"], database=DB_NAME, autocommit=True)
    yield conn
    conn.close()


@pytest.mark.parametrize("statement", [
    "UPDATE ledger_account SET cash_bal = 1", "SELECT * FROM ledger_account",
    "INSERT INTO trade (order_id, qty, price) VALUES (5001, 1, 1)",
    "SELECT * FROM app_user", "SELECT * FROM user", "DELETE FROM audit_log",
    "UPDATE stock SET current_price = 1", "DROP TABLE trade", "DROP TRIGGER trg_trade_settle",
    "CREATE TABLE x (a INT)", "UPDATE v_market SET current_price = 1",
    "GRANT SELECT ON mysql.* TO margindesk_test", "SELECT * FROM mysql.user"])
def test_the_application_user_cannot_reach_the_tables(limited, statement):
    cur = limited.cursor()
    with pytest.raises(mysql.connector.Error) as error:
        cur.execute(statement)
    assert error.value.errno in {
        errorcode.ER_TABLEACCESS_DENIED_ERROR, errorcode.ER_DBACCESS_DENIED_ERROR,
        errorcode.ER_ACCESS_DENIED_ERROR, errorcode.ER_SPECIFIC_ACCESS_DENIED_ERROR}
