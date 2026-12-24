import pytest
from conftest import ROOT, in_parallel, signed_in

PAGES = ["/", "/orders", "/portfolio", "/clients", "/risk", "/reconciliation",
         "/analytics", "/lab"]


@pytest.mark.parametrize("page", PAGES)
def test_pages_render(web, page):
    assert web.get(page).status_code == 200


def test_every_analytics_query_runs(web):
    from app.services import analytics
    for query in analytics.QUERIES:
        assert web.get("/analytics", query_string={"q": query["key"]}).status_code == 200


def test_the_cli_query_file_matches_the_page():
    from app.services import analytics
    text = (ROOT / "database" / "analytics.sql").read_text(encoding="utf-8")
    for query in analytics.QUERIES:
        assert " ".join(query["sql"].split()) + ";" in " ".join(text.split()), query["key"]


def test_order_ticket_places_an_order(web, db):
    account, stock = db.client(), db.stock()
    response = web.post("/orders/place", data={
        "account_id": account, "stock_id": stock, "side": "BUY", "qty": 3, "next": "/orders"},
        follow_redirects=True)
    assert "executed" in response.text
    assert db.qty(account, stock) == 3


def test_a_rejected_order_shows_the_reason(web, db):
    response = web.post("/orders/place", data={
        "account_id": db.client(1), "stock_id": db.stock(), "side": "BUY", "qty": 1},
        follow_redirects=True)
    assert "insufficient available margin" in response.text


def test_submitting_the_ticket_twice_places_one_order(web, db):
    account, stock = db.client(), db.stock()
    form = {"account_id": account, "stock_id": stock, "side": "BUY", "qty": 3,
            "client_key": "form-1", "limit_price": "100"}
    for _ in range(2):
        web.post("/orders/place", data=form)
    assert db.qty(account, stock) == 3


def test_health(web, db):
    body = web.get("/health").json
    assert body["database"] == "ok" and "order_p95_ms" in body


def test_funds_form_moves_money(web, db):
    account = db.client(100)
    web.post("/clients/funds", data={
        "account_id": account, "amount": "50.25", "direction": "DEPOSIT"})
    assert float(db.ledger(account)["cash_bal"]) == 150.25


@pytest.mark.parametrize("amount", ["nan", "inf", "1e5", "-5", "0.001", "", "0", "1" * 14])
def test_bad_amounts_never_reach_the_ledger(web, db, amount):
    account = db.client(100)
    web.post("/clients/funds", data={
        "account_id": account, "amount": amount, "direction": "DEPOSIT"})
    assert db.ledger(account)["cash_bal"] == 100


def test_onboarding_checks_its_input(web, db):
    form = {"name": "New Client", "email": "new@example.com", "phone": "0000009999",
            "pan": "zzzzz9999z", "deposit": "10.50"}
    count = "SELECT COUNT(*) FROM trading_account"
    before = db.value(count)
    for bad in ({"phone": "123"}, {"pan": "nope"}, {"deposit": "-1"}, {"deposit": "nan"}):
        web.post("/clients/open", data={**form, **bad})
    assert db.value(count) == before
    assert "onboarded" in web.post("/clients/open", data=form, follow_redirects=True).text
    assert "already exists" in web.post("/clients/open", data=form, follow_redirects=True).text
    assert db.value(count) == before + 1


def test_database_errors_are_not_shown_to_users(web, db):
    page = web.post("/clients/open", data={
        "name": "X", "email": "x9@example.com", "phone": "0000008888", "pan": "ZZZZZ8888Z",
        "risk": "NO SUCH RISK"}, follow_redirects=True).text
    assert "Nothing was changed" in page and "risk_level" not in page


def test_statement_page(web, db):
    account = db.client(1234)
    assert "1,234.00" in web.get(f"/clients/{account}").text
    assert web.get("/clients/99999999").status_code == 404


@pytest.mark.parametrize("fall", ["0", "20", "99", "1000", "abc"])
def test_price_shock_accepts_any_input(web, fall):
    assert web.get("/risk", query_string={"fall": fall}).status_code == 200


def test_price_shock_predicts_calls_and_losses(app, db):
    """Falling 40% from 100 is the call at 60; falling 60% leaves a 20,000 debt."""
    from app.services import risk
    account, stock = db.client(100000), db.stock(100, initial=0.5)
    db.place(account, stock, "BUY", 2000)
    mine = {fall: next((r for r in risk.shock(fall) if r["account_id"] == account), None)
            for fall in (33, 40, 60)}
    assert mine[33] is None
    assert (mine[40]["equity_after"], mine[40]["requirement_after"]) == (20000, 30000)
    assert (mine[40]["firm_loss"], mine[60]["firm_loss"]) == (0, 20000)


def test_reconciliation_page_agrees(web):
    assert "Every account agrees" in web.get("/reconciliation").text


def test_risk_page_survives_an_account_with_no_cash(web, db):
    db.client(0)
    assert web.get("/risk").status_code == 200


def test_twenty_visitors_at_once_all_get_a_page(app):
    codes = in_parallel([lambda: signed_in(app).get("/").status_code for _ in range(20)])
    assert codes == [200] * 20


@pytest.mark.parametrize("target", [
    "https://evil.example/", "//evil.example/", "/\\evil.example/", "javascript:alert(1)"])
def test_redirects_stay_on_this_site(web, target):
    response = web.post("/orders/place", data={"next": target})
    assert response.headers["Location"].startswith("/")
    assert "evil" not in response.headers["Location"]


def test_a_missing_database_shows_a_page_not_a_stack_trace(web, monkeypatch):
    """What a visitor sees while the demo data is rebuilt."""
    from app.services import risk
    monkeypatch.setattr(risk, "open_calls", lambda: db_module.query("SELECT * FROM v_gone"))
    from app import db as db_module
    response = web.get("/risk")
    assert response.status_code == 503
    assert "Back in a moment" in response.text and "v_gone" not in response.text


def test_health_fails_when_the_tables_are_missing(web, monkeypatch):
    """An uptime check must notice a reset that left an empty database."""
    from app import db as db_module
    real = db_module.query_one
    monkeypatch.setattr(db_module, "query_one",
                        lambda sql, *a: real(sql.replace("v_market", "v_gone"), *a))
    assert web.get("/health").status_code == 503
