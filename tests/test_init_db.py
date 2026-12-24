import init_db
import mysql.connector
import pytest
from conftest import SERVER


@pytest.fixture
def server():
    conn = mysql.connector.connect(**SERVER, autocommit=True)
    yield conn
    cur = conn.cursor()
    cur.execute("DROP DATABASE IF EXISTS margindesk_init_test")
    conn.close()


def quiet(*_):
    pass


def test_builds_the_named_database_and_will_not_overwrite_it(server):
    init_db.build(server, "margindesk_init_test", drop=True, seed=False, log=quiet)
    cur = server.cursor()
    cur.execute("SELECT COUNT(*) FROM margindesk_init_test.orders")
    assert cur.fetchone()[0] == 0
    cur.execute("INSERT INTO margindesk_init_test.audit_log (category, status, message) "
                "VALUES ('TEST', 'SUCCESS', 'keep me')")

    with pytest.raises(init_db.DatabaseNotEmpty):
        init_db.build(server, "margindesk_init_test", log=quiet)

    cur.execute("SELECT COUNT(*) FROM margindesk_init_test.audit_log")
    assert cur.fetchone()[0] == 1


def test_rejects_an_unsafe_name(server):
    with pytest.raises(ValueError):
        init_db.build(server, "x; DROP DATABASE mysql", log=quiet)


def test_splits_on_custom_delimiters():
    text = "SELECT 1;\nDELIMITER $$\nBEGIN\n SELECT 2;\nEND$$\nDELIMITER ;\nSELECT 3;"
    assert init_db.split_statements(text) == ["SELECT 1", "BEGIN\n SELECT 2;\nEND", "SELECT 3"]
