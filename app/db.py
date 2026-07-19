"""Database access layer.

A small connection pool serves normal page queries. The transaction lab
bypasses the pool with raw_connection() because its demos need to hold
locks and set isolation levels on dedicated sessions.
"""

from contextlib import contextmanager

import mysql.connector
from mysql.connector import pooling

_pool = None
_db_config = None


def init_pool(db_config, pool_size=5):
    global _pool, _db_config
    _db_config = dict(db_config)
    _pool = pooling.MySQLConnectionPool(
        pool_name="margindesk",
        pool_size=pool_size,
        autocommit=True,
        **_db_config,
    )


@contextmanager
def get_conn():
    conn = _pool.get_connection()
    try:
        yield conn
    finally:
        conn.close()  # returns the connection to the pool


def query(sql, params=None):
    """Run a SELECT and return a list of dict rows."""
    with get_conn() as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params or ())
        rows = cur.fetchall()
        cur.close()
        return rows


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=None):
    """Run a single DML statement and return the affected row count."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql, params or ())
        conn.commit()
        affected = cur.rowcount
        cur.close()
        return affected


def call_proc(name, args=()):
    """Call a stored procedure; returns the (possibly OUT-modified) args tuple."""
    with get_conn() as conn:
        cur = conn.cursor()  # plain cursor: OUT params come back as a tuple
        result = cur.callproc(name, args)
        for rs in cur.stored_results():
            rs.fetchall()
        conn.commit()
        cur.close()
        return result


def raw_connection(autocommit=False):
    """Dedicated (non-pooled) session -- used by the transaction lab."""
    return mysql.connector.connect(autocommit=autocommit, **_db_config)
