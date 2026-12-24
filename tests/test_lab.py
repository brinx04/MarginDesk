import threading
import time

import pytest
from conftest import bug

EXPECTED = {"A1": "committed", "A2": "rolled_back", "A3": "rolled_back", "B1": "anomaly",
            "B2": "prevented", "B3": "anomaly", "C1": "committed"}


@pytest.mark.parametrize("code, status", EXPECTED.items())
def test_demo_reaches_its_documented_outcome(app, code, status):
    from app.services import lab
    with app.app_context():
        assert lab.run(code)["status"] == status


@bug("B2", "the lab restores a snapshot over real changes")
def test_a_deposit_made_during_a_demo_survives(app, db):
    from app.services import lab
    before = db.ledger(106)["cash_bal"]
    demo = threading.Thread(target=lab.run, args=("B2",))
    demo.start()
    time.sleep(0.4)
    db.call("sp_cash_deposit", 106, 1000)
    demo.join()
    assert db.ledger(106)["cash_bal"] == before + 1000


@bug("B3", "results are stored in one global for every visitor")
def test_lab_results_belong_to_the_visitor_who_ran_them(app):
    first, second = app.test_client(), app.test_client()
    first.post("/lab/run/A3")
    assert "ran at" in first.get("/lab").text
    assert "ran at" not in second.get("/lab").text
