import re

import pytest
from conftest import ROOT, Error, in_parallel, signed_in

EXPECTED = {"A1": "committed", "A2": "rolled_back", "A3": "rolled_back", "B1": "anomaly",
            "B2": "prevented", "B3": "anomaly", "C1": "committed"}


@pytest.mark.parametrize("code, status", EXPECTED.items())
def test_demo_reaches_its_documented_outcome(app, db, code, status):
    """And leaves real accounts, orders and the lab's own tables as they were."""
    from app.services import lab
    before = db.fingerprint()
    assert lab.run(code)["status"] == status
    assert db.fingerprint() == before
    assert db.value("SELECT COUNT(*) FROM lab_ledger") == 0
    assert db.value("SELECT COUNT(*) FROM lab_order") == 0


def test_visitors_can_run_the_same_demo_at_the_same_time(app):
    from app.services import lab
    results = in_parallel([lambda: lab.run("B2")] * 3)
    assert [r["status"] for r in results] == ["prevented"] * 3


def test_lab_results_belong_to_the_visitor_who_ran_them(app):
    first, second = signed_in(app), signed_in(app)
    first.post("/lab/run/A3")
    assert "ran at" in first.get("/lab").text
    assert "ran at" not in second.get("/lab").text


def test_unknown_demo_is_refused(web):
    assert "Unknown demo" in web.post("/lab/run/Z9", follow_redirects=True).text


@pytest.mark.parametrize("name", ["01", "02", "03", "07"])
def test_single_session_cli_scripts_run(session, db, name):
    """The errors the script says it expects, and no others."""
    from init_db import is_effective, split_statements
    path = next((ROOT / "database" / "demos").glob(f"{name}_*.sql"))
    text = path.read_text(encoding="utf-8")
    script, before, errors = session(autocommit=True), db.fingerprint(), []
    for statement in split_statements(re.sub(r"--.*", "", text)):
        if is_effective(statement) and not statement.startswith("USE "):
            try:
                script.run(statement)
            except Error as exc:
                errors.append(str(exc.errno))
    assert errors == re.findall(r"-- ERROR (\d+)", text)
    assert db.fingerprint() == before
