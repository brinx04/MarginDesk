"""Bootstrap the MarginDesk database (DB_NAME, default margin_trading_db).

Executes the files in database/ in order:

    01_schema.sql -> 02_triggers.sql -> 03_procedures.sql
    -> 04_views.sql -> 05_seed.sql

Then creates the application's own MySQL user (DB_USER), which can read the
views, call the procedures and write the lab's private tables, and nothing else.

Handles DELIMITER blocks so the same .sql files also work unchanged in the
MySQL CLI or Workbench. Connection settings come from .env (see .env.example).

Usage:
    python scripts/init_db.py            # create schema + seed; refuses to
                                         # touch a database that has tables
    python scripts/init_db.py --drop     # drop the database first (deletes data)
    python scripts/init_db.py --if-empty # do nothing if it has tables already
    python scripts/init_db.py --no-seed  # schema/triggers/procs/views only
"""

import argparse
import os
import re
import sys
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

# The name written in the .sql files, which also run by hand in the mysql CLI.
SCRIPT_DB_NAME = "margin_trading_db"

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "database"

SQL_FILES = [
    "01_schema.sql",
    "02_triggers.sql",
    "03_procedures.sql",
    "04_views.sql",
    "05_seed.sql",
]


def split_statements(sql_text):
    """Split a script into executable statements, honouring DELIMITER lines."""
    delimiter = ";"
    buffer = []
    statements = []

    for line in sql_text.splitlines():
        stripped = line.strip()

        if stripped.upper().startswith("DELIMITER"):
            leftover = "".join(buffer).strip()
            if leftover:
                statements.append(leftover)
            buffer = []
            delimiter = stripped.split(None, 1)[1].strip()
            continue

        buffer.append(line + "\n")
        joined = "".join(buffer).rstrip()
        if joined.endswith(delimiter):
            statement = joined[: -len(delimiter)].strip()
            if statement:
                statements.append(statement)
            buffer = []

    leftover = "".join(buffer).strip()
    if leftover:
        statements.append(leftover)
    return statements


def is_effective(statement):
    """True if the statement contains anything beyond comments."""
    for line in statement.splitlines():
        line = line.strip()
        if line and not line.startswith("--"):
            return True
    return False


def run_file(cursor, path, db_name=SCRIPT_DB_NAME):
    """Run one .sql file against db_name instead of the name in the script."""
    text = re.sub(rf"\b{SCRIPT_DB_NAME}\b", db_name, path.read_text(encoding="utf-8"))
    statements = [s for s in split_statements(text) if is_effective(s)]
    for statement in statements:
        try:
            cursor.execute(statement)
            if cursor.with_rows:
                cursor.fetchall()
        except mysql.connector.Error as err:
            first_line = next(line for line in statement.splitlines() if line.strip())
            print(f"\n  FAILED in {path.name}")
            print(f"  statement: {first_line.strip()[:100]}")
            print(f"  error    : {err}")
            raise
    return len(statements)


def count_in_schema(cursor, table, column, db_name):
    cursor.execute(
        f"SELECT COUNT(*) FROM information_schema.{table} WHERE {column} = %s",
        (db_name,))
    return cursor.fetchone()[0]


class DatabaseNotEmpty(RuntimeError):
    """Raised instead of silently destroying an existing database."""


def build(conn, db_name, drop=False, seed=True, log=print):
    """Create db_name from the .sql files over an open autocommit connection."""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", db_name):
        raise ValueError(f"Unsafe database name: {db_name!r}")

    cursor = conn.cursor()
    try:
        if drop:
            log(f"Dropping database {db_name} ...")
            cursor.execute(f"DROP DATABASE IF EXISTS {db_name}")
        elif count_in_schema(cursor, "tables", "table_schema", db_name):
            raise DatabaseNotEmpty(
                f"Database {db_name} already has tables. Rebuilding deletes its data; "
                "run again with --drop if that is what you want.")

        for name in SQL_FILES if seed else SQL_FILES[:-1]:
            count = run_file(cursor, SQL_DIR / name, db_name)
            log(f"  {name:<22} {count:>3} statements  OK")

        tables = count_in_schema(cursor, "tables", "table_schema", db_name)
        routines = count_in_schema(cursor, "routines", "routine_schema", db_name)
        triggers = count_in_schema(cursor, "triggers", "trigger_schema", db_name)
        log(f"\nDone. {db_name}: {tables} tables/views, {routines} procedures, "
            f"{triggers} triggers.")
    finally:
        cursor.close()


LAB_TABLES = ("lab_ledger", "lab_order", "lab_trade", "lab_run")


def create_app_user(conn, db_name, user, password):
    """Create or reset the limited user the web application connects as."""
    cursor = conn.cursor()
    account, who = "%s@%s", (user, "%")
    try:
        # Not dropped and recreated: a running app may be connected as this user.
        cursor.execute(f"CREATE USER IF NOT EXISTS {account}", who)
        cursor.execute(f"ALTER USER {account} IDENTIFIED BY %s", (*who, password))
        cursor.execute(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account}", who)
        cursor.execute("SELECT table_name FROM information_schema.views "
                       "WHERE table_schema = %s", (db_name,))
        for (view,) in cursor.fetchall():
            cursor.execute(f"GRANT SELECT ON {db_name}.{view} TO {account}", who)
        cursor.execute("SELECT routine_name FROM information_schema.routines "
                       "WHERE routine_schema = %s AND routine_type = 'PROCEDURE'", (db_name,))
        for (routine,) in cursor.fetchall():
            cursor.execute(f"GRANT EXECUTE ON PROCEDURE {db_name}.{routine} TO {account}", who)
        for table in LAB_TABLES:
            cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {db_name}.{table} "
                           f"TO {account}", who)
    finally:
        cursor.close()


def main():
    parser = argparse.ArgumentParser(description="Initialise the MarginDesk database")
    parser.add_argument("--drop", action="store_true",
                        help="drop the existing database before rebuilding (deletes data)")
    parser.add_argument("--no-seed", action="store_true",
                        help="skip 05_seed.sql")
    parser.add_argument("--if-empty", action="store_true",
                        help="succeed without changes if the database already has tables")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    config = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_ADMIN_USER", "root"),
        "password": os.getenv("DB_ADMIN_PASSWORD", ""),
        "autocommit": True,
    }
    db_name = os.getenv("DB_NAME", SCRIPT_DB_NAME)
    app_user, app_password = os.getenv("DB_USER", ""), os.getenv("DB_PASSWORD", "")
    if not app_user or not app_password or app_user in ("root", config["user"]):
        sys.exit("Set DB_USER and DB_PASSWORD in .env to a separate user for the application "
                 "(this script creates it), and DB_ADMIN_USER / DB_ADMIN_PASSWORD to your "
                 "MySQL administrator. See .env.example.")

    try:
        conn = mysql.connector.connect(**config)
    except mysql.connector.Error as err:
        print(f"Could not connect to MySQL at {config['host']}:{config['port']} -- {err}")
        print("Check that the server is running and .env has the right credentials.")
        sys.exit(1)

    try:
        build(conn, db_name, drop=args.drop, seed=not args.no_seed)
        create_app_user(conn, db_name, app_user, app_password)
        print(f"Created the application's MySQL user {app_user}.")
    except DatabaseNotEmpty as err:
        if not args.if_empty:
            sys.exit(str(err))
        print(f"{db_name} already exists; left as it is.")
    except ValueError as err:
        sys.exit(str(err))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
