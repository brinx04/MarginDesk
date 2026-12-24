"""Add someone who may sign in, or change their password or role.

    python scripts/add_user.py alice --role OPERATOR

VIEWER can read every page. OPERATOR can also trade, move funds and run demos.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

MIN_LENGTH = 12


def add_user(conn, username, password, role):
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Use at least {MIN_LENGTH} characters")
    cur = conn.cursor()
    cur.execute("REPLACE INTO app_user (username, password_hash, role) VALUES (%s, %s, %s)",
                (username, generate_password_hash(password), role))
    conn.commit()
    cur.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username")
    parser.add_argument("--role", choices=["VIEWER", "OPERATOR"], default="VIEWER")
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Again: "):
        sys.exit("The passwords do not match")
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_ADMIN_USER", "root"), password=os.getenv("DB_ADMIN_PASSWORD", ""),
        database=os.getenv("DB_NAME", "margin_trading_db"))
    try:
        add_user(conn, args.username, password, args.role)
    except ValueError as exc:
        sys.exit(str(exc))
    finally:
        conn.close()
    print(f"{args.username} can sign in as {args.role}")


if __name__ == "__main__":
    main()
