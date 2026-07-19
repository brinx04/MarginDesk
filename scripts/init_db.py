"""Bootstrap the margin_trading_db database.

Executes the files in database/ in order:

    01_schema.sql -> 02_triggers.sql -> 03_procedures.sql
    -> 04_views.sql -> 05_seed.sql

Handles DELIMITER blocks so the same .sql files also work unchanged in the
MySQL CLI or Workbench. Connection settings come from .env (see .env.example).

Usage:
    python scripts/init_db.py            # (re)create schema + seed
    python scripts/init_db.py --drop     # drop the database first
    python scripts/init_db.py --no-seed  # schema/triggers/procs/views only
"""

import argparse
import os
import sys
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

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


def run_file(cursor, path):
    statements = [s for s in split_statements(path.read_text(encoding="utf-8"))
                  if is_effective(s)]
    for statement in statements:
        try:
            cursor.execute(statement)
            if cursor.with_rows:
                cursor.fetchall()
        except mysql.connector.Error as err:
            first_line = next(l for l in statement.splitlines() if l.strip())
            print(f"\n  FAILED in {path.name}")
            print(f"  statement: {first_line.strip()[:100]}")
            print(f"  error    : {err}")
            raise
    return len(statements)


def main():
    parser = argparse.ArgumentParser(description="Initialise margin_trading_db")
    parser.add_argument("--drop", action="store_true",
                        help="drop the existing database before rebuilding")
    parser.add_argument("--no-seed", action="store_true",
                        help="skip 05_seed.sql")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    config = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "autocommit": True,
    }
    db_name = os.getenv("DB_NAME", "margin_trading_db")

    try:
        conn = mysql.connector.connect(**config)
    except mysql.connector.Error as err:
        print(f"Could not connect to MySQL at {config['host']}:{config['port']} -- {err}")
        print("Check that the server is running and .env has the right credentials.")
        sys.exit(1)

    cursor = conn.cursor()

    if args.drop:
        print(f"Dropping database {db_name} ...")
        cursor.execute(f"DROP DATABASE IF EXISTS {db_name}")

    files = SQL_FILES[:-1] if args.no_seed else SQL_FILES
    for name in files:
        path = SQL_DIR / name
        count = run_file(cursor, path)
        print(f"  {name:<22} {count:>3} statements  OK")

    cursor.execute(f"USE {db_name}")
    cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
                   (db_name,))
    tables = cursor.fetchone()[0]
    cursor.execute(
        "SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema = %s",
        (db_name,))
    routines = cursor.fetchone()[0]
    cursor.execute(
        "SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema = %s",
        (db_name,))
    triggers = cursor.fetchone()[0]

    print(f"\nDone. {db_name}: {tables} tables/views, {routines} procedures, "
          f"{triggers} triggers.")

    cursor.close()
    conn.close()


if __name__ == "__main__":
    main()
