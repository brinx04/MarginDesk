"""Database access layer.

A small connection pool serves normal page queries. The transaction lab
bypasses the pool with raw_connection() because its demos need to hold
locks and set isolation levels on dedicated sessions.
"""

import random
import threading
import time
from contextlib import contextmanager, suppress

import mysql.connector
from mysql.connector import errorcode, pooling

from app import metrics

POOL_WAIT_SECONDS = 10
MAX_ATTEMPTS = 5

# In both cases MySQL has not applied the work: a deadlock victim is rolled back
# by the server, and every procedure rolls back when a lock wait times out.
RETRYABLE = {errorcode.ER_LOCK_DEADLOCK, errorcode.ER_LOCK_WAIT_TIMEOUT}

_pool = None
_db_config = None
_free = None


class DatabaseBusy(Exception):
    """Every pooled connection stayed in use for POOL_WAIT_SECONDS."""


def init_pool(db_config, pool_size=5):
    global _pool, _db_config, _free
    _db_config = dict(db_config)
    _pool = pooling.MySQLConnectionPool(
        pool_name="margindesk",
        pool_size=pool_size,
        autocommit=True,
        # Resetting the session on every return cost three round trips, a quarter
        # of an order's time. Nothing here leaves state behind: queries autocommit
        # and procedures end their own transaction. get_conn resets after an error.
        pool_reset_session=False,
        **_db_config,
    )
    _free = threading.BoundedSemaphore(pool_size)


@contextmanager
def get_conn():
    """Borrow a connection. The connector's pool raises at once when it is
    empty, so a semaphore of the same size makes callers wait their turn."""
    if not _free.acquire(timeout=POOL_WAIT_SECONDS):
        raise DatabaseBusy
    try:
        conn = _pool.get_connection()
        try:
            yield conn
        except BaseException:
            with suppress(mysql.connector.Error):
                conn.reset_session()  # also rolls back anything left open
            raise
        finally:
            conn.close()  # returns the connection to the pool
    finally:
        _free.release()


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
        affected = cur.rowcount
        cur.close()
        return affected


def _call_once(name, args):
    with get_conn() as conn:
        cur = conn.cursor()  # plain cursor: OUT params come back as a tuple
        try:
            return cur.callproc(name, args)
        finally:
            cur.close()


def call_proc(name, args=()):
    """Call a stored procedure; returns the (possibly OUT-modified) args tuple.

    A deadlock or lock timeout is retried after a short random pause. A lost
    connection is not: the work may have been committed before the reply was lost.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return _call_once(name, args)
        except mysql.connector.Error as exc:
            if exc.errno not in RETRYABLE or attempt == MAX_ATTEMPTS:
                raise
            metrics.count("retries")
        time.sleep(random.uniform(0, 0.01 * 2 ** attempt))


def raw_connection(autocommit=False):
    """Dedicated (non-pooled) session -- used by the transaction lab."""
    return mysql.connector.connect(autocommit=autocommit, **_db_config)
