"""Client onboarding and funds movement."""

from app import db


def overview():
    return db.query("""
        SELECT ao.*, d.dp_id, d.bo_id, u.email, u.phone, u.pan_no
        FROM v_account_overview ao
        JOIN user u          ON u.user_id = ao.user_id
        LEFT JOIN demat_account d ON d.user_id = ao.user_id
        ORDER BY ao.account_id
    """)


def accounts_for_ticket():
    """Active accounts with free margin -- feeds the order ticket dropdown."""
    return db.query("""
        SELECT account_id, client_name, free_margin
        FROM v_account_overview
        WHERE status = 'ACTIVE'
        ORDER BY account_id
    """)


def statement(account_id):
    """One account with every figure its margin statement explains."""
    return db.query_one("SELECT * FROM v_account_overview WHERE account_id = %s", (account_id,))


def positions(account_id):
    return db.query("SELECT * FROM v_portfolio WHERE account_id = %s ORDER BY symbol",
                    (account_id,))


def open_client(name, email, phone, pan, risk, deposit):
    result = db.call_proc("sp_open_client",
                          (name, email, phone, pan, risk, deposit, 0, 0))
    return result[6], result[7]  # user_id, account_id


def deposit(account_id, amount):
    db.call_proc("sp_cash_deposit", (account_id, amount))


def withdraw(account_id, amount):
    db.call_proc("sp_cash_withdraw", (account_id, amount))


def cash_journal(limit=25):
    return db.query("""
        SELECT ct.txn_id, ct.account_id, u.name AS client_name,
               ct.txn_type, ct.amount, ct.balance_after, ct.note, ct.created_at
        FROM cash_transaction ct
        JOIN trading_account ta ON ta.account_id = ct.account_id
        JOIN user u             ON u.user_id = ta.user_id
        ORDER BY ct.txn_id DESC
        LIMIT %s
    """, (limit,))
